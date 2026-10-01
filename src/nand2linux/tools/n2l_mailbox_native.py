"""Build the native real-C mailbox record harness; no device or board actions."""
import argparse
from pathlib import Path
import subprocess
from . import n2l_hostd_build as build

ROOT = Path(__file__).resolve().parents[3]


def compile_native(output):
    output = output.resolve()
    if not output.is_relative_to(ROOT/'workdir'):
        raise ValueError('output must be in this checkout workdir')
    output.mkdir(parents=True, exist_ok=True)
    for name, text in build.generated_headers().items():
        (output/name).write_text(text)
    target = output/'mailbox-native'
    argv = ['cc', '-std=c11', '-D_GNU_SOURCE', '-DN2L_MAILBOX_BLOCK', '-O2', '-Wall', '-Wextra', '-Werror',
            '-I'+str(output), '-I'+str(ROOT/build.INCLUDE_DIR),
            *[str(ROOT/p) for p in build.SOURCES if not p.endswith('/hostd.c')],
            str(ROOT/'src/nand2linux/sw/hostd/mailbox_native.c'), '-o', str(target)]
    subprocess.run(argv, check=True, timeout=30)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    print(compile_native(args.output))


if __name__ == '__main__':
    main()
