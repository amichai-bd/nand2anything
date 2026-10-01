"""Build the production N2DMA exact 2 Mbaud Linux DTB with provenance.

The N2L1 boot producer keeps its existing 500 kbaud DTB. This separate,
fresh-output action prepares the DTB payload selected by the N2DMA production
profile; it does not program or identify the board.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from src.nand2linux.dv.platform.shell_image import dtb_properties
from src.nand2linux.tools import n2l_boot_build

ROOT = Path(__file__).resolve().parents[3]
PLATFORM = ROOT / 'src/nand2linux/sw/platform'
BASE = PLATFORM / 'nand2linux.dts'
RUNTIME = PLATFORM / 'nand2linux_2m.dts'
BAUD_PROPERTIES = {
    '/chosen/stdout-path': b'serial0:2000000n8\0',
    '/chosen/bootargs': b'console=tty0 console=ttyS0,2000000 earlycon=sbi\0',
    '/soc/serial@10000000/current-speed': (2_000_000).to_bytes(4, 'big'),
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def checked_output(output: Path) -> Path:
    output = output.absolute()
    if (output.exists() or output.is_symlink() or
            not output.resolve().is_relative_to((ROOT / 'workdir').resolve())):
        raise ValueError('fresh output directory below this checkout workdir required')
    return output


def compile_dtb(dtc: str, source: Path, target: Path) -> None:
    proc = subprocess.run([dtc, '-I', 'dts', '-O', 'dtb', '-o', str(target), str(source)],
                          capture_output=True, text=True, timeout=60, cwd=ROOT)
    if proc.returncode or proc.stderr.strip():
        raise RuntimeError(f'dtc {source.name}: exit {proc.returncode}: {proc.stderr.strip()[:300]}')


def build(output: Path, *, dtc: str | None = None) -> dict:
    output = checked_output(Path(output))
    choice = dtc or n2l_boot_build.DEFAULT_TOOLS['dtc']
    tool = shutil.which(choice) if os.sep not in choice else choice
    if not tool or not Path(tool).is_file():
        raise ValueError(f'dtc: {choice} not found')
    tool = str(Path(tool).resolve(strict=True))
    n2l_boot_build.check_versions({'dtc': tool})
    sources = {p.name: digest(p) for p in (BASE, RUNTIME)}
    output.mkdir(parents=True)
    baseline = output / 'baseline.dtb'
    runtime = output / 'nand2linux_2m.dtb'
    compile_dtb(tool, BASE, baseline)
    compile_dtb(tool, RUNTIME, runtime)
    old = dtb_properties(baseline.read_bytes())
    new = dtb_properties(runtime.read_bytes())
    if (set(old) != set(new) or
            {key for key in old if old[key] != new[key]} != set(BAUD_PROPERTIES) or
            {key: new[key] for key in BAUD_PROPERTIES} != BAUD_PROPERTIES or
            old['/soc/serial@10000000/current-speed'] != (500_000).to_bytes(4, 'big')):
        raise ValueError('2 Mbaud DTB differs beyond the declared UART policy')
    if {p.name: digest(p) for p in (BASE, RUNTIME)} != sources:
        raise ValueError('DTB source changed during build')
    record = {
        'schema': 'n2l.runtime-dtb.v1',
        'baud': 2_000_000,
        'sources': sources,
        'dtc': {'path': tool, 'sha256': digest(Path(tool))},
        'outputs': {'baseline.dtb': digest(baseline), 'nand2linux_2m.dtb': digest(runtime)},
    }
    (output / 'manifest.json').write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')
    return record


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='fresh directory below this checkout workdir')
    parser.add_argument('--dtc', help='explicit DTC 1.7.2 executable')
    args = parser.parse_args(argv)
    try:
        print(json.dumps(build(args.output, dtc=args.dtc), indent=2, sort_keys=True))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f'error: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
