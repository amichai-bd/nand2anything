"""Assemble the canonical 25 MHz preloaded-shell image set from checked builds.

DV input preparation only: no compiler or network. Inputs are a Buildroot
output (`manifest.json`, `Image`) and an OpenSBI output (`build.json`,
`fw_jump.bin`) from `linux_software.py build`, each verified against its own
recorded hashes, plus `dtc`. The DTB is the platform DTS with an exact,
asserted set of 25 MHz simulation substitutions; its decoded properties must
equal the fail-closed shell contract before anything is written.

Layout (platform.json/memory map): a 16-byte reset stub at 0x80000000
(`csrr a0,mhartid; lui a1,dtb; lui t0,firmware; jr t0`), OpenSBI fw_jump at
0x80200000, the kernel Image (embedded initramfs) at 0x80400000 and the DTB at
0x83ff0000. memory.hex holds RAM-relative little-endian words as the fixture's
`load_hex` expects.
"""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from .shell_image import CONTRACT, check_dtb

PROJECT = Path(__file__).resolve().parents[2]
DTS = PROJECT / 'sw/platform/nand2linux.dts'
PLATFORM = PROJECT / 'cfg/platform.json'
CLOCK_HZ = 25_000_000
# Board DTS text -> 25 MHz simulation text. Each original must occur exactly once.
SUBSTITUTIONS = (
    ('stdout-path = "serial0:500000n8";', 'stdout-path = "serial0:115200n8";'),
    ('bootargs = "console=tty0 console=ttyS0,500000 earlycon=sbi";',
     'bootargs = "console=ttyS0,115200 earlycon=sbi";'),
    ('timebase-frequency = <12500000>;', 'timebase-frequency = <25000000>;'),
    ('clock-frequency = <200000000>;', 'clock-frequency = <25000000>;'),
    ('current-speed = <500000>;', 'current-speed = <115200>;'),
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def simulation_dts(text):
    for old, new in SUBSTITUTIONS:
        if text.count(old) != 1:
            raise ValueError(f'platform DTS substitution not unique: {old}')
        text = text.replace(old, new)
    return text


def reset_stub(firmware, dtb):
    assert firmware % 4096 == 0 and dtb % 4096 == 0
    words = (0xf1402573,                               # csrr a0, mhartid
             (dtb & 0xfffff000) | (11 << 7) | 0x37,     # lui a1, dtb
             (firmware & 0xfffff000) | (5 << 7) | 0x37, # lui t0, firmware
             0x00028067)                                # jalr zero, 0(t0)
    return b''.join(word.to_bytes(4, 'little') for word in words)


def checked(directory, record_name, files):
    """Return verified file bytes and the record's own hash."""
    record_path = directory / record_name
    raw = record_path.read_bytes()
    record = json.loads(raw)
    artifacts = record['artifacts']
    out = {}
    for key, name in files.items():
        data = (directory / name).read_bytes()
        expected = artifacts[key]['sha256']
        if sha(data) != expected or len(data) != artifacts[key]['bytes']:
            raise ValueError(f'{directory/name}: does not match {record_name}')
        out[name] = data
    return out, sha(raw)


def memory_hex(segments, ram_base):
    lines = []
    for address, data in sorted(segments):
        if (address - ram_base) % 4:
            raise ValueError('unaligned segment')
        data = data + b'\0' * (-len(data) % 4)
        lines.append(f'@{(address - ram_base) // 4:x}')
        lines += [f'{int.from_bytes(data[i:i + 4], "little"):08x}' for i in range(0, len(data), 4)]
    return ('\n'.join(lines) + '\n').encode()


def assemble(buildroot, opensbi, output, dtc='dtc'):
    output = Path(output)
    if output.exists():
        raise ValueError('output must not exist')
    platform = json.loads(PLATFORM.read_text())
    contract = json.loads(CONTRACT.read_text())
    kernel, buildroot_record = checked(Path(buildroot), 'manifest.json', {'image': 'Image'})
    firmware, opensbi_record = checked(Path(opensbi), 'build.json', {'bin': 'fw_jump.bin'})
    dts = simulation_dts(DTS.read_text())
    dtb = subprocess.run([dtc, '-q', '-I', 'dts', '-O', 'dtb', '-o', '-', '-'], input=dts.encode(),
                         capture_output=True, check=True, timeout=60).stdout
    check_dtb(dtb, contract['dtb_properties'])
    stub = reset_stub(platform['firmware'], platform['dtb'])
    placed = [(platform['ram_base'], 'reset_stub', stub),
              (platform['firmware'], 'fw_jump.bin', firmware['fw_jump.bin']),
              (platform['kernel'], 'Image', kernel['Image']),
              (platform['dtb'], 'nand2linux.dtb', dtb)]
    end = platform['ram_base'] + platform['ram_bytes']
    spans = sorted((address, address + len(data)) for address, _, data in placed)
    for (_, left_end), (right, right_end) in zip(spans, spans[1:]):
        if left_end > right:
            raise ValueError('overlapping image components')
    if spans[-1][1] > end or spans[0][0] < platform['ram_base']:
        raise ValueError('component outside RAM')
    memory = memory_hex([(address, data) for address, _, data in placed], platform['ram_base'])
    manifest = dict(
        schema_version=1, clock_hz=CLOCK_HZ, memory_sha256=sha(memory),
        purpose='25 MHz canonical SoC preloaded shell DV only; not the N2L1 ROM/board image',
        components=[dict(file=name, address=address, bytes=len(data), sha256=sha(data))
                    for address, name, data in placed],
        provenance=dict(buildroot_manifest_sha256=buildroot_record, opensbi_build_sha256=opensbi_record,
                        platform_dts_sha256=sha(DTS.read_bytes()), dts_substitutions=SUBSTITUTIONS,
                        assembler='src/nand2linux/dv/platform/shell_assemble.py'))
    output.mkdir(parents=True)
    (output / 'memory.hex').write_bytes(memory)
    (output / 'nand2linux.dtb').write_bytes(dtb)
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    return dict(output=str(output), memory_sha256=manifest['memory_sha256'],
                manifest_sha256=sha((output / 'manifest.json').read_bytes()), dtb_sha256=sha(dtb))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--buildroot', type=Path, required=True)
    parser.add_argument('--opensbi', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--dtc', default='dtc')
    args = parser.parse_args(argv)
    try:
        print(json.dumps(assemble(args.buildroot, args.opensbi, args.output, args.dtc), indent=2))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
