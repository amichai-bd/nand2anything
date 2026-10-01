"""Fail-closed inputs for the canonical 25 MHz preloaded shell fixture.

No build or tool invocation. Exact image pins bind the embedded DTB and every
software component; decoded DTB properties make the fixture compatibility
contract explicit. Board ROM acceptance is a separate mandatory gate.
"""
import hashlib
import json
from pathlib import Path
import struct

CONTRACT = Path(__file__).resolve().parents[2] / 'cfg/shell_image.json'


def dtb_properties(data):
    """Read version-17 FDT properties with bounded offsets and duplicate checks."""
    if len(data) < 40:
        raise ValueError('DTB header truncated')
    magic, total, off_struct, off_strings, _, version, compatible, _, size_strings, size_struct = struct.unpack_from('>10I', data)
    if magic != 0xd00dfeed or total != len(data) or version != 17 or compatible > 17:
        raise ValueError('DTB header incompatible')
    if not (40 <= off_struct < off_struct + size_struct <= total and
            40 <= off_strings < off_strings + size_strings <= total):
        raise ValueError('DTB block outside file')
    block = data[off_struct:off_struct + size_struct]
    strings = data[off_strings:off_strings + size_strings]
    pos, stack, result = 0, [], {}
    try:
        while pos + 4 <= len(block):
            token = struct.unpack_from('>I', block, pos)[0]
            pos += 4
            if token == 1:
                end = block.index(b'\0', pos)
                stack.append(block[pos:end].decode('ascii'))
                pos = (end + 4) & ~3
            elif token == 2:
                stack.pop()
            elif token == 3:
                length, offset = struct.unpack_from('>II', block, pos)
                pos += 8
                if not stack or pos + length > len(block) or offset >= len(strings):
                    raise ValueError('DTB property outside block')
                end = strings.index(b'\0', offset)
                name = strings[offset:end].decode('ascii')
                key = '/'.join(stack) + '/' + name
                if key in result:
                    raise ValueError('duplicate DTB property')
                result[key] = block[pos:pos + length]
                pos = (pos + length + 3) & ~3
            elif token == 4:
                continue
            elif token == 9 and not stack:
                return result
            else:
                raise ValueError('invalid DTB token/tree')
    except (IndexError, UnicodeError, struct.error) as exc:
        raise ValueError('malformed DTB structure') from exc
    raise ValueError('DTB end token missing')


def check_dtb(data, expected):
    properties = dtb_properties(data)
    for key, value in expected.items():
        encoded = (value.encode('ascii') + b'\0' if isinstance(value, str)
                   else struct.pack('>' + 'I' * len(value), *value))
        if properties.get(key) != encoded:
            raise ValueError(f'DTB fixture mismatch: {key}')


def checked_image(directory):
    """Return pinned paths/manifest; the caller must explicitly select inputs."""
    if not directory:
        raise ValueError('N2L_SHELL_IMAGES must explicitly name the 25 MHz image directory')
    directory = Path(directory)
    if not directory.is_absolute():
        raise ValueError('N2L_SHELL_IMAGES must be absolute')
    pins = json.loads(CONTRACT.read_text())
    paths = {name: directory / name for name in ('manifest.json', 'memory.hex', 'nand2linux.dtb')}
    for name, key in (('manifest.json', 'manifest_sha256'), ('memory.hex', 'memory_sha256'), ('nand2linux.dtb', 'dtb_sha256')):
        path = paths[name]
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'missing/nonregular shell input: {name}')
        digest = hashlib.sha256()
        with path.open('rb') as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b''):
                digest.update(chunk)
        if digest.hexdigest() != pins[key]:
            raise ValueError(f'shell input hash mismatch: {name}')
    manifest = json.loads(paths['manifest.json'].read_text())
    if manifest['clock_hz'] != pins['clock_hz'] or manifest['memory_sha256'] != pins['memory_sha256']:
        raise ValueError('shell manifest clock/image mismatch')
    check_dtb(paths['nand2linux.dtb'].read_bytes(), pins['dtb_properties'])
    return directory, manifest, pins
