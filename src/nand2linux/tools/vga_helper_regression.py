"""Fresh VGA helper compilation plus one unchanged offline unittest module.

Never executes the RV32 artifact or accesses a device. Run under the regression
supervisor for aggregate deadlines and descendant ownership.
"""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys

from tools.build import run_history

ROOT = Path(__file__).resolve().parents[3]
MODULES = ('src.nand2linux.tools.tests.test_vga_text_read',
           'src.nand2linux.tools.tests.test_n2l_console_upload')
PINS = {
    'N2L_CLANG': ('clang-18', '7cb5d097969e46eb669a3f834825e426e3661974dfa0749a3928923476891837'),
    'N2L_LLD': ('ld.lld-18', '3001bd7d2f884a8bf590b4c39e20ba5c2210301ea53a6cec7c4dcfccbbfecc21'),
}


def tool(name):
    default, digest = PINS[name]
    found = shutil.which(os.environ.get(name, default))
    if not found:
        raise ValueError(f'missing {name}')
    path = Path(found).resolve(strict=True)
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError(f'{name} does not match the documented tool pin')
    # LLD selects its driver flavor from argv[0]; hash the resolved bytes but
    # preserve the ld.lld invocation name rather than executing generic lld.
    return str(Path(found).absolute())


def compile_argv(clang, lld, output):
    return [clang, '--target=riscv32-linux-gnu', '-march=rv32ima_zicsr_zifencei', '-mabi=ilp32',
            '-DN2L_VGA_FREESTANDING', '-std=c11', '-Os', '-ffreestanding', '-fno-builtin',
            '-fno-stack-protector', '-fno-pic', '-fno-pie', '-mno-relax', '-msmall-data-limit=0',
            '-nostdlib', '-static', '--ld-path='+lld,
            '-Wl,--no-relax,-e,_start,--build-id=none,-z,noexecstack', '-Wall', '-Wextra', '-Werror',
            'src/nand2linux/sw/vga_text/vga_text_read.c', '-o', str(output)]


def execute(module, output):
    if module not in MODULES:
        raise ValueError('unsupported offline module')
    output = Path(output).absolute()
    if ('..' in output.parts or not output.is_relative_to(ROOT / 'workdir')
            or any(p.is_symlink() for p in (output, *output.parents))):
        raise ValueError('output must be unlinked and beneath repository workdir')
    clang, lld = tool('N2L_CLANG'), tool('N2L_LLD')
    output.mkdir(parents=True, exist_ok=False)
    artifact = output / 'vga_text_read'
    environment = os.environ.copy()
    environment.update(N2L_CLANG=clang, N2L_LLD=lld, N2L_VGA_ELF=str(artifact), TMPDIR=str(output))

    def compile_step():
        result = subprocess.run(compile_argv(clang, lld, artifact), cwd=ROOT, env=environment,
                                capture_output=True, timeout=30)
        (output / 'compile.stdout').write_bytes(result.stdout)
        (output / 'compile.stderr').write_bytes(result.stderr)
        if result.returncode or result.stdout or result.stderr:
            return result.returncode or 1
        if not artifact.is_file() or artifact.is_symlink() or not 0 < artifact.stat().st_size <= 32768:
            return 1
        return 0

    code = run_history.call_step('compile', compile_step)
    if code:
        return code
    return run_history.call_step('test', lambda: subprocess.run(
        [sys.executable, '-B', '-m', 'unittest', module, '-v'], cwd=ROOT,
        env=environment, timeout=30).returncode)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--module', choices=MODULES, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        return run_history.record_action(ROOT, 'vga-helper:'+args.module,
            {'module': args.module, 'output': str(args.output)}, lambda: execute(args.module, args.output))
    except run_history.RecordingError as error:
        print(error, file=sys.stderr)
        return 75
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        return 124 if isinstance(error, subprocess.TimeoutExpired) else 1


if __name__ == '__main__':
    raise SystemExit(main())
