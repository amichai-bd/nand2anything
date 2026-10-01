"""Prepare the original smoke image before the existing bounded CPU simulation."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from tools.build import run_history

ROOT = Path(__file__).resolve().parents[3]


def fresh_path(value):
    path = Path(value).absolute()
    if ('..' in path.parts or path == ROOT/'workdir'
            or not path.is_relative_to(ROOT/'workdir')
            or any(p.is_symlink() for p in (path, *path.parents))
            or path.exists()):
        raise ValueError('output must be fresh, unlinked and below workdir')
    return path


def execute(output, workdir):
    output, workdir = fresh_path(output), fresh_path(workdir)
    if output.is_relative_to(workdir) or workdir.is_relative_to(output):
        raise ValueError('software and simulator outputs must be separate')
    output.mkdir(parents=True)
    software = output/'software'
    argv = [sys.executable, '-B', 'src/nand2mario/tools/cpu_sw.py',
            '--source', 'src/nand2mario/sw/cpu/smoke.asm',
            '--layout', 'src/nand2mario/sw/cpu/layout.json',
            '--entry', 'smoke::start', '--output', str(software)]
    code = run_history.call_step('prepare', lambda: subprocess.run(argv, cwd=ROOT, timeout=30).returncode)
    if code:
        return code
    image = software/'program.gb'
    if not image.is_file() or image.is_symlink() or image.stat().st_size != 32768:
        raise ValueError('assembler did not produce the complete smoke image')
    # The existing builder records its compile/test steps and preserves the
    # registry oracle, seed, cycle bound and timeout without substitution.
    return subprocess.run([sys.executable, '-B', 'tools/build/build.py',
        '--workdir', str(workdir), 'test', 'n2m_cpu'], cwd=ROOT,
        env=dict(os.environ, N2M_CPU_IMAGE=str(image)), timeout=120).returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--workdir', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        return run_history.record_action(ROOT, 'mario-cpu-preparation',
            {'output': str(args.output), 'workdir': str(args.workdir)},
            lambda: execute(args.output, args.workdir))
    except run_history.RecordingError as error:
        print(error, file=sys.stderr)
        return 75
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(error, file=sys.stderr)
        return 124 if isinstance(error, subprocess.TimeoutExpired) else 1


if __name__ == '__main__':
    raise SystemExit(main())
