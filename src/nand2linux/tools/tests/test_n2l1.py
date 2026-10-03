"""N2L1 fake peer suite (26 cases), no real port.
Original SHA256 07819b096ce991c05205c90af2a940d71d7e5d92b3b0d83c395d2e05c3a1d600.
"""
import dataclasses
import hashlib
import copy
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
import struct
import unittest
import zlib

from src.nand2linux.tools.n2l1 import Error, Image, Segment
from src.nand2linux.tools import n2l1 as n
from src.nand2linux.tools.tests import loader_profile_fixture as fixture
from src.nand2linux.tools.tests.loader_profile_fixture import PROFILE, RESERVATIONS


def prepare_image(segments, profile=PROFILE):
    return n.prepare_image(segments, profile=profile)


def N2L1(*args, profile=PROFILE, **kwargs):
    return n.N2L1(*args, profile=profile, **kwargs)


class Clock:
    def __init__(self):
        self.now = 10.0
        self.events = []

    def __call__(self):
        return self.now

    def sleep(self, seconds, *, deadline):
        self.events.append(('sleep', seconds, self.now, deadline))
        self.now += seconds

    def baud(self, value, *, deadline):
        self.events.append(('baud', value, self.now, deadline))


def image(firmware=b'ABCD12345', kernel=bytes(4100), dtb=b'dtb'):
    return prepare_image([
        Segment(role, RESERVATIONS[role][0], value, hashlib.sha256(value).hexdigest())
        for role, value in zip(('firmware', 'kernel', 'dtb'), (firmware, kernel, dtb))
    ])


class Peer:
    """Consumes stream in firmware command order; stores before W CRC ACK."""
    def __init__(self, clock, *, write_limit=1000000, read_limit=1000000):
        self.clock = clock
        self.write_limit = write_limit
        self.read_limit = read_limit
        self.tx = bytearray()
        self.rx = bytearray()
        self.raw_rx = bytearray()
        self.pending = bytearray()
        self.memory = {}
        self.commands = []
        self.calls = []
        self.reply_hook = lambda op, reply: reply
        self.io_hook = None
        self.after_hook = None
        self.go = (0x80200000, 0x83ff0000)   # the Linux `G <firmware> <dtb>`; monitor tests expect (0x80200000, 0)
        self.baud = 115200                    # the ROM's current rate (follows B); a baud-aware transport reads it
        self.go_baud = None                   # the ROM's rate when G arrived

    def _event(self, kind, count, deadline):
        self.calls.append((kind, count, deadline, self.clock()))
        if self.io_hook:
            self.io_hook(kind, len(self.calls))

    def write(self, data, *, deadline):
        self._event('write', len(data), deadline)
        n = min(len(data), self.write_limit)
        self.tx.extend(data[:n])
        self.pending.extend(data[:n])
        self._dispatch()
        if self.after_hook:
            self.after_hook('write', len(self.calls), deadline)
        return n

    def read(self, count, *, deadline):
        self._event('read', count, deadline)
        n = min(count, self.read_limit, len(self.rx))
        data = bytes(self.rx[:n])
        del self.rx[:n]
        self.raw_rx.extend(data)
        if self.after_hook:
            self.after_hook('read', len(self.calls), deadline)
        return data

    def _dispatch(self):
        while self.pending:
            op = chr(self.pending[0])
            header_len = {'P': 1, 'B': 3, 'W': 9, 'Z': 9, 'R': 9, 'G': 9}[op]
            if len(self.pending) < header_len:
                return
            address = length = None
            size = header_len
            if header_len == 9:
                address, length = struct.unpack('<II', self.pending[1:9])
                if op == 'W':
                    size += length + 4
            if len(self.pending) < size:
                return
            frame = bytes(self.pending[:size])
            del self.pending[:size]
            self.commands.append((op, address, length, frame, self.clock()))
            if op == 'P':
                reply = b'\x06N2L1'
            elif op == 'B':
                # 25 = 500 kbaud (the Linux flow's only B); 108 = back to 115200 (monitor set, before G).
                # Like the ROM, the ACK leaves at the old rate; the rate changes after it.
                assert frame in (b'B\x19\x00', b'B\x6c\x00')
                new_baud = 500000 if frame == b'B\x19\x00' else 115200
                reply = b'\x06'
            elif op == 'W':
                assert address % 4 == 0 and length % 4 == 0 and 4 <= length <= 65536
                data = frame[9:-4]
                self.memory.update((address+i, byte) for i, byte in enumerate(data))
                crc = zlib.crc32(data)
                reply = b'\x06' + struct.pack('<I', crc)
                if struct.unpack('<I', frame[-4:])[0] != crc:
                    reply = b'\x15\x01'
            elif op == 'Z':
                assert address % 4 == 0 and length % 4 == 0 and 4 <= length <= 65536
                self.memory.update((address+i, 0) for i in range(length))
                reply = b'\x06'
            elif op == 'R':
                assert 1 <= length <= 65536
                data = bytes(self.memory.get(address+i, 0xcc) for i in range(length))
                reply = b'\x06' + data + struct.pack('<I', zlib.crc32(data))
            else:
                assert (address, length) == self.go
                self.go_baud = self.baud
                reply = b'\x06'
            self.rx.extend(self.reply_hook(op, reply))
            if op == 'B':
                self.baud = new_baud


class Tests(unittest.TestCase):
    def client(self, img=None, **kw):
        clock = Clock()
        peer = Peer(clock)
        client = N2L1(img or image(), peer, clock=clock, deadline=1000,
                      command_seconds={op: 20 for op in 'PBWZRG'}, **kw)
        return client, peer, clock

    def fast(self, c, clock):
        c.ping()
        c.switch_to_500k(set_baud=clock.baud, sleep=clock.sleep)

    def no_more(self, c, peer):
        before = bytes(peer.tx)
        for action in (c.ping, c.load_verified, c.go,
                       lambda: c.switch_to_500k(set_baud=peer.clock.baud, sleep=peer.clock.sleep)):
            with self.assertRaises(Error):
                action()
            self.assertEqual(bytes(peer.tx), before)

    def test_full_flow_tails_zero_readback_and_one_G(self):
        c, p, t = self.client()
        self.fast(c, t)
        result = c.load_verified()
        self.assertEqual(result['verified_bytes'], 4116)
        self.assertEqual([r[0] for r in p.commands], list('PBPWRZRZRWR'))
        for seg in c.image.segments:
            padded = seg.data + bytes(-len(seg.data) % 4)
            self.assertEqual(bytes(p.memory[seg.address+i] for i in range(len(padded))), padded)
        self.assertEqual([r[2] for r in p.commands if r[0] == 'Z'], [4096, 4])
        p.reply_hook = lambda op, reply: reply + (b'boot\x00' if op == 'G' else b'')
        c.go()
        self.assertEqual(c.state, 'boot-pending')
        self.assertEqual(p.rx, b'boot\x00')
        self.no_more(c, p)

    def test_guard_order_and_elapsed(self):
        c, p, t = self.client()
        self.fast(c, t)
        b_time = p.commands[1][4]
        self.assertEqual([e[0] for e in t.events], ['sleep', 'baud', 'sleep'])
        self.assertGreaterEqual(t.events[1][2], b_time + .05)
        self.assertGreaterEqual(p.commands[2][4], t.events[1][2] + .05)

    def test_short_positive_IO_no_command_retry(self):
        c, p, t = self.client()
        p.write_limit, p.read_limit = 3, 2
        self.fast(c, t)
        c.load_verified()
        c.go()
        self.assertEqual([r[0] for r in p.commands], list('PBPWRZRZRWRG'))
        self.assertFalse(p.pending)

    def test_manual_wire_vector_and_independent_bitwise_crc(self):
        data = b'PBGWZR!?'
        crc = 0xffffffff
        for byte in data:
            crc ^= byte
            for _ in range(8):
                crc = (crc >> 1) ^ (0xedb88320 if crc & 1 else 0)
        crc ^= 0xffffffff
        self.assertEqual(zlib.crc32(b'123456789'), 0xcbf43926)
        c, p, t = self.client(image(data, bytes(4), b'D'))
        self.fast(c, t)
        c.load_verified()
        c.go()
        self.assertEqual(p.commands[0][3], b'P')
        self.assertEqual(p.commands[1][3], b'B\x19\x00')
        self.assertEqual(p.commands[3][3], b'W\x00\x00\x20\x80\x08\x00\x00\x00' + data + crc.to_bytes(4, 'little'))
        self.assertEqual(p.commands[4][3], b'R\x00\x00\x20\x80\x08\x00\x00\x00')
        self.assertEqual(p.commands[5][3], b'Z\x00\x00\x40\x80\x04\x00\x00\x00')
        self.assertEqual(p.commands[-1][3], b'G\x00\x00\x20\x80\x00\x00\xff\x83')
        self.assertEqual([r[0] for r in p.commands], list('PBPWRZRWRG'))

    def test_explicit_long_read_budget_and_no_hidden_five_second_limit(self):
        c, p, t = self.client(image(b'F', b'K', b'D'))
        self.fast(c, t)
        def slow_read(kind, current, deadline):
            if kind == 'read' and p.commands[-1][0] == 'R':
                t.now += 6
        p.after_hook = slow_read
        c.load_verified()  # Each R takes 18 seconds within its declared 20.
        self.assertGreater(t.now, 60)
        self.assertEqual(c.state, 'verified')

    def test_second_guard_early_and_posttransition_identity_failure(self):
        for mode in ('second_early', 'post_identity'):
            c, p, t = self.client()
            c.ping()
            sleeps = 0
            def sleep(seconds, *, deadline):
                nonlocal sleeps
                sleeps += 1
                if mode != 'second_early' or sleeps == 1:
                    t.sleep(seconds, deadline=deadline)
            if mode == 'post_identity':
                p.reply_hook = lambda op, reply: b'\x06N2A1' if op == 'P' else reply
            with self.assertRaises(Error):
                c.switch_to_500k(set_baud=t.baud, sleep=sleep)
            self.assertEqual(sum(e[0] == 'baud' for e in t.events), 1)
            self.no_more(c, p)

    def test_max_chunk_and_large_artifact(self):
        c, p, t = self.client(image(bytes(range(256))*257, b'K', b'D'), chunk_size=65536)
        self.fast(c, t)
        c.load_verified()
        self.assertEqual([r[2] for r in p.commands if r[0] == 'W'], [65536, 256, 4, 4])
        self.assertEqual([r[2] for r in p.commands if r[0] == 'R'], [65536, 256, 4, 4])

    def test_zero_max_chunk_also_read_back(self):
        c, p, t = self.client(image(bytes(65537), b'K', b'D'), chunk_size=65536)
        self.fast(c, t)
        c.load_verified()
        self.assertEqual([r[2] for r in p.commands if r[0] == 'Z'], [65536, 4])
        self.assertEqual([r[2] for r in p.commands if r[0] == 'R'], [65536, 4, 4, 4])

    def test_immutable_input_snapshot_and_client_property(self):
        original = bytearray(b'firmware')
        img = image(original)
        original[:] = b'XXXXXXXX'
        c, p, t = self.client(img)
        with self.assertRaises(AttributeError):
            c.image = image(b'new')
        with self.assertRaises(dataclasses.FrozenInstanceError):
            img.segments[0].data = b'new'
        self.fast(c, t)
        c.load_verified()
        self.assertEqual(bytes(p.memory[0x80200000+i] for i in range(8)), b'firmware')

    def test_invalid_layouts_hashes_workspace_overlap_empty_before_IO(self):
        rows = list(image().segments)
        cases = [rows[:2], rows + rows[:1], [rows[0], rows[0], rows[2]]]
        for bad in (dataclasses.replace(rows[0], address=0x80100000),
                    dataclasses.replace(rows[0], address=0x80200001),
                    dataclasses.replace(rows[0], address=0x80400000),
                    dataclasses.replace(rows[0], address=0x100000000),
                    dataclasses.replace(rows[0], role='arbitrary'),
                    dataclasses.replace(rows[0], sha256='0'*64),
                    dataclasses.replace(rows[0], data=b'', sha256=hashlib.sha256(b'').hexdigest())):
            cases.append([bad, rows[1], rows[2]])
        for case in cases:
            with self.subTest(case=str(case)[:100]), self.assertRaises(ValueError):
                prepare_image(case)
        for role, (start, end) in RESERVATIONS.items():
            # Only allocate one reservation at a time; largest 32 MiB.
            too_large = bytes(end-start+1)
            bad = Segment(role, start, too_large, hashlib.sha256(too_large).hexdigest())
            with self.assertRaises(ValueError):
                prepare_image([bad if s.role == role else s for s in rows])
        p = Peer(Clock())
        with self.assertRaises(ValueError):
            N2L1(Image(tuple(cases[0])), p, clock=p.clock, deadline=100,
                  command_seconds={o: 1 for o in 'PBWZRG'})
        self.assertEqual(p.calls, [])

    def test_reservation_end_is_exclusive_padding_fits(self):
        value = bytes(65535)
        c, p, t = self.client(image(b'F', b'K', value), chunk_size=65536)
        self.fast(c, t)
        c.load_verified()
        self.assertEqual(max(p.memory), 0x83ffffff)

    def test_invalid_chunk_budget_clock_before_IO(self):
        for chunk in (0, 1, 3, 5, 65540, True):
            with self.assertRaises(ValueError):
                self.client(chunk_size=chunk)
        p = Peer(Clock())
        for budgets in ({}, {o: float('inf') for o in 'PBWZRG'}, {o: 0 for o in 'PBWZRG'}):
            with self.assertRaises(ValueError):
                N2L1(image(), p, clock=p.clock, deadline=100, command_seconds=budgets)
        self.assertEqual(p.calls, [])

    def test_premature_G_and_order_no_IO(self):
        c, p, t = self.client()
        for action in (c.go, c.load_verified):
            with self.assertRaises(Error):
                action()
        self.assertEqual(p.calls, [])
        self.fast(c, t)
        with self.assertRaises(Error):
            c.go()
        self.assertNotIn('G', [r[0] for r in p.commands])

    def test_each_command_NAK_stops_and_preserves_tail(self):
        for bad in 'PBWZRG':
            with self.subTest(command=bad):
                c, p, t = self.client()
                p.reply_hook = lambda op, reply: b'\x15\x02TAIL' if op == bad else reply
                with self.assertRaises(Error):
                    self.fast(c, t)
                    c.load_verified()
                    c.go()
                self.assertTrue(c.poisoned)
                self.assertEqual(p.commands[-1][0], bad)
                self.assertEqual(p.rx, b'\x02TAIL')
                self.no_more(c, p)

    def test_bad_identity_no_B(self):
        c, p, t = self.client()
        p.reply_hook = lambda op, reply: b'\x06N2A1'
        with self.assertRaises(Error):
            c.ping()
        self.no_more(c, p)

    def test_terminal_loader_truncation_never_grants_retry_or_G(self):
        # A terminal loader can stop at any response byte; no NAK2 is promised.
        for bad in 'WR':
            for keep in (0, 1, 2, 4):
                with self.subTest(command=bad, prefix=keep):
                    c, p, t = self.client()
                    self.fast(c, t)
                    p.reply_hook = lambda op, reply: reply[:keep] if op == bad else reply
                    with self.assertRaises(Error):
                        c.load_verified()
                    self.assertTrue(c.poisoned)
                    self.assertEqual(p.commands[-1][0], bad)
                    self.assertNotIn('G', [r[0] for r in p.commands])
                    self.no_more(c, p)

    def test_queued_banner_not_consumed_or_purged_to_retry_P(self):
        c, p, t = self.client()
        p.rx.extend(b'n2l-boot N2L1\r\n')
        with self.assertRaises(Error):
            c.ping()
        self.assertEqual(p.tx, b'P')
        self.assertEqual(p.raw_rx, b'n')
        self.assertEqual(p.rx, b'2l-boot N2L1\r\n\x06N2L1')
        self.no_more(c, p)

    def test_crc_and_valid_crc_wrong_readback(self):
        for mode in ('write_crc', 'read_crc', 'read_data'):
            c, p, t = self.client()
            self.fast(c, t)
            def corrupt(op, reply):
                if mode == 'write_crc' and op == 'W':
                    return reply[:-1] + bytes([reply[-1] ^ 1])
                if op == 'R' and mode == 'read_crc':
                    return reply[:-1] + bytes([reply[-1] ^ 1])
                if op == 'R' and mode == 'read_data':
                    data = bytes([reply[1] ^ 1]) + reply[2:-4]
                    return b'\x06' + data + struct.pack('<I', zlib.crc32(data))
                return reply
            p.reply_hook = corrupt
            with self.assertRaises(Error):
                c.load_verified()
            self.assertEqual(c.verified_bytes, 0)
            self.assertTrue(p.memory)  # W may already have changed the target.
            self.no_more(c, p)

    def test_zero_readback_wrong_with_valid_crc_fails(self):
        c, p, t = self.client(image(bytes(4), b'K', b'D'))
        self.fast(c, t)
        p.reply_hook = lambda op, reply: (b'\x06BAD!' + struct.pack('<I', zlib.crc32(b'BAD!'))
                                        if op == 'R' else reply)
        with self.assertRaises(Error):
            c.load_verified()
        self.assertEqual(c.verified_bytes, 0)
        self.no_more(c, p)

    def test_prefix_diagnostic_only_after_complete_matching_R(self):
        c, p, t = self.client()
        self.fast(c, t)
        p.reply_hook = lambda op, reply: b'\x15\x01' if op == 'Z' else reply
        with self.assertRaises(Error):
            c.load_verified()
        self.assertEqual(c.verified_bytes, 12)
        self.no_more(c, p)

    def test_empty_read_and_zero_write_uncertain_stop(self):
        for kind in ('read', 'write'):
            c, p, t = self.client()
            setattr(p, kind+'_limit', 0)
            with self.assertRaises(Error):
                c.ping()
            self.no_more(c, p)

    def test_invalid_return_types_and_overlong_IO(self):
        for kind, value in [('write', True), ('write', 999), ('write', -1),
                            ('read', bytearray(b'\x06')), ('read', b'\x06N2L1')]:
            c, p, t = self.client()
            setattr(p, kind, lambda *a, **k: value)
            with self.assertRaises(Error):
                c.ping()
            self.no_more(c, p)

    def test_every_IO_exception_in_full_small_flow_is_terminal(self):
        baseline, peer, clock = self.client(image(b'F', bytes(4), b'D'))
        self.fast(baseline, clock)
        baseline.load_verified()
        baseline.go()
        for index in range(1, len(peer.calls)+1):
            c, p, t = self.client(image(b'F', bytes(4), b'D'))
            def fail(kind, current):
                if current == index:
                    raise OSError('injected uncertain I/O')
            p.io_hook = fail
            with self.assertRaises(OSError):
                self.fast(c, t)
                c.load_verified()
                c.go()
            self.assertEqual(len(p.calls), index)
            self.no_more(c, p)

    def test_every_late_IO_return_preserves_raw_and_stops(self):
        baseline, peer, clock = self.client(image(b'F', bytes(4), b'D'))
        self.fast(baseline, clock)
        baseline.load_verified()
        baseline.go()
        for index in range(1, len(peer.calls)+1):
            c, p, t = self.client(image(b'F', bytes(4), b'D'))
            def late(kind, current, deadline):
                if current == index:
                    t.now = deadline
            p.after_hook = late
            with self.assertRaises(Error):
                self.fast(c, t)
                c.load_verified()
                c.go()
            self.assertEqual(len(p.calls), index)
            self.assertTrue(p.tx)
            self.no_more(c, p)

    def test_callback_failure_early_guard_and_guard_budget(self):
        for mode in ('sleep_error', 'baud_error', 'early', 'budget'):
            c, p, t = self.client()
            c.ping()
            def fail(*a, **kw):
                raise OSError('callback failure')
            sleep = fail if mode == 'sleep_error' else ((lambda *a, **kw: None) if mode == 'early' else t.sleep)
            if mode == 'budget':
                t.now = 999.96
            with self.assertRaises((Error, OSError)):
                c.switch_to_500k(set_baud=fail if mode == 'baud_error' else t.baud, sleep=sleep)
            self.assertEqual([r[0] for r in p.commands], ['P', 'B'])
            self.no_more(c, p)

    def test_clock_regression_and_expired_before_command_no_IO(self):
        for now in (9, 1000, float('nan')):
            c, p, t = self.client()
            t.now = now
            with self.assertRaises(Error):
                c.ping()
            self.assertEqual(p.calls, [])
            self.no_more(c, p)

    def test_G_lost_ACK_never_retry(self):
        c, p, t = self.client()
        self.fast(c, t)
        c.load_verified()
        p.reply_hook = lambda op, reply: b'' if op == 'G' else reply
        with self.assertRaises(Error):
            c.go()
        self.assertEqual(sum(r[0] == 'G' for r in p.commands), 1)
        self.no_more(c, p)


class IndependentPeer:
    """Separate complete-frame model, independent of the authored test peer."""
    def __init__(self):
        self.now = 1.0
        self.reply = b''
        self.mem = {}
        self.ops = []
        self.tx = self.rx = 0
        self.fail_at = None

    def clock(self): return self.now

    def sleep(self, seconds, *, deadline): self.now += seconds

    def baud(self, value, *, deadline):
        assert value == 500000

    def write(self, data, *, deadline):
        assert not self.reply, 'host transmitted before consuming previous reply'
        self.tx += len(data); self.now += len(data) / 50000
        op = chr(data[0]); self.ops.append(op)
        if op == 'P': self.reply = b'\x06N2L1'
        elif op == 'B':
            assert data == b'B\x19\x00'; self.reply = b'\x06'
        elif op == 'G':
            assert data == b'G\x00\x00\x20\x80\x00\x00\xff\x83'
            self.reply = b'\x06BOOT'
        else:
            address, count = struct.unpack('<II', data[1:9])
            assert 4 <= count <= 4096 and count % 4 == 0 and address % 4 == 0
            if op == 'W':
                value = data[9:-4]
                assert len(value) == count and int.from_bytes(data[-4:], 'little') == zlib.crc32(value)
                self.mem[address] = value
                self.reply = b'\x06' + data[-4:]
            elif op == 'Z':
                assert len(data) == 9
                self.mem[address] = bytes(count); self.reply = b'\x06'
            else:
                assert op == 'R' and len(data) == 9
                value = self.mem[address]
                assert len(value) == count
                if self.fail_at == address:
                    value = bytes([value[0] ^ 1]) + value[1:]
                self.reply = b'\x06' + value + zlib.crc32(value).to_bytes(4, 'little')
        return len(data)

    def read(self, count, *, deadline):
        value, self.reply = self.reply[:count], self.reply[count:]
        self.rx += len(value); self.now += len(value)/50000
        return value


class ProfileTests(unittest.TestCase):
    def write(self, directory, value):
        path = Path(directory)/'profile.json'
        path.write_text(json.dumps(value))
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    def test_profile_geometry_clock_and_immutability(self):
        with tempfile.TemporaryDirectory(dir=n.ROOT/'workdir') as directory:
            path, digest = self.write(directory, fixture.value())
            p = n.load_profile(path, approved_sha256=digest)
            with self.assertRaisesRegex(ValueError, 'approved'):
                n.load_profile(path, approved_sha256=None)
        regions = n.n2l_boot.pinned_layout()
        self.assertEqual((p['control_divisor'], p['fast_divisor']), (25, 25))
        for role, (start, end) in p['reservations'].items():
            self.assertEqual((start, end-start), (regions[role]['base'], regions[role]['size']))
        with self.assertRaises(TypeError): p['uart']['control_baud'] = 1
        self.assertFalse(any('authoriz' in key or 'eligible' in key for key in p))

    def test_profile_bad_fields_hashes_bauds_and_geometry_fail_closed(self):
        original = fixture.value()
        edits = [lambda p: p.update(authorization=True),
                 lambda p: p.update(schema='n2l.console-loader.v1'),      # the retired v1 profile
                 lambda p: p.pop('binding'),
                 lambda p: p['limits']['command_seconds'].update(G=3),     # not the current wire contract
                 lambda p: p['provenance'].update(codec_prototype_sha256='e'*64),   # not the canonical codec
                 lambda p: p.pop('hardware'),
                 lambda p: p['hardware'].update(rom_mif_sha256=''),
                 lambda p: p['provenance']['current_protocol'].update(sha256='0'*64),
                 lambda p: p['provenance']['current_protocol'].update(path='src/other.c'),
                 lambda p: p['provenance']['qualified_protocol'].update(source_head='0'*40),
                 lambda p: p['provenance']['qualified_protocol'].update(path='../escape'),
                 lambda p: p['uart'].update(control_baud=115200),        # the retired v1 rates
                 lambda p: p['uart'].update(console_baud=115200),
                 lambda p: p['uart'].update(fast_baud=499999),
                 lambda p: p['uart'].update(fast_baud=True),
                 lambda p: p['uart'].update(guard_seconds=0),
                 lambda p: p['limits'].update(chunk_bytes=3),
                 lambda p: p['limits'].update(whole_seconds=3601),
                 lambda p: p.update(entry_role='kernel'),
                 lambda p: p.update(layout='../../map.yaml'),
                 lambda p: p.update(layout_sha256='0'*64),
                 lambda p: p['uart'].update(clock_source='../escape')]
        with tempfile.TemporaryDirectory(dir=n.ROOT/'workdir') as directory:
            for edit in edits:
                value = copy.deepcopy(original); edit(value)
                path, digest = self.write(directory, value)
                with self.subTest(edit=edit), self.assertRaises(ValueError):
                    n.load_profile(path, approved_sha256=digest)
            value = copy.deepcopy(original); value['provenance']['codec_prototype_sha256'] = 'e'*64
            path, digest = self.write(directory, value)
            with self.assertRaisesRegex(ValueError, 'canonical codec prototype'):
                n.load_profile(path, approved_sha256=digest)
            path, digest = self.write(directory, original)
            n.load_profile(path, approved_sha256=digest)                   # the unedited fixture admits
            for bad in ('workspace', 'overlap', 'ram'):
                regions = n.n2l_boot.pinned_layout()
                if bad == 'workspace': regions['firmware']['base'] = regions['n2l_data']['base']
                elif bad == 'overlap': regions['kernel']['base'] = regions['firmware']['base']
                else: regions['dtb']['base'] = 1 << 32
                with patch.object(n.n2l_boot, 'pinned_layout', return_value=regions):
                    with self.assertRaises(ValueError): n.load_profile(path, approved_sha256=digest)

    def binding_fixture(self, root, protocol_manifest=None):
        """Synthetic immutable compile closure; no tool execution/real identity."""
        project = root/'project'
        wd = project/'fpga'
        (wd/'output_files').mkdir(parents=True)
        (project/'boot').mkdir()
        binary = b'\x13\0\0\0'
        padded = binary+bytes(4096-len(binary))
        hex_data = ''.join(padded[i:i+16][::-1].hex()+'\n' for i in range(0,4096,16)).encode()
        select = 'set_parameter -name BOOT_ROM_HEX_NAME "rom.mif"'
        old_qsf = (select+'\n').encode()
        mif = ('WIDTH=128;\nDEPTH=256;\nADDRESS_RADIX=HEX;\nDATA_RADIX=HEX;\nCONTENT BEGIN\n'+
               ''.join(f'{i:02x} : {row};\n' for i, row in enumerate(hex_data.decode().splitlines()))+'END;\n').encode()
        qualified = fixture.value()['provenance']['qualified_protocol']
        dts = 'src/nand2linux/sw/platform/nand2linux.dts'
        dtb = b'synthetic DTB'
        manifest = json.dumps(protocol_manifest if protocol_manifest is not None else
                              {'protocol':'N2L1', 'inputs':{qualified['path']:qualified['sha256'],
                                                           dts: hashlib.sha256((n.ROOT/dts).read_bytes()).hexdigest()},
                               'outputs':{'nand2linux.dtb': hashlib.sha256(dtb).hexdigest()}}).encode()
        files = {'boot/boot_loader.bin': binary, 'boot/n2l_boot_rom.hex': hex_data, 'boot/nand2linux.dtb': dtb,
                 'boot/manifest.json': manifest, 'fpga/rom.mif': mif,
                 'fpga/design.qsf': old_qsf+b'# known recorded tool addition\n'}
        for name, data in files.items(): (project/name).write_bytes(data)
        sof = b'FAKE SOF; NOT DEVICE INPUT'
        (wd/'output_files/design.sof').write_bytes(sof)
        hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
        before = hashlib.sha256(old_qsf).hexdigest()
        inputs = {'project': 'design', 'qsf': 'fpga/design.qsf',
                  'files': dict(hashes, **{'fpga/design.qsf': before}),
                  'rom_images': {'instance': {'hex_sha256': hashes['boot/n2l_boot_rom.hex'],
                    'mif_sha256': hashes['fpga/rom.mif'], 'depth': 256, 'data_width': 128,
                    'line_count': 256, 'mif': 'rom.mif', 'qsf_parameter_line': select}}}
        (project/'inputs.json').write_text(json.dumps(inputs))
        value = fixture.value()
        value['payloads']['dtb'] = hashlib.sha256(dtb).hexdigest()      # the DTB the bound boot build produced
        hw = value['hardware']
        hw.update(snapshot_sha256=hashlib.sha256((project/'inputs.json').read_bytes()).hexdigest(),
                  sof_sha256=hashlib.sha256(sof).hexdigest(), rom_hex_sha256=hashes['boot/n2l_boot_rom.hex'],
                  rom_mif_sha256=hashes['fpga/rom.mif'], rom_bin_sha256=hashes['boot/boot_loader.bin'],
                  boot_manifest_sha256=hashes['boot/manifest.json'], compiled_qsf_sha256=hashes['fpga/design.qsf'])
        # The retained-replay form: an original record whose failure was adjudicated by an accepted
        # offline replay that changed only the decoded version text.
        step = lambda phase: {'phase': phase, 'exit_code': 0, 'start': 1, 'end': 2, 'timeout_seconds': 3,
                              'native_remaining': []}
        record = {'snapshot_manifest_sha256': hw['snapshot_sha256'], 'commit': hw['source_head'],
                  'status': 'FAIL', 'error': 'synthetic decode failure', 'quartus_version': None,
                  'native_remaining': [], 'steps': [step('full_compile'), step('timing_audit')],
                  'mutated_files': {'fpga/design.qsf': {'before': before, 'after': hw['compiled_qsf_sha256']}},
                  'reports': {'design.sof': hw['sof_sha256']}}
        (root/'acceptance-run-record.json').write_text(json.dumps(record))
        hw['record_sha256'] = hashlib.sha256((root/'acceptance-run-record.json').read_bytes()).hexdigest()
        provenance = dict(original_record_sha256=hw['record_sha256'], source_commit=hw['source_head'],
                          original_status='FAIL', native_rerun=False,
                          original_error_sha256=hashlib.sha256(record['error'].encode()).hexdigest(),
                          acceptance_commit='a'*40, acceptance_verifier_sha256='b'*64, acceptance_config_sha256='c'*64)
        replay = dict(record, quartus_version='synthetic version', offline_replay_provenance=provenance)
        for name, data, key in (('replay.json', replay, 'replay_sha256'),
                                ('fit.json', dict(status='PASS', failures=[], blocked=[]), 'fit_sha256')):
            (root/name).write_text(json.dumps(data)); hw[key] = hashlib.sha256((root/name).read_bytes()).hexdigest()
        return fixture.admit(value)

    def test_qualified_protocol_requires_exact_bound_manifest(self):
        for key,value in (('path','src/other.c'),('sha256','0'*64),('source_head','0'*40)):
            profile=fixture.value()
            profile['provenance']['qualified_protocol'][key]=value
            with self.assertRaisesRegex(ValueError,'qualified protocol'):fixture.admit(profile)
        for manifest in ({'protocol':'N2L1','inputs':{}},{'protocol':'other','inputs':{}}):
            with tempfile.TemporaryDirectory(dir=n.ROOT/'workdir') as directory:
                root=Path(directory);profile=self.binding_fixture(root,manifest)
                with self.assertRaisesRegex(ValueError,'qualified protocol'):n.verify_binding(root,profile=profile)

    def test_binding_missing_altered_symlink_or_unsafe_path(self):
        for target in ('project/inputs.json', 'acceptance-run-record.json',
                       'project/boot/boot_loader.bin', 'project/boot/n2l_boot_rom.hex',
                       'project/fpga/rom.mif', 'project/fpga/design.qsf',
                       'project/fpga/output_files/design.sof'):
            with self.subTest(target=target), tempfile.TemporaryDirectory(dir=n.ROOT/'workdir') as directory:
                root = Path(directory)
                profile = self.binding_fixture(root)
                verify = lambda: n.verify_binding(root, profile=profile)
                result = verify()
                self.assertIn('no live identity', result['meaning'])
                original = (root/target).read_bytes()
                (root/target).write_bytes(original+b'changed')
                with self.assertRaises(ValueError): verify()
                (root/target).unlink()
                with self.assertRaises(ValueError): verify()
                (root/'alias').write_bytes(original)
                (root/target).symlink_to(root/'alias')
                with self.assertRaises(ValueError): verify()
        for path in ('../outside', '/absolute', None):
            with self.assertRaises(ValueError): n._under('/evidence', path)

    def test_fast_identify_full_read_only_verification_and_boot_pending(self):
        img = image()
        clock = Clock(); peer = Peer(clock)
        for segment in img.segments:
            padded = segment.data+bytes(-len(segment.data)%4)
            peer.memory.update((segment.address+i, value) for i, value in enumerate(padded))
        client = N2L1(img, peer, clock=clock, deadline=1000)
        client.identify(PROFILE['uart']['fast_baud'])
        self.assertEqual(client.state, 'fast')
        result = client.verify_existing()
        self.assertEqual(result['verified_bytes'], img.padded_bytes)
        self.assertEqual(set(row[0] for row in peer.commands), {'P','R'})
        peer.reply_hook = lambda op, reply: reply+(b'boot tail' if op == 'G' else b'')
        client.go()
        self.assertEqual(client.state, 'boot-pending')
        self.assertEqual(peer.rx, b'boot tail')
        count = len(peer.tx)
        for operation in (client.go, client.verify_existing, client.ping):
            with self.assertRaises(Error): operation()
        self.assertEqual(len(peer.tx), count)

    def test_existing_image_mismatch_and_explicit_poison_no_later_io(self):
        for poisoned in (False, True):
            clock = Clock(); peer = Peer(clock)
            client = N2L1(image(), peer, clock=clock, deadline=1000)
            with self.assertRaises(ValueError): client.identify(12345)
            self.assertEqual(peer.calls, [])
            client.identify(PROFILE['uart']['fast_baud'])
            if poisoned: client.poison()
            with self.assertRaises(Error): client.verify_existing()
            self.assertTrue(client.poisoned)
            count = len(peer.tx)
            with self.assertRaises(Error): client.go()
            self.assertEqual(len(peer.tx), count)

    def test_caller_poison_during_io_stops_current_operation(self):
        clock = Clock(); peer = Peer(clock)
        client = N2L1(image(), peer, clock=clock, deadline=1000)
        peer.after_hook = lambda *args: client.poison()
        with self.assertRaises(Error): client.identify(PROFILE['uart']['control_baud'])
        self.assertEqual(peer.tx, b'P')
        self.assertEqual(len(peer.calls), 1)
        self.assertEqual(client.state, 'poisoned')
        with self.assertRaises(Error): client.ping()
        self.assertEqual(len(peer.calls), 1)


class IndependentHostCases(unittest.TestCase):
    """Adapted independent host cases.
    Source test_host_independent.py SHA256
    68dd84b59a689fa4432d238b65f6f5c4d3db44934ed5f08f9c0fc76c747fa4a5.
    """
    def make(self):
        rows = []
        for role in PROFILE['roles']:
            data = bytes(4096) if role == 'kernel' else role.encode()
            rows.append(Segment(role, RESERVATIONS[role][0], data, hashlib.sha256(data).hexdigest()))
        peer = IndependentPeer()
        client = N2L1(prepare_image(rows), peer, clock=peer.clock, deadline=3600,
                      command_seconds={o: 10 for o in 'PBWZRG'})
        return client, peer

    def fast(self, client, peer):
        client.ping(); client.switch_to_500k(set_baud=peer.baud, sleep=peer.sleep)

    def test_valid_crc_wrong_bytes_each_role_stops_before_G(self):
        for address, _ in RESERVATIONS.values():
            c,p=self.make(); self.fast(c,p); p.fail_at=address
            with self.assertRaises(Error): c.load_verified()
            before=(p.tx,p.rx)
            with self.assertRaises(Error): c.go()
            self.assertEqual((p.tx,p.rx),before); self.assertNotIn('G',p.ops)

    def test_deadline_including_full_read_at_exact_end(self):
        c,p=self.make(); self.fast(c,p)
        original=p.read
        def read(count, *, deadline):
            value=original(count,deadline=deadline)
            if p.ops[-1]=='R': p.now=deadline
            return value
        p.read=read
        with self.assertRaises(Error): c.load_verified()
        self.assertTrue(c.poisoned); self.assertEqual(c.verified_bytes,0)
        self.assertNotIn('G',p.ops)


if __name__ == '__main__':
    unittest.main(verbosity=2)
