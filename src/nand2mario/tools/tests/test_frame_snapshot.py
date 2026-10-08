"""The frame-snapshot host tool: the record codec and its validation, the
manifest check, the palette and the 640x480 reconstruction against the
display model's pixel oracle, PNG and GIF structure through independent
standard-library decoders, the capture sequence against a fake loader
(success, NO_FRAME, a lost pin, a changed identity, the deadline, the
release after failure) and the command line with its workdir confinement."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import random
import struct
import tempfile
import unittest
import zlib

from src.nand2mario.dv.video import display_model as dm
from src.nand2mario.tools import cart_loader as loader
from src.nand2mario.tools import frame_snapshot as fs
from src.nand2mario.tools.tests.test_cart_loader import FakeDevice

ROOT = Path(__file__).resolve().parents[4]


def random_frame(rng):
    return [[rng.randrange(4) for _ in range(160)] for _ in range(144)]


def pack(frame, frame_id, bank, on_screen=True):
    """Independent record encoder from the display HAS (not the tool's)."""
    flat = [shade for row in frame for shade in row]
    pixels = bytearray()
    for m in range(len(flat) // 4):
        pixels.append(flat[4 * m] | flat[4 * m + 1] << 2 | flat[4 * m + 2] << 4 | flat[4 * m + 3] << 6)
    return b'NM\x01' + bytes([bank | on_screen << 7]) + struct.pack('<I', frame_id) + bytes(pixels)


def png_decode(data):
    """Width, height, RGB rows and tEXt fields of a filter-0 8-bit RGB PNG."""
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    position, chunks, text = 8, {}, {}
    while position < len(data):
        length = struct.unpack('>I', data[position:position + 4])[0]
        kind, body = data[position + 4:position + 8], data[position + 8:position + 8 + length]
        assert struct.unpack('>I', data[position + 8 + length:position + 12 + length])[0] == zlib.crc32(kind + body)
        if kind == b'tEXt':
            key, value = body.split(b'\x00', 1)
            text[key.decode()] = value.decode('latin-1')
        else:
            chunks[kind] = chunks.get(kind, b'') + body
        position += 12 + length
    width, height, depth, colour = struct.unpack('>IIBB', chunks[b'IHDR'][:10])
    assert (depth, colour) == (8, 2)
    raw = zlib.decompress(chunks[b'IDAT'])
    stride = 1 + 3 * width
    rows = []
    for y in range(height):
        line = raw[y * stride:(y + 1) * stride]
        assert line[0] == 0
        rows.append([tuple(line[1 + 3 * x:4 + 3 * x]) for x in range(width)])
    return width, height, rows, text


def gif_decode(data):
    """Frames (index rows), delays (ms), loop flag and comment of a GIF89a
    with a global palette, decoded with an independent LZW reader."""
    assert data[:6] == b'GIF89a' and data[-1:] == b'\x3b'
    width, height, packed = struct.unpack('<HHB', data[6:11])
    palette = data[13:13 + 3 * (2 << (packed & 7))]
    position, frames, delays, comment, loops = 13 + len(palette), [], [], b'', False
    delay = None

    def blocks(position):
        out = b''
        while data[position]:
            out += data[position + 1:position + 1 + data[position]]
            position += 1 + data[position]
        return out, position + 1

    while data[position] != 0x3B:
        if data[position] == 0x21:
            label = data[position + 1]
            body, position = blocks(position + 2)
            if label == 0xF9:
                delay = struct.unpack('<H', body[1:3])[0] * 10
            elif label == 0xFE:
                comment += body
            elif label == 0xFF and body.startswith(b'NETSCAPE2.0'):
                loops = True
        else:
            assert data[position] == 0x2C
            assert struct.unpack('<HHHHB', data[position + 1:position + 10]) == (0, 0, width, height, 0)
            minimum = data[position + 10]
            stream, position = blocks(position + 11)
            indices = lzw_decode(stream, minimum)
            assert len(indices) == width * height
            frames.append([indices[y * width:(y + 1) * width] for y in range(height)])
            delays.append(delay)
    levels = [palette[3 * i] for i in range(len(palette) // 3)]
    return width, height, frames, delays, loops, comment.decode(), levels


def lzw_decode(stream, minimum):
    clear, end = 1 << minimum, (1 << minimum) + 1
    bits = int.from_bytes(stream, 'little')
    position, size, out, table, previous = 0, minimum + 1, [], None, None
    while True:
        code = bits >> position & ((1 << size) - 1)
        position += size
        if code == clear:
            table = [[i] for i in range(clear)] + [None, None]
            size, previous = minimum + 1, None
            continue
        if code == end:
            return out
        if previous is None:
            entry = table[code]
        else:
            entry = table[code] if code < len(table) else previous + previous[:1]
            table.append(previous + entry[:1])
            if len(table) == 1 << size and size < 12:
                size += 1
        out.extend(entry)
        previous = entry


class SnapshotDevice(FakeDevice):
    """FakeDevice with the display's snapshot side: `available` (a frame is
    displayed), the pin, the pinned frame's record, `lose_pin_after` (the pin
    vanishes after that many SNAP_READ answers, as on a core reset) and
    `repin_with` (after the record reads, the pin is lost and silently
    re-taken on a different record, which the closing header must expose)."""

    def __init__(self, record):
        super().__init__()
        self.available, self.pinned, self.record = True, False, record
        self.lose_pin_after = None
        self.repin_with = None
        self.snap_reads = 0
        self.releases = 0
        self.fail_release_from = None   # the n-th SNAP_RELEASE onward goes unanswered

    def write(self, frame):
        command = frame[1]
        if command not in (loader.CMD_SNAP_PIN, loader.CMD_SNAP_RELEASE, loader.CMD_SNAP_READ):
            return super().write(frame)
        self.requests.append(bytes(frame))
        body = frame[1:-2]
        address, length = body[1] | body[2] << 8 | body[3] << 16, body[4] + 1
        data = b''
        if command == loader.CMD_SNAP_READ and not self.pinned:
            code = loader.STATUS_NOT_PINNED
        elif command == loader.CMD_SNAP_READ and address + length > loader.SNAPSHOT_RECORD_BYTES:
            code = loader.STATUS_BAD_ADDRESS
        elif command == loader.CMD_SNAP_PIN and not self.pinned and not self.available:
            code = loader.STATUS_NO_FRAME
        else:
            code = loader.STATUS_OK
            if command == loader.CMD_SNAP_PIN:
                self.pinned = True
            elif command == loader.CMD_SNAP_RELEASE:
                self.releases += 1
                if self.fail_release_from is not None and self.releases >= self.fail_release_from:
                    return None
                self.pinned = False
            else:
                data = self.record[address:address + length]
                self.snap_reads += 1
                if self.lose_pin_after is not None and self.snap_reads >= self.lose_pin_after:
                    self.pinned = False
                if self.repin_with is not None and self.snap_reads == 23:
                    self.record, self.repin_with = self.repin_with, None
        self.pending += self.frame_for(0x40 | code, command, body[1:5], data)
        return None


class Clock:
    def __init__(self, step=0.0):
        self.now, self.step = 0.0, step

    def __call__(self):
        self.now += self.step
        return self.now


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.rng = random.Random(377)
        self.frame = random_frame(self.rng)
        self.record = pack(self.frame, 0x01020304, 2)

    def test_record_codec_against_the_independent_packer(self):
        snapshot = fs.parse_record(self.record)
        self.assertEqual((snapshot.frame_id, snapshot.bank, snapshot.on_screen), (0x01020304, 2, True))
        self.assertEqual(list(snapshot.shades), [shade for row in self.frame for shade in row])
        self.assertEqual(snapshot.sha256, hashlib.sha256(self.record).hexdigest())
        self.assertEqual(fs.raw_indices(snapshot), self.frame)
        self.assertEqual(self.record, dm.snapshot_record(self.frame, 0x01020304, 2), 'the DV model agrees')
        self.assertFalse(fs.parse_record(pack(self.frame, 7, 0, on_screen=False)).on_screen)

    def test_invalid_records(self):
        cases = {'truncated': self.record[:-1], 'padded': self.record + b'\x00', 'empty': b'',
                 'magic': b'NX' + self.record[2:], 'version': self.record[:2] + b'\x02' + self.record[3:],
                 'bank 3': self.record[:3] + b'\x03' + self.record[4:],
                 'reserved flag bits': self.record[:3] + b'\x42' + self.record[4:],
                 'frame id 0': self.record[:4] + bytes(4) + self.record[8:]}
        for name, record in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                fs.parse_record(record)

    def test_manifest_check(self):
        snapshot = fs.parse_record(self.record)
        manifest = {'schema': fs.SCHEMA, 'record_bytes': 5768, 'sha256': snapshot.sha256, 'frame_id': 0x01020304,
                    'bank': 2, 'format_version': 1}
        fs.check_manifest(snapshot, manifest)
        for key, value in (('sha256', '0' * 64), ('frame_id', 5), ('bank', 1), ('schema', 'other/1'), ('record_bytes', 5767)):
            with self.subTest(key), self.assertRaises(ValueError):
                fs.check_manifest(snapshot, dict(manifest, **{key: value}))

    def test_palette_and_reconstruction_against_the_display_model(self):
        snapshot = fs.parse_record(self.record)
        self.assertEqual(fs.GREY, tuple(dm.PALETTE[shade][0] * 17 for shade in range(4)))
        rows = fs.vga_indices(snapshot)
        self.assertEqual((len(rows), len(rows[0])), (480, 640))
        for y in range(480):
            for x in range(640):
                level = dm.expected_rgb(self.frame, x, y)[0] * 17
                self.assertEqual(fs.GREY[rows[y][x]], level, (x, y))

    def test_png_raw_and_reconstruction(self):
        snapshot = fs.parse_record(self.record)
        width, height, rows, text = png_decode(fs.png_bytes(fs.raw_indices(snapshot), fs.labels(snapshot, False)))
        self.assertEqual((width, height), (160, 144))
        self.assertEqual(rows, [[(fs.GREY[s],) * 3 for s in row] for row in self.frame])
        self.assertIn('frame 16909060 (bank 2)', text['Title'])
        self.assertIn('not a VGA capture', text['Description'])
        self.assertIn(snapshot.sha256, text['Source'])
        width, height, rows, text = png_decode(fs.png_bytes(fs.vga_indices(snapshot), fs.labels(snapshot, True)))
        self.assertEqual((width, height, rows[24][80], rows[0][0]), (640, 480, (fs.GREY[self.frame[0][0]],) * 3, (0, 0, 0)))
        self.assertIn('not an electrical raster capture', text['Description'])
        hidden = fs.parse_record(pack(self.frame, 9, 1, on_screen=False))
        self.assertIn('LCD-off blank', fs.labels(hidden, False)['Description'])

    def test_gif_frames_delays_and_comment(self):
        snapshots = [fs.parse_record(pack(random_frame(self.rng), i, i % 3)) for i in (3, 8, 20)]
        frames = [fs.raw_indices(s) for s in snapshots]
        width, height, decoded, delays, loops, comment, levels = gif_decode(fs.gif_bytes(frames, [500, 250, 1000], 'sampled'))
        self.assertEqual((width, height, decoded, delays, loops, comment), (160, 144, frames, [500, 250, 1000], True, 'sampled'))
        self.assertEqual(levels, list(fs.GREY))
        # A large random frame exercises the 4096-entry table reset.
        big = [[self.rng.randrange(4) for _ in range(640)] for _ in range(480)]
        self.assertEqual(gif_decode(fs.gif_bytes([big], [10], 'x'))[2], [big])


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.record = pack(random_frame(random.Random(5)), 42, 1)

    def snapshot(self, device, **kwargs):
        return loader.Session(device, retry_pause=0).snapshot(**kwargs)

    def commands(self, device):
        return [frame[1] for frame in device.requests]

    def test_sequence_and_record(self):
        device = SnapshotDevice(self.record)
        record, closing = self.snapshot(device)
        self.assertEqual((record, closing), (self.record, self.record[:8]))
        self.assertEqual(device.requests, fs.plan_frames(), 'the session sends exactly the planned frames')
        self.assertFalse(device.pinned)

    def test_no_frame_is_final_and_released(self):
        device = SnapshotDevice(self.record)
        device.available = False
        with self.assertRaisesRegex(loader.LoaderError, 'no-frame'):
            self.snapshot(device)
        self.assertEqual(self.commands(device), [loader.CMD_SNAP_RELEASE, loader.CMD_SNAP_PIN, loader.CMD_SNAP_RELEASE])

    def test_lost_pin_fails_without_repinning(self):
        device = SnapshotDevice(self.record)
        device.lose_pin_after = 10
        with self.assertRaisesRegex(loader.LoaderError, 'not-pinned'):
            self.snapshot(device)
        self.assertEqual(self.commands(device).count(loader.CMD_SNAP_PIN), 1)
        self.assertEqual(self.commands(device)[-1], loader.CMD_SNAP_RELEASE)

    def test_changed_identity_fails(self):
        device = SnapshotDevice(self.record)
        device.repin_with = pack(random_frame(random.Random(6)), 43, 0)
        with self.assertRaisesRegex(loader.LoaderError, 'identity changed'):
            self.snapshot(device)
        self.assertEqual(self.commands(device)[-1], loader.CMD_SNAP_RELEASE)

    def test_off_screen_at_the_end_is_reported_not_failed(self):
        device = SnapshotDevice(self.record)
        device.repin_with = self.record[:3] + bytes([self.record[3] & 0x7F]) + self.record[4:]
        record, closing = self.snapshot(device)
        self.assertEqual((record[3] >> 7, closing[3] >> 7), (1, 0))

    def test_deadline_and_failed_release(self):
        device = SnapshotDevice(self.record)
        with self.assertRaisesRegex(loader.LoaderError, 'deadline'):
            self.snapshot(device, deadline=5.0, clock=Clock(step=1.0))
        self.assertEqual(self.commands(device)[-1], loader.CMD_SNAP_RELEASE)
        self.assertFalse(device.pinned)
        device = SnapshotDevice(self.record)
        device.fail_release_from = 2
        with self.assertRaisesRegex(loader.LoaderError, 'the pin may remain'):
            loader.Session(device, retries=1, retry_pause=0).snapshot()
        self.assertTrue(device.pinned)

    def test_transport_retry_of_a_lost_reply(self):
        device = SnapshotDevice(self.record)
        session = loader.Session(device, retry_pause=0)
        session.snap_release()
        device.drop_next = True
        session.snap_pin()          # resent; the pin is idempotent
        self.assertTrue(device.pinned)
        self.assertEqual(session.snap_read(0, 8), self.record[:8])
        with self.assertRaises(ValueError):
            session.snap_read(5767, 2)


class CommandLineTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(dir=ROOT / 'workdir')
        self.dir = Path(self.temporary.name)
        self.rng = random.Random(11)

    def tearDown(self):
        self.temporary.cleanup()

    def run_main(self, *argv, **kwargs):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = fs.main(list(argv), **kwargs)
        return code, out.getvalue(), err.getvalue()

    def test_plan_and_confinement(self):
        code, out, _ = self.run_main('plan', '--out', str(self.dir / 'plan.bin'))
        self.assertEqual(code, 0)
        self.assertEqual((self.dir / 'plan.bin').read_bytes(), b''.join(fs.plan_frames()))
        self.assertEqual(json.loads(out)['frames'], 27)
        self.assertEqual(self.run_main('plan', '--out', '/tmp/escape.bin')[0], 2)
        self.assertEqual(self.run_main('capture', '--port', 'X', '--out', '/tmp/escape')[0], 2)

    def test_capture_writes_record_and_manifest(self):
        record = pack(random_frame(self.rng), 77, 0)
        opened = []

        def open_serial(port, baud):
            opened.append((port, baud))
            return SnapshotDevice(record)

        stem = self.dir / 'cap'
        code, out, _ = self.run_main('capture', '--port', '/dev/fake', '--out', str(stem), open_serial=open_serial)
        self.assertEqual((code, opened), (0, [('/dev/fake', 115200)]))
        self.assertEqual(stem.with_suffix('.bin').read_bytes(), record)
        manifest = json.loads(stem.with_suffix('.json').read_text())
        self.assertEqual((manifest['frame_id'], manifest['bank'], manifest['sha256'], manifest['on_screen_at_end']),
                         (77, 0, hashlib.sha256(record).hexdigest(), True))
        self.assertIn('not a VGA capture', manifest['kind'])

        def no_frame(port, baud):
            device = SnapshotDevice(record)
            device.available = False
            return device

        code, _, err = self.run_main('capture', '--port', 'p', '--out', str(self.dir / 'none'), open_serial=no_frame)
        self.assertEqual(code, 1)
        self.assertIn('no-frame', err)
        self.assertFalse((self.dir / 'none.bin').exists())

    def test_decode_and_gif(self):
        records = []
        for frame_id in (4, 9, 15):
            path = self.dir / f'f{frame_id}.bin'
            path.write_bytes(pack(random_frame(self.rng), frame_id, frame_id % 3))
            records.append(path)
        snapshot = fs.parse_record(records[0].read_bytes())
        manifest = self.dir / 'f4.json'
        manifest.write_text(json.dumps({'schema': fs.SCHEMA, 'record_bytes': 5768, 'sha256': snapshot.sha256,
                                        'frame_id': 4, 'bank': 1, 'format_version': 1, 'on_screen_at_end': False}))
        code, out, _ = self.run_main('decode', str(records[0]), '--manifest', str(manifest),
                                     '--png', str(self.dir / 'raw.png'), '--vga-png', str(self.dir / 'vga.png'))
        self.assertEqual(code, 0)
        result = json.loads(out)
        self.assertEqual((result['frame_id'], sum(result['shade_histogram']), result['on_screen_at_end']), (4, 23040, False))
        self.assertIn('LCD-off blank', png_decode((self.dir / 'raw.png').read_bytes())[3]['Description'])
        self.assertEqual(png_decode((self.dir / 'vga.png').read_bytes())[:2], (640, 480))
        corrupt = self.dir / 'corrupt.bin'
        corrupt.write_bytes(records[0].read_bytes()[:-3])
        self.assertEqual(self.run_main('decode', str(corrupt))[0], 1)
        manifest.write_text(json.dumps({'schema': fs.SCHEMA, 'sha256': '0' * 64}))
        self.assertEqual(self.run_main('decode', str(records[0]), '--manifest', str(manifest))[0], 1)
        self.assertEqual(self.run_main('decode', str(records[0]), '--png', '/tmp/x.png')[0], 2)
        gif = self.dir / 'anim.gif'
        code, out, _ = self.run_main('gif', *map(str, records), '--durations-ms', '500', '500', '1000',
                                     '--out', str(gif), '--vga')
        self.assertEqual(code, 0)
        width, height, frames, delays, loops, comment, _ = gif_decode(gif.read_bytes())
        self.assertEqual((width, height, len(frames), delays), (640, 480, 3, [500, 500, 1000]))
        self.assertIn('editorial, not a real-time rate', comment)
        self.assertIn('[4, 9, 15]', comment)
        self.assertEqual(self.run_main('gif', str(records[1]), str(records[0]), '--durations-ms', '10', '10',
                                       '--out', str(gif))[0], 1)
        self.assertEqual(self.run_main('gif', str(records[0]), '--durations-ms', '15', '--out', str(gif))[0], 2)
        self.assertEqual(self.run_main('gif', str(records[0]), '--durations-ms', '10', '20', '--out', str(gif))[0], 2)

    def test_help(self):
        for action in ('plan', 'capture', 'decode', 'gif'):
            with self.subTest(action), contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as exit_:
                fs.main([action, '--help'])
            self.assertEqual(exit_.exception.code, 0)


if __name__ == '__main__':
    unittest.main()
