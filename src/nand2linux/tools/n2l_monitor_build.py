"""Build the bare-metal bring-up monitor (#171) from the checked-in sources with the pinned toolchain.

Mirrors the relay's shape (`n2l_console_relay`: pinned SOURCES/HEADERS/FLAGS, hashed inputs, a result
record next to the artifact) with the boot ROM's toolchain (`n2l_boot_build`: the freestanding
riscv64-unknown-elf GCC/binutils pinned in `cfg/platform.json`, the same compiler the ROM that loads
the monitor is built with). Steps: one freestanding compile+link against `sw/monitor/monitor.ld`,
`objcopy -O binary` of the loadable image, the ELF checked against the pinned memory map (entry and
every allocated section inside `regions.firmware`), the 64 KiB budget, then the build digest: the
SHA-256 of the linked image with its digest slot still at the placeholder, whose first eight hex
digits are patched into the slot (`N2LMON-DIGEST:<8 hex>`). The monitor prints them as
`MONITOR 1 <digest>`; `result.json` records both that build digest and the SHA-256 of the shipped
bytes. `hex_image` writes the Verilator word-hex form (`@<word index>` + one word per line) at the
firmware base, optionally with the four-word reset trampoline the halt fixture needs to reproduce the
ROM's `G` jump. `cached_build` reuses one build per source closure (the console's Monitor action);
`profile_for` derives the loader's monitor payload-set profile from a qualified Linux v2 profile of the
same bitstream (wiki/tools/n2l-linux/SPEC.md "Loader payload sets"). Nothing here touches Quartus, a
device or the console.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'src/nand2linux/tools'))
import n2l_boot          # pinned memory map layout
import n2l_boot_build    # toolchain discovery and version pins

SOURCES = ('src/nand2linux/sw/monitor/start.S', 'src/nand2linux/sw/monitor/monitor.c',
           'src/nand2linux/sw/workbench/sha256.c')
HEADERS = ('src/nand2linux/sw/include/n2l/memory_map.h', 'src/nand2linux/sw/include/n2l/uart16550.h',
           'src/nand2linux/sw/workbench/sha256.h', 'src/nand2linux/sw/monitor/string.h')
LINKER = 'src/nand2linux/sw/monitor/monitor.ld'
FLAGS = ('-march=rv32ima_zicsr_zifencei', '-mabi=ilp32', '-std=c11', '-Os', '-ffreestanding', '-fno-builtin',
         '-nostdlib', '-nostartfiles', '-static', '-fno-pie', '-no-pie', '-mno-relax',
         '-Wl,--no-relax,--build-id=none', '-Wall', '-Wextra', '-Werror')
LIBS = ('-lgcc',)              # 64-bit shifts of the SHA-256 length only
INCLUDES = ('src/nand2linux/sw/include', 'src/nand2linux/sw/workbench', 'src/nand2linux/sw/monitor')
DIGEST_MARKER = b'N2LMON-DIGEST:'
DIGEST_PLACEHOLDER = b'00000000'
IMAGE_BUDGET = 64 * 1024
VERSION = 1
# The DV reset trampoline at the RAM base (the ROM's `G` contract: a0 = mhartid, a1 = dtb, jump):
#   csrr a0, mhartid ; li a1, 0 ; lui t0, 0x80200 ; jr t0
RESET_TRAMPOLINE = (0xf1402573, 0x00000593, 0x802002b7, 0x00028067)
STEP_TIMEOUT_S = 60


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def firmware_region():
    return n2l_boot.pinned_layout()['firmware']


def source_digests(checkout=ROOT):
    return {rel: sha256((checkout / rel).read_bytes()) for rel in SOURCES + HEADERS + (LINKER,)}


def resolve_tools(overrides=None):
    """gcc/objcopy paths (PATH lookup by default), versions checked against cfg/platform.json."""
    defaults = {name: n2l_boot_build.DEFAULT_TOOLS[name] for name in ('gcc', 'objcopy')}
    found = {}
    for name, default in defaults.items():
        value = (overrides or {}).get(name) or default
        path = __import__('shutil').which(value) if os.sep not in value else value
        if not path or not Path(path).is_file():
            raise ValueError(f'{name}: {value} not found')
        found[name] = str(Path(path))
    n2l_boot_build.check_versions(found)
    return found


def toolchain_present():
    try:
        resolve_tools()
        return True
    except (ValueError, OSError, subprocess.SubprocessError):
        return False


def parse_elf(data, region):
    """ELF32 LE RISC-V EXEC entered at the firmware base with every allocated section inside it.
    Returns (entry, [(name, addr, size, is_nobits)])."""
    if data[:4] != b'\x7fELF' or data[4] != 1 or data[5] != 1:
        raise ValueError('not an ELF32 little-endian file')
    e_type, e_machine, _, e_entry, _, e_shoff = struct.unpack_from('<HHIIII', data, 16)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from('<HHH', data, 46)
    if e_type != 2 or e_machine != 243 or e_entry != region['base']:
        raise ValueError(f'ELF type/machine/entry mismatch (entry {e_entry:#x}, expected {region["base"]:#x})')
    sections = [struct.unpack_from('<IIIIIIIIII', data, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    names = data[sections[e_shstrndx][4]:sections[e_shstrndx][4] + sections[e_shstrndx][5]]
    allocated = []
    for sh in sections:
        name = names[sh[0]:names.index(b'\0', sh[0])].decode()
        sh_type, sh_flags, sh_addr, sh_size = sh[1], sh[2], sh[3], sh[5]
        if not sh_flags & 0x2:            # SHF_ALLOC
            continue
        if not region['base'] <= sh_addr <= sh_addr + sh_size <= region['base'] + region['size']:
            raise ValueError(f'section {name} at {sh_addr:#x}+{sh_size:#x} leaves the firmware window')
        allocated.append((name, sh_addr, sh_size, sh_type == 8))
    if not any(name == '.text' and addr == region['base'] for name, addr, _, _ in allocated):
        raise ValueError('.text does not start at the firmware base')
    return e_entry, allocated


def embed_digest(image):
    """Hash the image with the placeholder in place; return (patched image, build digest hex)."""
    marker = image.find(DIGEST_MARKER)
    if marker < 0 or image.find(DIGEST_MARKER, marker + 1) >= 0:
        raise ValueError('the digest marker must appear exactly once in the image')
    slot = marker + len(DIGEST_MARKER)
    if image[slot:slot + 8] != DIGEST_PLACEHOLDER:
        raise ValueError('the digest slot is not at its placeholder')
    digest = sha256(image)
    return image[:slot] + digest[:8].encode('ascii') + image[slot + 8:], digest


def build_digest_of(image):
    """The build digest a shipped (patched) image reports, recomputed from its bytes."""
    marker = image.find(DIGEST_MARKER)
    if marker < 0:
        raise ValueError('no digest marker')
    slot = marker + len(DIGEST_MARKER)
    return sha256(image[:slot] + DIGEST_PLACEHOLDER + image[slot + 8:])


def hex_words(image, base, ram_base, trampoline=False):
    """Word-hex text for n2l_halt_fixture: `@<word index>` then eight hex digits per word."""
    if len(image) % 4:
        raise ValueError('image length must be a multiple of four')
    lines = []
    if trampoline:
        lines.append(f'@{(0):x}')
        lines.extend(f'{word:08x}' for word in RESET_TRAMPOLINE)
    lines.append(f'@{(base - ram_base) // 4:x}')
    lines.extend(f'{word:08x}' for (word,) in struct.iter_unpack('<I', image))
    return '\n'.join(lines) + '\n'


def hex_image(binary, path, *, trampoline=False):
    """Write the word-hex form of `binary` (a monitor.bin path or bytes) at the firmware base."""
    image = Path(binary).read_bytes() if not isinstance(binary, (bytes, bytearray)) else bytes(binary)
    regions = n2l_boot.pinned_layout()
    text = hex_words(image, regions['firmware']['base'], regions['ram']['base'], trampoline)
    Path(path).write_text(text)
    return text


def run(argv, *, cwd, log, env):
    proc = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=STEP_TIMEOUT_S)
    log.write('$ ' + ' '.join(argv) + f'\nrc={proc.returncode}\n{proc.stdout}{proc.stderr}\n')
    if proc.returncode != 0 or proc.stderr.strip():
        raise RuntimeError(f'{Path(argv[0]).name} exited {proc.returncode}: {(proc.stderr or proc.stdout).strip()[:600]}')


def build(output, *, tools=None, checkout=ROOT, note=lambda line: None):
    """Build monitor.elf / monitor.bin / monitor.hex / result.json in `output` (created, may exist empty).
    Returns the result dict."""
    output = Path(output).absolute()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError(f'output directory is not empty: {output}')
    inputs = source_digests(checkout)
    found = resolve_tools(tools)
    region = firmware_region()
    scratch = output / 'tmp'
    scratch.mkdir()
    env = {'PATH': str(Path(found['gcc']).parent) + ':/usr/bin:/bin', 'LC_ALL': 'C', 'SOURCE_DATE_EPOCH': '0',
           'TMPDIR': str(scratch)}
    elf, binary, hexfile = output / 'monitor.elf', output / 'monitor.bin', output / 'monitor.hex'
    argv = [found['gcc'], *FLAGS, *[f'-I{checkout / inc}' for inc in INCLUDES], f'-T{checkout / LINKER}',
            f'-Wl,-Map={output / "monitor.map"}', *[str(checkout / rel) for rel in SOURCES], *LIBS, '-o', str(elf)]
    with (output / 'build.log').open('w') as log:
        note('compile+link: ' + Path(found['gcc']).name)
        run(argv, cwd=str(checkout), log=log, env=env)
        note('objcopy: ' + Path(found['objcopy']).name)
        run([found['objcopy'], '-O', 'binary', str(elf), str(scratch / 'monitor.unpatched.bin')], cwd=str(checkout), log=log, env=env)
    entry, sections = parse_elf(elf.read_bytes(), region)
    image = (scratch / 'monitor.unpatched.bin').read_bytes()
    image += bytes(-len(image) % 4)                         # the loader's `W` takes 4-aligned lengths
    if len(image) > IMAGE_BUDGET:
        raise ValueError(f'monitor image is {len(image)} bytes, over the {IMAGE_BUDGET} byte budget')
    patched, digest = embed_digest(image)
    binary.write_bytes(patched)
    hex_image(patched, hexfile)
    for rel, expected in inputs.items():                    # the closure must not have changed while building
        if sha256((checkout / rel).read_bytes()) != expected:
            raise ValueError(f'monitor input changed during the build: {rel}')
    result = {'version': VERSION, 'entry': entry, 'bytes': len(patched), 'build_digest': digest,
              'sha256': sha256(patched), 'hex_sha256': sha256(hexfile.read_bytes()),
              'sections': [{'name': n, 'address': a, 'size': s, 'nobits': nb} for n, a, s, nb in sections],
              'flags': list(FLAGS), 'libs': list(LIBS), 'inputs': inputs,
              'tools': {name: {'path': path, 'sha256': sha256(Path(path).read_bytes())} for name, path in found.items()},
              'artifacts': {'elf': str(elf), 'bin': str(binary), 'hex': str(hexfile)}}
    (output / 'result.json').write_text(json.dumps(result, indent=1) + '\n')
    note(f'monitor: {len(patched)} bytes, build digest {digest[:8]}, sha256 {result["sha256"][:16]}')
    return result


def build_key(checkout=ROOT):
    """One key per source closure and pinned flags: the cache directory name of `cached_build`."""
    facts = json.dumps({'inputs': source_digests(checkout), 'flags': FLAGS, 'libs': LIBS, 'version': VERSION}, sort_keys=True)
    return sha256(facts.encode())[:16]


def cached_build(root, *, tools=None, checkout=ROOT, note=lambda line: None):
    """Build once per source closure below `root/<key>` and reuse it while `result.json` still names the
    bytes on disk and the sources it recorded; a directory that exists but does not qualify is left
    alone (evidence is never removed) and the next numbered sibling is used."""
    root = Path(root)
    key = build_key(checkout)
    for index in range(100):
        out = root / (key if not index else f'{key}-{index}')
        if not out.exists():
            note(f'monitor build: {out}')
            return build(out, tools=tools, checkout=checkout, note=note)
        try:
            result = json.loads((out / 'result.json').read_text())
            binary = Path(result['artifacts']['bin'])
            if (binary.is_file() and sha256(binary.read_bytes()) == result['sha256'] and
                    result['inputs'] == source_digests(checkout)):
                note(f'monitor build: cache hit {out} ({result["bytes"]} B, build digest {result["build_digest"][:8]})')
                return result
        except (OSError, ValueError, KeyError, TypeError):
            pass
    raise ValueError(f'no usable monitor build directory below {root}')


LINUX_SHAPE = {'roles': ['firmware', 'kernel', 'dtb'], 'entry_role': 'firmware', 'dtb_role': 'dtb'}
PROFILE_KEYS = ('schema', 'id', 'layout', 'layout_sha256', 'roles', 'entry_role', 'dtb_role', 'uart', 'limits',
                'hardware', 'payloads', 'provenance', 'binding')


def profile_for(linux_profile, monitor_bin, *, approved_sha256=None, layout_sha256=None):
    """Derive the monitor payload-set profile from a qualified Linux v2 loader profile of the same
    bitstream: hardware binding, layout pin, UART and limit policy, provenance and binding paths are
    copied verbatim; `roles` become `['monitor']` with `entry_role` monitor and no dtb role; `payloads`
    names only the monitor image's SHA-256 (no rootfs provenance). `approved_sha256` is the reviewed
    digest of the Linux profile file (checked when given). `layout_sha256` re-pins the map hash and is
    for a caller who has reviewed that the loader regions are unchanged; by default the Linux pin is
    kept, so a profile whose map is stale stays refused by `n2l1.load_profile` exactly like Linux."""
    raw = Path(linux_profile).read_bytes()
    if approved_sha256 is not None and sha256(raw) != approved_sha256:
        raise ValueError('Linux profile does not match its approved SHA256')
    value = json.loads(raw)
    if not isinstance(value, dict) or value.get('schema') != 'n2l.console-loader.v2':
        raise ValueError('the monitor profile is derived from an explicitly approved v2 Linux profile')
    missing = [key for key in PROFILE_KEYS if key not in value]
    if missing:
        raise ValueError('source profile lacks ' + ', '.join(missing))
    if any(value[key] != LINUX_SHAPE[key] for key in LINUX_SHAPE):
        raise ValueError('source profile is not the Linux payload set')
    image = Path(monitor_bin).read_bytes()
    if not image or len(image) % 4 or len(image) > IMAGE_BUDGET:
        raise ValueError(f'monitor image must be 4-byte aligned and within {IMAGE_BUDGET} bytes')
    build_digest_of(image)                                  # a monitor image carries the digest slot
    monitor_source = (ROOT/'src/nand2linux/sw/monitor/monitor.c').read_text()
    rates = re.findall(r'^#define\s+MONITOR_BAUD\s+([0-9]+)u', monitor_source, re.M)
    if rates != [str(value['uart']['console_baud'])]:
        raise ValueError('new monitor build requires a profile with the matching console baud')
    if layout_sha256 is not None and not re.fullmatch('[0-9a-f]{64}', layout_sha256):
        raise ValueError('layout_sha256 must be 64 hex digits')
    ident = (re.sub('[^a-z0-9-]', '-', str(value['id']).lower()) + '-monitor')[-64:].strip('-')
    derived = {'schema': value['schema'], 'id': ident, 'layout': value['layout'],
               'layout_sha256': layout_sha256 or value['layout_sha256'],
               'roles': ['monitor'], 'entry_role': 'monitor', 'dtb_role': None,
               'uart': value['uart'], 'limits': value['limits'], 'hardware': value['hardware'],
               'payloads': {'monitor': sha256(image)},
               'provenance': value['provenance'], 'binding': value['binding']}
    return derived


def profile_bytes(value):
    """The exact bytes `write_profile` writes (so a caller can name the file by their digest)."""
    return (json.dumps(value, indent=2) + '\n').encode()


def write_profile(value, path):
    """Write the derived profile and return its SHA-256 (the APPROVED_SHA256 the loader takes). An
    existing file must already hold exactly these bytes: a profile is never silently replaced."""
    data = profile_bytes(value)
    path = Path(path)
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f'{path} exists with different content; choose another path')
    else:
        path.write_bytes(data)
    return sha256(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--output', type=Path, required=True, help='empty or absent output directory')
    parser.add_argument('--gcc')
    parser.add_argument('--objcopy')
    parser.add_argument('--trampoline-hex', type=Path, help='also write a fixture hex with the reset trampoline')
    parser.add_argument('--linux-profile', type=Path,
                        help='qualified Linux v2 loader profile: also derive <output>/profile.json for the monitor payload set')
    parser.add_argument('--approved-sha256', help='reviewed SHA256 of --linux-profile (checked)')
    parser.add_argument('--layout-sha256', help='re-pin the derived profile to this map hash (reviewed regions only)')
    args = parser.parse_args(argv)
    try:
        result = build(args.output, tools={'gcc': args.gcc, 'objcopy': args.objcopy},
                       note=lambda line: print(line, file=sys.stderr))
        if args.trampoline_hex:
            hex_image(result['artifacts']['bin'], args.trampoline_hex, trampoline=True)
        shown = {k: result[k] for k in ('bytes', 'build_digest', 'sha256', 'artifacts')}
        if args.linux_profile:
            derived = profile_for(args.linux_profile, result['artifacts']['bin'], approved_sha256=args.approved_sha256,
                                  layout_sha256=args.layout_sha256)
            path = Path(args.output).absolute() / 'profile.json'
            shown['profile'] = {'path': str(path), 'sha256': write_profile(derived, path), 'id': derived['id']}
        print(json.dumps(shown, indent=1))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
