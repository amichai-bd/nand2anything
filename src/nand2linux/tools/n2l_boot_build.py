"""Build the N2L1 boot ROM directory from the current sources (#166).

Produces `boot_loader.elf`, `boot_loader.bin`, `n2l_boot_rom.hex`, `nand2linux.dtb` and a `manifest.json`
in exactly the producer contract `n2l_quartus.validate_cached` consumes (`protocol`, the declared
`inputs` with their sha256, `outputs`, `linker_sha256`, `map_sha256`), using the same command shape as
the reviewed cached boot producer: two freestanding compiles, a nostdlib/nostartfiles link against the
linker rendered from the pinned memory map, a `.text`-only objcopy, DTS→DTB with a DTB→DTB roundtrip
check, and `n2l_boot.pack_rom` for the ROM hex. Tool versions are checked (GCC 13.2.0, binutils 2.42,
DTC 1.7.2 from `cfg/platform.json`); every child has a deadline; the output directory must be fresh and
below `workdir/`. Nothing here touches Quartus or a device. Console Synthesize builds this directory
before staging when no valid boot directory is configured.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PROJECT = ROOT / 'src/nand2linux'
STAGING = PROJECT / 'cfg/de10_lite.json'          # declares the producer inputs/outputs the staging owner checks
PLATFORM = PROJECT / 'cfg/platform.json'          # pinned tool versions
INCLUDE = PROJECT / 'sw/include'
START_S = PROJECT / 'sw/firmware/boot_loader_start.S'
LOADER_C = PROJECT / 'sw/firmware/boot_loader.c'
DTS = PROJECT / 'sw/platform/nand2linux.dts'
ARCH = ['-march=rv32ima_zicsr_zifencei', '-mabi=ilp32']
CFLAGS = ['-ffreestanding', '-fno-builtin', '-Os', '-Wall', '-Wextra']


def repository_root(checkout=ROOT):
    """The main checkout every worktree shares (same rule as the console tools): the pinned DTC copy lives there."""
    common = checkout / '.git'
    if common.is_file():
        marker = common.read_text().strip()
        if marker.startswith('gitdir: '):
            gitdir = (checkout / marker[8:]).resolve()
            common = (gitdir / (gitdir / 'commondir').read_text().strip()).resolve()
    return common.parent if common.is_dir() else checkout


DEFAULT_TOOLS = {'gcc': 'riscv64-unknown-elf-gcc', 'objcopy': 'riscv64-unknown-elf-objcopy',
                 'dtc': str(repository_root() / 'workdir/issue60-author-evidence/dependencies/dtc-1.7.2/bin/dtc')}
STEP_TIMEOUT_S = 60


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def tool_versions():
    tools = json.loads(PLATFORM.read_text())['tools']
    return {'gcc': tools['gcc'], 'objcopy': tools['binutils'], 'dtc': tools['dtc']}


def resolve_tools(overrides=None):
    """Executable paths for gcc/objcopy/dtc (PATH lookup for the compiler pair); existence only."""
    found = {}
    for name, default in DEFAULT_TOOLS.items():
        value = (overrides or {}).get(name) or default
        path = shutil.which(value) if os.sep not in value else value
        if not path or not Path(path).is_file():
            raise ValueError(f'{name}: {value} not found')
        found[name] = str(Path(path))
    return found


def check_versions(tools, note=lambda line: None):
    """Each tool must state the pinned version on its first output line (like the reviewed producer)."""
    expected = tool_versions()
    for name, path in tools.items():
        proc = subprocess.run([path, '--version'], capture_output=True, text=True, timeout=10)
        first = (proc.stdout or proc.stderr).splitlines()[0] if (proc.stdout or proc.stderr) else ''
        note(f'{name}: {first}')
        if proc.returncode != 0 or expected[name] not in first:
            raise ValueError(f'{name}: version {expected[name]} required, got {first!r}')


def declared():
    manifest = json.loads(STAGING.read_text())['boot_manifest']
    if manifest.get('protocol') != 'N2L1':
        raise ValueError('staging owner declares an unknown boot protocol')
    return manifest


def parse_elf(data, rom, ram):
    """ELF32 LE RISC-V EXEC with .text at the ROM base inside the ROM window; returns the .text bytes."""
    if data[:4] != b'\x7fELF' or data[4] != 1 or data[5] != 1:
        raise ValueError('not an ELF32 little-endian file')
    e_type, e_machine, _, e_entry, _, e_shoff = struct.unpack_from('<HHIIII', data, 16)
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from('<HHH', data, 46)
    if e_type != 2 or e_machine != 243 or e_entry != rom['base']:
        raise ValueError(f'ELF type/machine/entry mismatch (entry {e_entry:#x}, expected {rom["base"]:#x})')
    sections = [struct.unpack_from('<IIIIIIIIII', data, e_shoff + i * e_shentsize) for i in range(e_shnum)]
    names = data[sections[e_shstrndx][4]:sections[e_shstrndx][4] + sections[e_shstrndx][5]]
    text = None
    for sh in sections:
        name = names[sh[0]:names.index(b'\0', sh[0])].decode()
        sh_type, sh_flags, sh_addr, sh_offset, sh_size = sh[1], sh[2], sh[3], sh[4], sh[5]
        if not sh_flags & 0x2:            # SHF_ALLOC
            continue
        if name == '.text':
            if sh_type != 1 or not sh_flags & 0x4 or sh_addr != rom['base'] or sh_addr + sh_size > rom['base'] + rom['size']:
                raise ValueError('.text is not an executable PROGBITS section filling the ROM window from its base')
            text = data[sh_offset:sh_offset + sh_size]
        elif name == '.bss':
            if sh_type != 8 or not ram['base'] <= sh_addr < sh_addr + max(sh_size, 1) <= ram['base'] + ram['size']:
                raise ValueError('.bss must be NOBITS inside the loader data window')
        else:
            raise ValueError(f'unexpected allocated section {name}')
    if text is None:
        raise ValueError('no .text section')
    return text


def run(argv, *, cwd, log, timeout=STEP_TIMEOUT_S, env=None):
    proc = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout)
    log.write('$ ' + ' '.join(argv) + f'\nrc={proc.returncode}\n{proc.stdout}{proc.stderr}\n')
    if proc.returncode != 0 or proc.stderr.strip():
        raise RuntimeError(f'{Path(argv[0]).name} exited {proc.returncode}' + (f': {proc.stderr.strip()[:300]}' if proc.stderr.strip() else ' with diagnostics'))


def build(output, *, tools=None, note=lambda line: None):
    """Build the boot directory at `output` (fresh, below workdir/). Returns the manifest dict."""
    sys.path.insert(0, str(ROOT / 'src/nand2linux/tools'))
    import n2l_boot
    output = Path(output).absolute()
    workdir = (ROOT / 'workdir').resolve()
    if not output.resolve().is_relative_to(workdir) or output.exists():
        raise ValueError('a fresh output directory below workdir/ is required')
    manifest_spec = declared()
    inputs = {}
    for rel in manifest_spec['inputs']:
        path = ROOT / rel
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'declared boot input missing: {rel}')
        inputs[rel] = sha256(path.read_bytes())
    found = resolve_tools(tools)
    check_versions(found, note)
    regions = n2l_boot.pinned_layout()
    linker_text = n2l_boot.render_linker(regions)
    output.mkdir(parents=True)
    scratch = output / 'tmp'; scratch.mkdir()
    env = {**os.environ, 'TMPDIR': str(scratch)}
    linker = output / 'boot_loader.ld'; linker.write_text(linker_text)
    elf, binary, dtb, roundtrip = output / 'boot_loader.elf', output / 'boot_loader.bin', output / 'nand2linux.dtb', scratch / 'roundtrip.dtb'
    start_o, loader_o = scratch / 'boot_loader_start.o', scratch / 'boot_loader.o'
    gcc, objcopy, dtc = found['gcc'], found['objcopy'], found['dtc']
    steps = [('compile start', [gcc, *ARCH, *CFLAGS, f'-I{INCLUDE}', '-c', str(START_S), '-o', str(start_o)]),
             ('compile loader', [gcc, *ARCH, *CFLAGS, f'-I{INCLUDE}', '-c', str(LOADER_C), '-o', str(loader_o)]),
             ('link', [gcc, *ARCH, '-nostdlib', '-nostartfiles', '-Wl,--build-id=none', f'-T{linker}', '-o', str(elf), str(start_o), str(loader_o)]),
             ('objcopy .text', [objcopy, '-O', 'binary', '--only-section=.text', str(elf), str(binary)]),
             ('dtc', [dtc, '-I', 'dts', '-O', 'dtb', '-o', str(dtb), str(DTS)]),
             ('dtb roundtrip', [dtc, '-I', 'dtb', '-O', 'dtb', '-o', str(roundtrip), str(dtb)])]
    with (output / 'build.log').open('w') as log:
        for name, argv in steps:
            note(f'{name}: {Path(argv[0]).name} …')
            run(argv, cwd=str(ROOT), log=log, env=env)
    text = parse_elf(elf.read_bytes(), regions['bootrom'], regions['n2l_data'])
    if text != binary.read_bytes():
        raise ValueError('.text bytes differ from the extracted binary')
    if dtb.read_bytes() != roundtrip.read_bytes():
        raise ValueError('DTB roundtrip differs')
    for rel, digest in inputs.items():                      # the closure must not have changed while building
        if sha256((ROOT / rel).read_bytes()) != digest:
            raise ValueError(f'boot input changed during the build: {rel}')
    (output / 'n2l_boot_rom.hex').write_text(n2l_boot.pack_rom(binary.read_bytes()))
    outputs = {name: sha256((output / name).read_bytes()) for name in manifest_spec['outputs']}
    manifest = {'protocol': 'N2L1', 'inputs': inputs, 'outputs': outputs,
                'linker_sha256': sha256(linker_text.encode()), 'map_sha256': sha256(n2l_boot.MAP.read_bytes())}
    (output / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (output / 'tools.json').write_text(json.dumps({name: {'path': path, 'sha256': sha256(Path(path).read_bytes())} for name, path in found.items()}, indent=2) + '\n')
    note(f'boot directory ready: {output} (hex {outputs["n2l_boot_rom.hex"][:12]}…)')
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True, help='fresh directory below workdir/')
    parser.add_argument('--gcc'); parser.add_argument('--objcopy'); parser.add_argument('--dtc')
    args = parser.parse_args(argv)
    try:
        manifest = build(args.output, tools={k: getattr(args, k) for k in ('gcc', 'objcopy', 'dtc')}, note=lambda line: print(line, file=sys.stderr))
        print(json.dumps({'output': str(args.output), 'manifest': manifest}, indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
