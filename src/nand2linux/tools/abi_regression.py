"""Fresh owned compiled images followed by their unchanged RTL contracts."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import re
import subprocess
import sys

from tools.build import run_history
from src.nand2linux.dv.platform.canonical_compiled_checkpoint import check_image
from src.nand2linux.dv.platform import atomic_encoding_vectors as atomic

ROOT = Path(__file__).resolve().parents[3]


def fresh_path(value):
    path = Path(value).absolute()
    if ('..' in path.parts or path == ROOT/'workdir'
            or not path.is_relative_to(ROOT/'workdir') or path.exists()
            or any(p.is_symlink() for p in (path, *path.parents))):
        raise ValueError('output must be fresh, unlinked and below workdir')
    return path


def prepare(output):
    # Separate interpreter confines the legacy helper's cwd-relative output.
    code = ('from src.nand2linux.dv.platform.compiled_checkpoint import compile_checkpoint; '
            'compile_checkpoint(canonical=True, strict_log="compile.log")')
    result = subprocess.run([sys.executable, '-B', '-c', code], cwd=output,
        env=dict(os.environ, PYTHONPATH=str(ROOT)), timeout=50)
    if result.returncode:
        return result.returncode
    image_dir = output/'canonical_machine_checkpoint'
    nm = shutil.which(os.environ.get('N2L_RISCV_NM', 'riscv64-unknown-elf-nm'))
    if nm is None:
        raise ValueError('RISC-V nm is required for independent image validation')
    result = subprocess.run([nm, '--defined-only', str(image_dir/'checkpoint.elf')],
                            capture_output=True, text=True, timeout=5)
    (output/'symbols.log').write_text(result.stdout + result.stderr)
    if result.returncode or result.stderr:
        raise ValueError('symbol inspection failed or emitted diagnostics')
    symbols = {fields[2]: int(fields[0], 16) for line in result.stdout.splitlines()
               if len(fields := line.split()) == 3}
    checked = check_image((image_dir/'checkpoint.elf').read_bytes(),
                          (image_dir/'checkpoint.bin').read_bytes(), symbols)
    (output/'image-check.json').write_text(json.dumps(checked, indent=2)+'\n')
    return 0


def prepare_atomic(output):
    image_dir = output/'atomic'
    image_dir.mkdir()
    source = image_dir/'checkpoint.S'
    source.write_text('.section .text.start\n.globl _start\n_start:\n' + atomic.vectors()['assembly'])
    linker = image_dir/'checkpoint.ld'
    # Atomic vectors own a code label named signature; the ABI linker defines
    # a different absolute data symbol of that name and cannot be reused.
    linker.write_text('OUTPUT_ARCH(riscv)\nENTRY(_start)\nSECTIONS {\n'
        '  . = 0x80000000;\n  .text : { *(.text.start) *(.text .text.*) }\n'
        '  ASSERT(. <= 0x80000300, "atomic code exceeds bounded image")\n}\n')
    tools = {}
    for name, default in (('GCC', 'gcc'), ('OBJCOPY', 'objcopy'), ('NM', 'nm')):
        tools[name] = shutil.which(os.environ.get('N2L_RISCV_'+name, 'riscv64-unknown-elf-'+default))
        if tools[name] is None:
            raise ValueError('missing RISC-V '+name)
    elf, binary = image_dir/'checkpoint.elf', image_dir/'checkpoint.bin'
    commands = [
        [tools['GCC'], '-march=rv32ima', '-mabi=ilp32', '-nostdlib', '-nostartfiles',
         '-mno-relax', '-Wl,--build-id=none',
         '-Wl,-T,'+str(linker),
         str(source), '-o', str(elf)],
        [tools['OBJCOPY'], '-O', 'binary', str(elf), str(binary)],
        [tools['NM'], '--defined-only', str(elf)]]
    result = None
    for index, command in enumerate(commands):
        result = subprocess.run(command, capture_output=True, text=True, timeout=15)
        (output/f'atomic-command-{index}.json').write_text(json.dumps(dict(
            argv=command, returncode=result.returncode, stdout=result.stdout,
            stderr=result.stderr), indent=2)+'\n')
        if result.returncode or result.stderr or re.search(r'\b(?:warning|error):', result.stdout, re.I):
            raise ValueError('atomic image command failed or emitted diagnostics')
    symbols = {fields[2]: int(fields[0], 16) for line in result.stdout.splitlines()
               if len(fields := line.split()) == 3}
    checked = atomic.check_image(elf.read_bytes(), binary.read_bytes(), symbols)
    (output/'image-check.json').write_text(json.dumps(checked, indent=2)+'\n')
    return 0


def execute(output, workdir, *, kind='abi'):
    if kind not in ('abi', 'atomic'):
        raise ValueError('unknown compiled image kind')
    output, workdir = fresh_path(output), fresh_path(workdir)
    if output.is_relative_to(workdir) or workdir.is_relative_to(output):
        raise ValueError('software and simulation output directories must be separate')
    output.mkdir(parents=True)
    code = run_history.call_step('prepare', lambda: (prepare if kind == 'abi' else prepare_atomic)(output))
    if code:
        return code
    image = output/('canonical_machine_checkpoint' if kind == 'abi' else 'atomic')/'checkpoint.bin'
    target = 'n2l_canonical_compiled_checkpoint' if kind == 'abi' else 'n2l_atomic_encoding_vectors'
    image_env = 'N2L_ABI_IMAGE' if kind == 'abi' else 'N2L_ATOMIC_IMAGE'
    return subprocess.run([sys.executable, '-B', 'tools/build/build.py',
        '--workdir', str(workdir), 'test', target],
        cwd=ROOT, env=dict(os.environ, **{image_env: str(image),
            image_env+'_SHA256': hashlib.sha256(image.read_bytes()).hexdigest()}),
        timeout=120).returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--workdir', type=Path, required=True)
    parser.add_argument('--kind', choices=('abi', 'atomic'), default='abi')
    args = parser.parse_args(argv)
    try:
        return run_history.record_action(ROOT, 'linux-'+args.kind+'-preparation',
            {'output': str(args.output), 'workdir': str(args.workdir), 'kind': args.kind},
            lambda: execute(args.output, args.workdir, kind=args.kind))
    except run_history.RecordingError as error:
        print(error, file=sys.stderr)
        return 75
    except (OSError, ValueError, AssertionError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        return 124 if isinstance(error, subprocess.TimeoutExpired) else 1


if __name__ == '__main__':
    raise SystemExit(main())
