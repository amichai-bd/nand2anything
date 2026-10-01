"""Build a fresh sanitized HOST_TEST relay and run its offline Python oracle."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from tools.build import run_history
from src.nand2linux.tools import n2l_live, n2l_workbench_wire, n2l_workbench_child_wire
from src.nand2linux.tools.vga_helper_regression import tool

ROOT = Path(__file__).resolve().parents[3]
RECIPES = {
    'live': ('src.nand2linux.tools.tests.test_n2l_live_relay', 'N2L_LIVE_HOST_ELF'),
    'workbench': ('src.nand2linux.tools.tests.test_n2l_workbench_relay', 'N2L_WORKBENCH_HOST_ELF'),
}
WORKBENCH_SOURCES = ('service', 'child_reaper', 'worker_files', 'sha256', 'wire_adapter', 'child_adapter')


def compile_argv(kind, clang, output):
    argv = [clang, '-DN2L_LIVE_HOST_TEST', '-std=c11', '-Os', '-g', '-fno-builtin',
            '-Wall', '-Wextra', '-Werror', '-fsanitize=address,undefined', '-I'+str(output),
            'src/nand2linux/sw/live/relay.c']
    if kind == 'workbench':
        argv += ['-DN2L_LIVE_WORKBENCH', '-D_GNU_SOURCE', '-Isrc/nand2linux/sw/workbench']
        argv += ['src/nand2linux/sw/workbench/'+name+'.c' for name in WORKBENCH_SOURCES]
    elif kind != 'live':
        raise ValueError('unknown HOST_TEST recipe')
    return argv + ['-o', str(output/'relay-host')]


def execute(kind, output):
    module, variable = RECIPES[kind]
    output = Path(output).absolute()
    if ('..' in output.parts or not output.is_relative_to(ROOT/'workdir')
            or any(p.is_symlink() for p in (output, *output.parents))):
        raise ValueError('fresh output must be unlinked beneath workdir')
    clang = tool('N2L_CLANG')
    output.mkdir(parents=True, exist_ok=False)
    def prepare():
        (output/'wire.h').write_text(n2l_live.c_definitions())
        if kind == 'workbench':
            (output/'workbench_wire_generated.h').write_text(n2l_workbench_wire.c_definitions())
            (output/'workbench_child_generated.h').write_text(n2l_workbench_child_wire.c_definitions())
        return 0
    run_history.call_step('prepare', prepare)
    environment = dict(os.environ, TMPDIR=str(output), **{variable: str(output/'relay-host')})
    def compile_step():
        result = subprocess.run(compile_argv(kind, clang, output), cwd=ROOT, env=environment,
                                capture_output=True, timeout=30)
        (output/'compile.stdout').write_bytes(result.stdout)
        (output/'compile.stderr').write_bytes(result.stderr)
        return result.returncode or (1 if result.stdout or result.stderr or not (output/'relay-host').is_file() else 0)
    code = run_history.call_step('compile', compile_step)
    if code:
        return code
    return run_history.call_step('test', lambda: subprocess.run(
        [sys.executable, '-B', '-m', 'unittest', module, '-v'], cwd=ROOT,
        env=environment, timeout=120).returncode)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kind', choices=RECIPES, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        return run_history.record_action(ROOT, 'host-relay:'+args.kind,
            {'kind': args.kind, 'output': str(args.output)}, lambda: execute(args.kind, args.output))
    except run_history.RecordingError as error:
        print(error, file=sys.stderr)
        return 75
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        return 124 if isinstance(error, subprocess.TimeoutExpired) else 1


if __name__ == '__main__':
    raise SystemExit(main())
