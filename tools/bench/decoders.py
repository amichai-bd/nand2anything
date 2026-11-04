"""Pure screen decoders. Bytes are row-major; no device access or project tools.

Inputs are full memory dumps, not atomic snapshots of a running design.
The text decoder uses the acquired font and controls for the GUI; terminal
characters are only a sanitized projection of the character RAM.
"""
import base64
from dataclasses import dataclass


@dataclass(frozen=True)
class Frame:
    width: int
    height: int
    rgb: bytes
    lines: tuple = ()

    def message(self, fps, images=False):
        message = dict(type='screen', fps=round(fps, 2))
        if self.lines:
            message.update(kind='text', columns=len(self.lines[0]), rows=len(self.lines), lines=list(self.lines))
        else:
            message.update(kind='pixel', width=self.width, height=self.height)
        if images:
            message['frame'] = dict(width=self.width, height=self.height, encoding='rgb24-base64',
                                    data=base64.b64encode(self.rgb).decode('ascii'))
        return message


def _dump(dumps, name, size):
    value = dumps[name]
    if len(value) != size:
        raise ValueError(f'{name}: expected {size} bytes, received {len(value)}')
    return value


def validate(format):
    """Validate trusted registry data too, bounding allocations before reading."""
    kind = format.get('format')
    sizes = {'mono-lsb': (512, 256), 'shade2-lsb': (160, 144),
             'indexed-rgb444': (320, 200), 'text8x16': (640, 480)}
    if kind not in sizes or (format.get('width'), format.get('height')) != sizes[kind]:
        raise ValueError('unknown screen format or invalid geometry')
    required = {'mono-lsb': {'pixels': 16384}, 'shade2-lsb': {'pixels': 5760},
                'indexed-rgb444': {'pixels': 64000, 'palette': 1024},
                'text8x16': {'characters': 2400, 'font': 4096, 'control': 8}}[kind]
    windows = format.get('windows', {})
    # Missing windows mean decoder-only support; no endpoint adoption is implied.
    if windows:
        if set(windows) != set(required):
            raise ValueError('screen windows do not match format')
        for name, window in windows.items():
            address, size = window.get('address'), window.get('length')
            if (type(address) is not int or address < 0 or address % 4 or
                    size != required[name] or address + size > 2**32):
                raise ValueError(f'invalid {name} screen window')
    return required


def decode(format, dumps):
    required = validate(format)
    data = {name: _dump(dumps, name, size) for name, size in required.items()}
    kind = format['format']
    width, height = format['width'], format['height']
    rgb = bytearray()
    lines = ()
    if kind == 'mono-lsb':
        for byte in data['pixels']:
            for bit in range(8):
                rgb.extend(bytes([0 if byte & (1 << bit) else 255]) * 3)
    elif kind == 'shade2-lsb':
        for byte in data['pixels']:
            for shift in (0, 2, 4, 6):
                rgb.extend(bytes([255 - ((byte >> shift) & 3) * 85]) * 3)
    elif kind == 'indexed-rgb444':
        palette = []
        for i in range(256):
            word = int.from_bytes(data['palette'][i * 4:i * 4 + 4], 'little')
            palette.append(bytes(((word >> 8 & 15) * 17, (word >> 4 & 15) * 17, (word & 15) * 17)))
        for index in data['pixels']:
            rgb.extend(palette[index])
    else:
        chars, font, control = data['characters'], data['font'], data['control']
        lines = tuple(''.join(chr(c) if 32 <= c < 127 else ' ' for c in chars[y * 80:(y + 1) * 80])
                      for y in range(30))
        enabled = bool(int.from_bytes(control[:4], 'little') & 1)
        color = control[4]
        def irgb(index):
            active, inactive = (255, 85) if index & 8 else (170, 0)
            return bytes(active if index & bit else inactive for bit in (4, 2, 1))
        foreground, background = (irgb(color >> 4), irgb(color & 15)) if enabled else (b'\0'*3, b'\0'*3)
        for y in range(height):
            for x in range(width):
                char = chars[(y // 16) * 80 + x // 8]
                rgb.extend(foreground if font[char * 16 + y % 16] & (1 << (x % 8)) else background)
    return Frame(width, height, bytes(rgb), lines)
