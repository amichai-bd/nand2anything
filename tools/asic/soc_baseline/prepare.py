"""Prepare hash-locked, full-capacity IHP SoC inputs below this checkout's workdir.

This does not qualify a baseline or choose an entrant's physical layout. It
connects the owning source/ROM/view/timing helpers to the existing pinned ORFS.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from tools.asic import soc_inputs
from tools.asic.soc_baseline import profiles, preserve


def fresh_output(path, root=ROOT):
    path = path.resolve()
    work = (root / 'workdir').resolve()
    if not path.is_relative_to(work) or path == work:
        raise ValueError('output must be a new directory below this checkout workdir/')
    if path.exists():
        raise ValueError('output already exists; use a fresh run tag')
    return path


def make_path(path):
    value = str(path.resolve())
    if any(c.isspace() or c in '#$\\{}' for c in value):
        raise ValueError('ORFS input paths cannot contain whitespace or Make/Tcl metacharacters')
    return value


def verify(output, *, root=ROOT, execution=False):
    """Re-admit actual source/helper/generated/view bytes at execution time."""
    out = output.resolve(strict=True)
    receipt = json.loads((out / 'prepared.json').read_text())
    if receipt['schema_version'] != 2 or Path(receipt['root']).resolve() != root.resolve():
        raise ValueError('prepared bundle version or checkout root differs')
    soc_inputs.check_files(out, receipt['generated_sha256'])
    soc_inputs.check_files(root, receipt['helper_sha256'])
    soc_inputs.check_files(root, receipt['source_sha256'])
    source = json.loads((out / 'source.json').read_text())
    if execution:
        expected_env = {
            'N2A_SOC_ROOT': str(root), 'N2A_SOC_INPUTS': str(out),
            'FLOW_HOME': str(Path(receipt['orfs']) / 'flow'),
            'SCRIPTS_DIR': str(Path(receipt['orfs']) / 'flow/scripts'),
            'DESIGN_NAME': receipt['top'], 'PLATFORM': 'ihp-sg13g2',
            'SYNTH_MOCK_LARGE_MEMORIES': '0',
            **receipt['execution_environment'],
        }
        for name, expected in expected_env.items():
            actual = os.environ.get(name, '')
            if isinstance(expected, list):
                actual = shlex.split(actual)
            if actual != expected:
                raise ValueError(f'execution environment differs: {name}')
        actual_sources = shlex.split(os.environ.get('VERILOG_FILES', ''))
        if actual_sources != [str(root / p) for p in source['sources']]:
            raise ValueError('execution VERILOG_FILES differs from prepared full closure')
    if receipt['project'] == 'n2l':
        from src.nand2linux.tools import n2l_asic_core as owner
        current = owner.receipt(boot=Path(receipt['boot']), backend='ihp')
        for key in ('file_sha256', 'profile_sha256', 'reference_qsf_sha256',
                    'rom_sha256', 'boot_sha256'):
            if current[key] != source[key]:
                raise ValueError(f'Linux source/boot receipt differs: {key}')
    views = soc_inputs.validate(Path(receipt['orfs']), Path(receipt['sram']))
    if views != json.loads((out / 'views.json').read_text()):
        raise ValueError('prepared technology or pinned ORFS execution bytes differ')
    return {'schema': 'n2a-soc-execution-admission/1',
            'prepared_sha256': soc_inputs.digest(out / 'prepared.json'),
            'view_receipt_sha256': views['view_receipt_sha256'],
            'source_files': len(receipt['source_sha256']),
            'helper_files': len(receipt['helper_sha256']),
            'result': 'PASS'}


def prepare(kind, output, orfs, sram, boot=None):
    out = fresh_output(output)
    if (kind == 'n2l') != (boot is not None):
        raise ValueError('n2l requires --boot; n2d does not accept it')
    for path in (ROOT, out, orfs, sram, *([boot] if boot else [])):
        make_path(path)
    views = soc_inputs.validate(orfs, sram)
    contract = profiles.profile(kind, ROOT)
    out.mkdir(parents=True)
    if kind == 'n2d':
        from src.nand2doom.tools import n2d_asic_core as owner
        source = owner.manifest('ihp')
        sources = source['sources']
        canonical = []
        source_hashes = source['files']
        top_params = ''
    else:
        from src.nand2linux.tools import n2l_asic_core as owner
        source = owner.receipt(boot=boot.resolve(), backend='ihp',
                               emit_rom_binding=out / 'rom')
        sources = source['sources']
        canonical = [f'source {{{out}/rom/bind-rom.tcl}}']
        source_hashes = {**source['file_sha256'],
                         'src/nand2linux/cfg/asic_core.json': source['profile_sha256'],
                         source['reference_qsf']: source['reference_qsf_sha256']}
        image = boot.resolve() / source['rom']['filename']
        top_params = f'BOOT_ROM_HEX_NAME {{"{image}"}}'
    (out / 'source.json').write_text(json.dumps(source, indent=2) + '\n')
    (out / 'views.json').write_text(json.dumps(views, indent=2) + '\n')
    contract_path = out / 'contract.json'
    contract_path.write_text(json.dumps(contract, indent=2, sort_keys=True) + '\n')
    (out / 'preserve.tcl').write_text(preserve.hook(contract_path, contract, Path(preserve.__file__)))
    canonical.append(f'source {{{out}/preserve.tcl}}')
    admission = (f'exec python3 -B {{{Path(__file__).resolve()}}} '
                 f'--verify {{{out}}} --execution >@ stdout 2>@ stderr')
    canonical = [admission, *canonical, admission]
    (out / 'canonicalize.tcl').write_text('\n'.join(canonical) + '\n')
    ref = ROOT / 'tools/asic/soc_baseline/reference' / f'{kind}.sdc'
    (out / 'reference.sdc').write_text(
        admission.replace(' --execution ', ' ') +
        '\nsource [file join $::env(RESULTS_DIR) n2a_timing bindings.tcl]\n'
        f'source {{{ref}}}\n')
    macro = 'RM_IHPSG13_2P_1024x16_c2_bm_bist'
    lib = sram.resolve() / 'lib' / f'{macro}_typ_1p20V_25C.lib'
    fragment = f'''# Generated neutral logical/technology inputs; no physical placement choices.
export N2A_SOC_ROOT = {ROOT}
export N2A_SOC_INPUTS = {out}
export DESIGN_NAME = {contract['top']}
export PLATFORM = ihp-sg13g2
export VERILOG_FILES = {' '.join(str(ROOT / p) for p in sources)}
export VERILOG_INCLUDE_DIRS = {ROOT}
export VERILOG_DEFINES = -DSYNTHESIS -DN2A_DISABLE_ASSERTIONS
export VERILOG_TOP_PARAMS = {top_params}
export SYNTH_HDL_FRONTEND = slang
export SYNTH_SLANG_ARGS = --allow-use-before-declare --extern-modules
export SYNTH_CANONICALIZE_TCL = {out}/canonicalize.tcl
export SYNTH_SCRIPT = {ROOT}/tools/asic/soc_baseline/synth.tcl
export SYNTH_MEMORY_MAX_BITS = 32768
export SYNTH_MOCK_LARGE_MEMORIES = 0
export SYNTH_GUT = 0
export SYNTH_BLACKBOXES =
export SYNTH_NETLIST_FILES =
export ADDITIONAL_LIBS = {lib}
export ADDITIONAL_TYP_LIBS = {lib}
export ADDITIONAL_LEFS = {sram.resolve()}/lef/{macro}.lef
export ADDITIONAL_GDS = {sram.resolve()}/gds/{macro}.gds
export SDC_FILE = {out}/reference.sdc
export ABC_CLOCK_PERIOD_IN_PS = {40000 if kind == 'n2d' else 10000}
'''
    (out / 'inputs.mk').write_text(fragment)
    generated = {str(p.relative_to(out)): soc_inputs.digest(p)
                 for p in out.rglob('*') if p.is_file()}
    # Include the project producer/board-validation and shared helper imports,
    # not just the entrypoint Python files. This conservative closure intentionally
    # requires preparation again after any helper edit.
    helpers = sorted((ROOT / 'tools').rglob('*.py'))
    helpers += sorted((ROOT / 'src/nand2linux/tools').rglob('*.py'))
    helpers += sorted((ROOT / 'src/nand2doom/tools').rglob('*.py'))
    helpers += sorted((ROOT / 'tools/asic/soc_baseline').rglob('*.tcl'))
    helpers += sorted((ROOT / 'tools/asic/soc_baseline').rglob('*.sdc'))
    source_hashes['cfg/asic_soc_baseline.json'] = soc_inputs.digest(soc_inputs.CONFIG)
    source_hashes['cfg/asic.json'] = soc_inputs.digest(ROOT / 'cfg/asic.json')
    execution_environment = {
        'VERILOG_DEFINES': ['-DSYNTHESIS', '-DN2A_DISABLE_ASSERTIONS'],
        'VERILOG_INCLUDE_DIRS': [str(ROOT)], 'VERILOG_TOP_PARAMS': top_params,
        'SYNTH_HDL_FRONTEND': 'slang',
        'SYNTH_SLANG_ARGS': ['--allow-use-before-declare', '--extern-modules'],
        'SYNTH_CANONICALIZE_TCL': str(out / 'canonicalize.tcl'),
        'SDC_FILE': str(out / 'reference.sdc'),
        'SYNTH_SCRIPT': str(ROOT / 'tools/asic/soc_baseline/synth.tcl'),
        'SYNTH_MEMORY_MAX_BITS': '32768', 'SYNTH_GUT': '0',
        'SYNTH_BLACKBOXES': '', 'SYNTH_NETLIST_FILES': '',
        'SYNTH_ARGS': '', 'SYNTH_OPERATIONS_ARGS': '',
        'CLKGATE_MAP_FILE': str(orfs.resolve() / 'flow/platforms/ihp-sg13g2/cells_clkgate.v'),
        'ADDITIONAL_LIBS': [str(lib)],
        'LIB_FILES': [str(orfs.resolve() / 'flow/platforms/ihp-sg13g2/lib/sg13g2_stdcell_typ_1p20V_25C.lib'),
                      str(lib)],
    }
    receipt = {'schema_version': 2, 'project': kind, 'top': contract['top'],
               'root': str(ROOT), 'orfs': str(orfs.resolve()), 'sram': str(sram.resolve()),
               'boot': str(boot.resolve()) if boot else None,
               'execution_environment': execution_environment,
               'source_commit': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
               'source_dirty': bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip()),
               'generated_sha256': generated,
               'source_sha256': source_hashes,
               'helper_sha256': {str(p.relative_to(ROOT)): soc_inputs.digest(p) for p in helpers},
               'qualification': 'inputs prepared only; mapped binding, behavior, timing and review remain separate gates'}
    (out / 'prepared.json').write_text(json.dumps(receipt, indent=2) + '\n')
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('project', choices=('n2d', 'n2l'), nargs='?')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--verify', type=Path, help='re-admit a prepared bundle at execution time')
    parser.add_argument('--execution', action='store_true', help='also require the exact ORFS source/root environment')
    home = Path(os.environ.get('N2A_ASIC_HOME', '~/.cache/n2a-asic')).expanduser()
    parser.add_argument('--orfs', type=Path, default=home / 'orfs')
    parser.add_argument('--sram', type=Path)
    parser.add_argument('--boot', type=Path)
    args = parser.parse_args(argv)
    try:
        if args.verify:
            if args.project or args.output or args.sram or args.boot:
                parser.error('--verify is exclusive of preparation arguments')
            result = verify(args.verify, execution=args.execution)
        else:
            if args.execution:
                parser.error('--execution requires --verify')
            if not args.project or not args.output or not args.sram:
                parser.error('preparation requires project, --output and --sram')
            result = prepare(args.project, args.output, args.orfs, args.sram, args.boot)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f'prepare: {error}\n')


if __name__ == '__main__':
    main()
