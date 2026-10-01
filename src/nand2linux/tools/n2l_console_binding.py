"""Bind a console-built bitstream into a v2 loader profile (#170, `console-synth-v1`).

`profile_from_console_fit` reads one retained run directory of the console's Synthesize flow
(`n2l_console_quartus.synthesize`: `result.json`, `stage/` with its `inputs.json` snapshot, the staged
QSF and ROM MIF, `stage/boot/` and `stage/<qsf dir>/output_files/` with the SOF and the fitter/timing
summaries) and derives an `n2l.console-loader.v2` profile whose `hardware` block is the
`console-synth-v1` binding form `n2l1.verify_console_synth` admits: every file of the run directory
by digest, the console result, the stage manifest, the compiled QSF, the boot manifest and ROM
hex/MIF/binary, the fitter and STA summaries and the SOF. Limits and the codec prototype come from a reviewed base profile; UART policy
defaults to the current all-500000 contract or explicit frozen legacy; `layout_sha256` is re-pinned to the
current memory map only after the map edition the base profile pinned is found in git history and
its loader regions (bootrom, n2l_data, firmware, kernel, dtb, ram) are unchanged. The source head is
proven at build time: every staged `src/` file must be the blob of that commit. Two payload sets:
`linux` (firmware/kernel/dtb plus rootfs provenance) and `monitor` (the monitor image, the #171
shape). Nothing here touches Quartus, a device or the UART; the run directory is only read.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if __package__ in (None, ''):                      # `python3 src/nand2linux/tools/n2l_console_binding.py …`
    sys.path.insert(0, str(ROOT))
from src.nand2linux.tools import n2l1, n2l_boot                              # noqa: E402
from src.nand2linux.tools.n2l_console_quartus import _generated_entries    # noqa: E402

PROTOCOL_SOURCE = 'src/nand2linux/sw/firmware/boot_loader.c'
LOADER_REGIONS = ('bootrom', 'n2l_data', 'firmware', 'kernel', 'dtb', 'ram')
PAYLOAD_SETS = {
    'linux': {'roles': ['firmware', 'kernel', 'dtb'], 'entry_role': 'firmware', 'dtb_role': 'dtb',
              'payloads': ('firmware', 'kernel', 'dtb', 'rootfs_provenance_only')},
    'monitor': {'roles': ['monitor'], 'entry_role': 'monitor', 'dtb_role': None, 'payloads': ('monitor',)},
}
BINDING = {'result': 'result.json', 'stage': 'stage'}


def sha256_file(path, cap=1 << 30):
    """Streaming digest of a regular, non-symlink file below `cap` bytes."""
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'missing or symlinked file: {path}')
    if path.stat().st_size > cap:
        raise ValueError(f'oversized file: {path}')
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def directory_manifest(root):
    """Every regular file below `root` (no symlink anywhere) by confined relative path and digest."""
    root = Path(root).absolute()
    if any(p.is_symlink() for p in (root, *root.parents)) or not root.is_dir():
        raise ValueError(f'run directory missing or behind a symlink: {root}')
    files = {}
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise ValueError(f'symlink inside the run directory: {relative}')
        if path.is_file():
            files[relative] = sha256_file(path)
    if not files:
        raise ValueError(f'empty run directory: {root}')
    return files


def _git(checkout, *args, input=None):
    proc = subprocess.run(['git', '-C', str(checkout), *args], input=input, capture_output=True, timeout=120)
    if proc.returncode != 0:
        raise ValueError('git ' + ' '.join(args[:2]) + ': ' + proc.stderr.decode(errors='replace').strip()[:200])
    return proc.stdout


def historical_regions(layout_sha256, checkout=ROOT):
    """The loader regions of the memory-map edition with this digest: the current map, or the one
    revision of the map in this checkout's git history whose bytes hash to it."""
    path = n2l_boot.MAP.relative_to(n2l_boot.ROOT).as_posix()
    current = (Path(checkout) / path).read_bytes()
    if hashlib.sha256(current).hexdigest() == layout_sha256:
        return n2l_boot.layout_from_text(current.decode())
    revisions = _git(checkout, 'log', '--format=%H', '--', path).decode().split()
    for revision in revisions:
        text = _git(checkout, 'show', f'{revision}:{path}')
        if hashlib.sha256(text).hexdigest() == layout_sha256:
            return n2l_boot.layout_from_text(text.decode())
    raise ValueError('base profile layout_sha256 names no memory-map edition in this checkout')


def repin_layout(base, checkout=ROOT):
    """The current map digest, admitted only when the base profile's map edition has the same
    loader regions (the reviewed re-pin rule: a moved reservation is a new qualification)."""
    current = n2l_boot.pinned_layout()
    previous = historical_regions(base['layout_sha256'], checkout)
    for name in LOADER_REGIONS:
        if previous.get(name) != current[name]:
            raise ValueError(f'memory map region {name} changed since the base profile: no re-pin')
    return hashlib.sha256(n2l_boot.MAP.read_bytes()).hexdigest()


def check_source_head(head, inputs, checkout=ROOT):
    """Every staged `src/` input (not the staging-generated QSF/QPF/audit/MIF) must be the blob of
    `head` in this checkout: the recorded source head really names the compiled sources."""
    if not re.fullmatch('[0-9a-f]{40}', head or ''):
        raise ValueError('source head must be a 40-digit commit')
    generated = _generated_entries(inputs)
    names = [name for name in inputs['files'] if name.startswith('src/') and name not in generated]
    if not names:
        raise ValueError('staged snapshot records no sources')
    request = ''.join(f'{head}:{name}\n' for name in names).encode()
    output = _git(checkout, 'cat-file', '--batch', input=request)
    offset = 0
    for name in names:
        end = output.index(b'\n', offset)
        header = output[offset:end].decode()
        offset = end + 1
        parts = header.split()
        if len(parts) != 3 or parts[1] != 'blob':
            raise ValueError(f'source head {head[:12]} lacks {name}')
        size = int(parts[2])
        blob = output[offset:offset+size]
        offset += size + 1
        if hashlib.sha256(blob).hexdigest() != inputs['files'][name]:
            raise ValueError(f'staged {name} is not the blob of source head {head[:12]}')
    return len(names)


def git_head(checkout=ROOT):
    return _git(checkout, 'rev-parse', 'HEAD').decode().strip()


def read_run(fit_dir):
    """The facts of one console run directory the binding names (all read-only)."""
    fit_dir = Path(fit_dir).absolute()
    result_path = fit_dir / BINDING['result']
    if not result_path.is_file():
        raise ValueError(f'no console result.json in {fit_dir}')
    result = json.loads(result_path.read_bytes())
    if not isinstance(result, dict) or result.get('status') != 'ok' or result.get('errors') != 0:
        raise ValueError('console result is not a clean success; nothing to bind')
    stage = fit_dir / BINDING['stage']
    inputs_path = stage / 'inputs.json'
    if sha256_file(inputs_path) != result.get('stage_manifest_sha256'):
        raise ValueError('stage/inputs.json is not the manifest the console result records')
    inputs = json.loads(inputs_path.read_bytes())
    project, qsf = inputs['project'], inputs['qsf']
    if not re.fullmatch('[a-zA-Z0-9_]+', project):
        raise ValueError('unsafe Quartus project name')
    if len(inputs['rom_images']) != 1:
        raise ValueError('ambiguous selected ROM')
    rom = next(iter(inputs['rom_images'].values()))
    qsf_dir = stage / Path(qsf).parent
    outputs = qsf_dir / 'output_files'
    sof = outputs / (project + '.sof')
    sof_sha256 = sha256_file(sof)
    if sof_sha256 != result.get('sof_sha256'):
        raise ValueError('SOF bytes differ from the console result')
    boot = stage / 'boot'
    boot_manifest = json.loads((boot / 'manifest.json').read_bytes())
    return {
        'fit_dir': fit_dir, 'result': result, 'inputs': inputs, 'project': project, 'rom': rom,
        'boot_manifest': boot_manifest,
        'digests': {
            'stage_manifest_sha256': result['stage_manifest_sha256'],
            'compiled_qsf_sha256': sha256_file(stage / qsf),
            'boot_manifest_sha256': sha256_file(boot / 'manifest.json'),
            'rom_hex_sha256': sha256_file(boot / 'n2l_boot_rom.hex'),
            'rom_mif_sha256': sha256_file(qsf_dir / rom['mif']),
            'rom_bin_sha256': sha256_file(boot / 'boot_loader.bin'),
            'fit_summary_sha256': sha256_file(outputs / (project + '.fit.summary')),
            'sta_summary_sha256': sha256_file(outputs / (project + '.sta.summary')),
            'sof_sha256': sof_sha256,
            'result_sha256': sha256_file(result_path),
        },
        'paths': {
            'sof': sof, 'qsf': stage / qsf, 'mif': qsf_dir / rom['mif'], 'boot': boot,
            'fit_summary': outputs / (project + '.fit.summary'), 'sta_summary': outputs / (project + '.sta.summary'),
        },
    }


def profile_from_console_fit(fit_dir, *, base_profile, payloads, roles, base_sha256=None, source_head=None,
                             profile_id=None, checkout=ROOT, uart_policy='current'):
    """Derive the v2 profile for a console run directory. `base_profile` is the path of the reviewed
    profile whose limits/codec prototype are copied (`base_sha256` checked when given);
    `payloads` maps the set's payload names to artifact paths; `roles` is `linux` or `monitor`.
    `source_head` defaults to this checkout's HEAD and is proven against the staged sources."""
    if roles not in PAYLOAD_SETS:
        raise ValueError('roles must be linux or monitor')
    if uart_policy not in ('current', 'legacy'):
        raise ValueError('UART policy must be current or legacy')
    shape = PAYLOAD_SETS[roles]
    raw = Path(base_profile).read_bytes()
    if base_sha256 is not None and hashlib.sha256(raw).hexdigest() != base_sha256:
        raise ValueError('base profile does not match its reviewed SHA256')
    base = json.loads(raw)
    for key in ('layout', 'layout_sha256', 'uart', 'limits', 'provenance', 'id'):
        if key not in base:
            raise ValueError(f'base profile lacks {key}')
    if base['layout'] != n2l_boot.MAP.relative_to(n2l_boot.ROOT).as_posix():
        raise ValueError('base profile does not consume the canonical map')
    if not isinstance(payloads, dict) or set(payloads) != set(shape['payloads']):
        raise ValueError('payloads must name exactly ' + '/'.join(shape['payloads']))
    run = read_run(fit_dir)
    files = directory_manifest(run['fit_dir'])
    head = source_head or git_head(checkout)
    check_source_head(head, run['inputs'], checkout)
    layout_sha256 = repin_layout(base, checkout)
    qualified_sha256 = run['boot_manifest'].get('inputs', {}).get(PROTOCOL_SOURCE)
    if run['boot_manifest'].get('protocol') != 'N2L1' or not isinstance(qualified_sha256, str):
        raise ValueError('staged boot manifest is not the N2L1 producer contract')
    uart = n2l1.current_uart() if uart_policy == 'current' else json.loads(n2l1.CONFIG.read_bytes())['uart']
    protocol_bytes = (Path(checkout) / PROTOCOL_SOURCE).read_bytes() if uart_policy == 'current' else n2l1._legacy_source(PROTOCOL_SOURCE)
    protocol_sha = hashlib.sha256(protocol_bytes).hexdigest()
    if uart_policy == 'current' and qualified_sha256 != protocol_sha:
        raise ValueError('current UART policy requires a newly built matching ROM')
    ident = profile_id or f"{run['digests']['sof_sha256'][:8]}-console-synth"
    if roles == 'monitor':
        ident = (ident + '-monitor')[-64:].strip('-')
    if not re.fullmatch(r'[a-z0-9-]{1,64}', ident):
        raise ValueError('profile id must be 1..64 of [a-z0-9-]')
    hardware = {'binding_form': n2l1.CONSOLE_SYNTH, 'source_head': head, **run['digests'], 'files': files}
    profile = {
        'schema': 'n2l.console-loader.v2', 'id': ident, 'layout': base['layout'], 'layout_sha256': layout_sha256,
        'roles': list(shape['roles']), 'entry_role': shape['entry_role'], 'dtb_role': shape['dtb_role'],
        'uart': uart, 'limits': base['limits'], 'hardware': hardware,
        'payloads': {name: sha256_file(payloads[name], cap=64 << 20) for name in shape['payloads']},
        'provenance': {
            'codec_prototype_sha256': base['provenance']['codec_prototype_sha256'],
            'current_protocol': {'path': PROTOCOL_SOURCE, 'sha256': protocol_sha},
            'qualified_protocol': {'source_head': head, 'path': PROTOCOL_SOURCE, 'sha256': qualified_sha256},
        },
        'binding': dict(BINDING),
    }
    # Self-check the binding exactly as the loader will read it (plain mapping; no file written yet).
    raw = profile_bytes(profile)
    admitted = n2l1._load_profile_bytes(raw, approved_sha256=hashlib.sha256(raw).hexdigest())
    n2l1.verify_binding(run['fit_dir'], profile=admitted)
    return profile


def profile_bytes(profile):
    return (json.dumps(profile, indent=2) + '\n').encode()


def write_outputs(profile, fit_dir, output):
    """Write `<output>/profile.json` and `<output>/binding-manifest.json` (never inside the run
    directory; an existing profile or manifest must hold exactly these bytes, nothing is replaced
    with different content). Returns the profile SHA256."""
    output = Path(output).absolute()
    fit_dir = Path(fit_dir).absolute()
    if output == fit_dir or fit_dir in output.parents:
        raise ValueError('the output directory must not lie inside the run directory it binds')
    output.mkdir(parents=True, exist_ok=True)
    data = profile_bytes(profile)
    path = output / 'profile.json'
    digest = hashlib.sha256(data).hexdigest()
    hw = profile['hardware']
    manifest = {'binding_form': hw['binding_form'], 'fit_dir': str(fit_dir), 'profile': str(path),
                'profile_sha256': digest, 'relied_on': {k: v for k, v in hw.items() if k not in ('files', 'binding_form')},
                'files': hw['files']}
    writes = {path: data, output / 'binding-manifest.json': (json.dumps(manifest, indent=2) + '\n').encode()}
    for target, content in writes.items():                  # check both before writing either
        if target.exists() and target.read_bytes() != content:
            raise ValueError(f'{target} exists with different content; not overwritten')
    for target, content in writes.items():
        target.write_bytes(content)
    return digest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--fit-dir', type=Path, required=True, help='retained console Synthesize run directory (read only)')
    parser.add_argument('--base-profile', type=Path, required=True, help='reviewed profile whose limits/codec prototype are copied')
    parser.add_argument('--base-sha256', help='reviewed SHA256 of --base-profile (checked)')
    parser.add_argument('--uart-policy', choices=('current', 'legacy'), default='current', help='current all-500000 policy or explicit frozen legacy policy; never relabels a ROM')
    parser.add_argument('--set', dest='roles', choices=sorted(PAYLOAD_SETS), required=True)
    parser.add_argument('--firmware', type=Path)
    parser.add_argument('--kernel', type=Path)
    parser.add_argument('--dtb', type=Path)
    parser.add_argument('--rootfs', type=Path, help='rootfs provenance (hashed, never transferred)')
    parser.add_argument('--monitor', type=Path, help='monitor.bin from n2l_monitor_build.py')
    parser.add_argument('--source-head', help='commit the console compiled from (default: this checkout HEAD); proven against the staged sources')
    parser.add_argument('--id', help='profile id ([a-z0-9-]); default <sof sha256 prefix>-console-synth')
    parser.add_argument('--output', type=Path, required=True, help='directory for profile.json and binding-manifest.json')
    args = parser.parse_args(argv)
    try:
        given = {'firmware': args.firmware, 'kernel': args.kernel, 'dtb': args.dtb,
                 'rootfs_provenance_only': args.rootfs, 'monitor': args.monitor}
        wanted = PAYLOAD_SETS[args.roles]['payloads']
        payloads = {name: given[name] for name in wanted if given[name] is not None}
        extra = [name for name, value in given.items() if value is not None and name not in wanted]
        if set(payloads) != set(wanted) or extra:
            raise ValueError(f'--set {args.roles} takes exactly ' + ', '.join('--' + n.replace('rootfs_provenance_only', 'rootfs') for n in wanted))
        profile = profile_from_console_fit(args.fit_dir, base_profile=args.base_profile, payloads=payloads, roles=args.roles,
                                           base_sha256=args.base_sha256, source_head=args.source_head, profile_id=args.id, uart_policy=args.uart_policy)
        digest = write_outputs(profile, args.fit_dir, args.output)
        shown = {'profile': str(Path(args.output).absolute() / 'profile.json'), 'profile_sha256': digest, 'id': profile['id'],
                 'set': args.roles, 'sof_sha256': profile['hardware']['sof_sha256'],
                 'source_head': profile['hardware']['source_head'], 'layout_sha256': profile['layout_sha256'],
                 'files': len(profile['hardware']['files']), 'binding_root': str(Path(args.fit_dir).absolute())}
        try:
            n2l1.load_profile(Path(args.output).absolute() / 'profile.json', approved_sha256=digest)
            shown['loadable'] = True
        except ValueError as error:
            shown['loadable'] = False
            shown['loadable_reason'] = str(error)
        print(json.dumps(shown, indent=1))
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
