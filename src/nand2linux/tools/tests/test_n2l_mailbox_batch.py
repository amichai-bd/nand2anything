"""Batched native bridge sequences keep the unbatched packets, stops and uncertainty.

The in-process adapter executes the embedded native P source against the
existing PacketBridge hardware model; the subprocess case runs the whole script.
"""
import io
import struct
import subprocess
import sys
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools.tests.native_fakes import with_fake_comm
from src.nand2linux.tools import n2l_hostbridge_client as hb
from src.nand2linux.tools import n2l_mailbox_transport as transport
from src.nand2linux.tools import n2l_mailbox_wire as wire
from src.nand2linux.tools import n2l_workbench_wire as files
from src.nand2linux.tools.n2l_live import ProtocolError
from src.nand2linux.tools.tests.test_n2l_mailbox_host import Memory
from src.nand2linux.tools.tests.test_n2l_mailbox_native import PacketBridge


class Port:
    """pyserial surface over PacketBridge: one driver write per packet or payload."""
    write_timeout = None

    def __init__(self, bridge):
        self.bridge = bridge

    def write(self, data):
        return self.bridge.write_bridge(bytes(data), deadline=None)

    def read(self, count):
        return self.bridge.read_binary(count, deadline=None)


def native(port, clock=time):
    namespace = dict(time=clock, p=port, bound=lambda remaining: None)
    exec(core._WINDOWS_BRIDGE_SEQUENCE, namespace)
    return namespace


class SequenceBridge(PacketBridge):
    """PacketBridge plus the native P operation and the real host reply check."""
    def __init__(self, memory):
        super().__init__(memory)
        self.native = native(Port(self))
        self.exchanges, self.sequences, self.replies = 0, [], []
        self.adapter = object.__new__(core.WindowsSerial)
        self.adapter._unknown = lambda reason: setattr(self.adapter, 'close_error', reason)

    def bridge_sequence(self, data, count, *, deadline):
        assert 24 <= len(data) <= core.BRIDGE_SEQUENCE_BYTES and 1 <= count <= core.BRIDGE_SEQUENCE_ITEMS
        self.exchanges += 1
        items = self.native['bridge_items'](data)
        self.sequences.append(items)
        code, done, rx = self.native['bridge_sequence'](items, time.monotonic() + 1.5)
        self.replies.append((done, code))
        return self.adapter._sequence_reply(done.to_bytes(2, 'big') + bytes([code]) + bytes(rx), count)


def fault(message):
    raise core.ConsoleError(message)


def session(target, events):
    return SimpleNamespace(t=target, _check_stop=lambda: None, _guest_write_guard=lambda: None,
                           event=lambda kind, **data: events.append((kind, data)), tx=io.BytesIO(),
                           _retain=lambda data: None, fault=fault, sleep=lambda _: None)


class PendingMemory(Memory):
    """A guest whose status stays pending for ``pending`` reads after each commit."""
    def __init__(self, pending=0):
        super().__init__()
        self.pending, self.left = pending, 0
        self.reply = self.answer

    @staticmethod
    def answer(data):
        request = wire.Record.decode(data, response=False)
        body = {wire.HELLO: wire.CAPABILITY, wire.EXCHANGE: b'\0\0'}.get(request.opcode, b'')
        return wire.Record(request.opcode, request.transaction, 123, request.nonce, bytes(4)+body, True).encode()

    def read32(self, address):
        if address == transport.MAILBOX+4 and self.left:
            self.left -= 1
            return 1
        return super().read32(address)

    def write32(self, address, value):
        super().write32(address, value)
        if address == transport.MAILBOX+8:
            self.left = self.pending


class Flow:
    def __init__(self, batched, *, pending=0):
        self.memory = PendingMemory(pending)
        self.target = (SequenceBridge if batched else PacketBridge)(self.memory)
        self.events = []
        self.bridge = transport.BridgeMemory(session(self.target, self.events), lambda *_: None)
        self.bridge.token = 0x5eed
        self.bridge.claim()
        now = [0.0]
        self.mailbox = transport.Mailbox(self.bridge, SimpleNamespace(update=lambda **_: None), nonce=8,
                                         clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0]+s),
                                         event=lambda kind, **data: self.events.append((kind, data)))

    def copy(self, size):
        accepted = []
        self.mailbox.open(expected_epoch=123)
        chunk = files.Request(files.Operation.CHUNK, data=bytes(i % 251 for i in range(size))).frame(8, 1, 1, block=True)
        replies = [self.mailbox.exchange([chunk], accepted=accepted.append), self.mailbox.exchange()]
        self.mailbox.close()
        self.bridge.release()
        return accepted, replies


class ByteIdentityTests(unittest.TestCase):
    def test_batched_wire_bytes_match_unbatched_for_the_same_requests(self):
        for size, pending in ((0, 0), (1000, 2), (33632, 1)):
            with self.subTest(size=size, pending=pending):
                plain, batched = Flow(False, pending=pending), Flow(True, pending=pending)
                self.assertEqual(plain.copy(size), batched.copy(size))
                self.assertEqual(plain.target.requests, batched.target.requests)
                self.assertEqual(plain.memory.writes, batched.memory.writes)
                # Checks, commit+first poll, response body: three sequences, plus one per
                # later poll and per further 14 window bursts (4096-byte request bound).
                for kind, data in batched.events:
                    if kind == 'mailbox-request':
                        bursts = -(-data['request_bytes'] // 256)
                        self.assertLessEqual(data['sequences'], 3 + data['polls'] + (bursts-1) // 14)
                for items in batched.target.sequences:
                    self.assertLessEqual(len(items), core.BRIDGE_SEQUENCE_ITEMS)
                    self.assertLessEqual(sum(24 + len(body or b'') for *_, body in items), core.BRIDGE_SEQUENCE_BYTES)
                labels = [data['label'] for kind, data in batched.events if kind == 'mailbox-request']
                self.assertEqual(labels, ['hello', 'open', 'file-chunk', 'poll', 'close'])
                chunk = [data for kind, data in batched.events if kind == 'mailbox-request'][2]
                self.assertEqual(chunk['polls'], pending)
                self.assertEqual(chunk['native_exchanges'], chunk['sequences'])
                self.assertGreater(chunk['packets'], 2*chunk['sequences'])
                self.assertIn('packets', [d for k, d in plain.events if k == 'mailbox-request'][2])


class StopTests(unittest.TestCase):
    def run_store(self, batched, refuse):
        memory = Memory()
        target = (SequenceBridge if batched else PacketBridge)(memory)
        original = target.write_bridge
        def write(packet, *, deadline):
            count = original(packet, deadline=deadline)
            if len(packet) == 16 and refuse(packet):
                head = target.rx[-16:]
                head[2] = 0x05  # DECODE_MISS refusal of this header
                head[14:16] = hb.crc16(head[:14]).to_bytes(2, 'big')
                target.rx[-16:] = head
                target.bulk_pending = None
            return count
        target.write_bridge = write
        bridge = transport.BridgeMemory(session(target, []), lambda *_: None)
        bridge.claim()
        del target.requests[:]
        accepted = []
        with self.assertRaises((core.ConsoleError, ProtocolError)) as raised:
            bridge.run([transport.Store(transport.WINDOW, b'x'*1000, accepted.append),
                        transport.Write(transport.MAILBOX+16, 1000), transport.Write(transport.MAILBOX+8, 1)])
        return str(raised.exception), accepted, list(target.requests), getattr(target, 'replies', None)

    def test_first_failed_packet_stops_with_exact_accepted_prefix(self):
        third = lambda packet: packet[2] == hb.CMD['WRITE_BURST'] and packet[4:8] == (transport.WINDOW+512).to_bytes(4, 'little')
        plain, batched = self.run_store(False, third), self.run_store(True, third)
        self.assertEqual(plain[:3], batched[:3])
        message, accepted, requests, replies = batched
        self.assertIn('not admitted', message)
        self.assertEqual(accepted, [256, 512])
        self.assertEqual([len(p) for p in requests], [16, 258, 16, 258, 16])  # no refused payload, no later packet
        self.assertEqual(replies, [(2, core.SEQUENCE_REFUSED)])

    def test_descriptor_refusal_stops_before_commit(self):
        refuse = lambda packet: packet[2] == hb.CMD['WRITE'] and packet[4:8] == (transport.MAILBOX+16).to_bytes(4, 'little')
        plain, batched = self.run_store(False, refuse), self.run_store(True, refuse)
        self.assertEqual(plain[:3], batched[:3])
        self.assertIn('mismatch or refusal', batched[0])
        self.assertFalse(any(p[2] == hb.CMD['WRITE'] and p[4:8] == (transport.MAILBOX+8).to_bytes(4, 'little')
                             for p in batched[2] if len(p) == 16))


class UncertaintyTests(unittest.TestCase):
    def test_lost_commit_reply_is_never_replayed(self):
        flow = Flow(True)
        flow.target.native['BRIDGE_PHASE_S'] = 0.02
        original = flow.target.write_bridge
        def lose(packet, *, deadline):
            count = original(packet, deadline=deadline)
            if len(packet) == 16 and packet[2] == hb.CMD['WRITE'] and packet[4:8] == (transport.MAILBOX+8).to_bytes(4, 'little'):
                del flow.target.rx[-16:]
            return count
        flow.target.write_bridge = lose
        with self.assertRaisesRegex(core.ConsoleError, 'response missing'):
            flow.mailbox.request(wire.HELLO)
        commits = [p for p in flow.target.requests if len(p) == 16 and p[2] == hb.CMD['WRITE']
                   and p[4:8] == (transport.MAILBOX+8).to_bytes(4, 'little')]
        self.assertEqual(len(commits), 1)
        self.assertEqual(flow.target.replies[-1][1], core.SEQUENCE_MISSING)
        count = len(flow.target.requests)
        with self.assertRaisesRegex(ProtocolError, 'unresolved'):
            flow.mailbox.request(wire.OPEN)
        self.assertEqual(len(flow.target.requests), count)
        self.assertEqual([d['outcome'] for k, d in flow.events if k == 'mailbox-request'], ['failed'])


class Clock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class DeadlineTests(unittest.TestCase):
    def items(self, *reads):
        return b''.join(hb.read(seq, address) + struct.pack('>II', 0, 0) for seq, address in reads)

    def test_native_phase_and_batch_deadlines_bound_waits_and_reject_late_replies(self):
        clock = Clock()
        class Silent:
            """No reply, or one exact reply whose driver read returns 10 ms after ``late``."""
            write_timeout = None
            def __init__(self, delay=0.0, late=None):
                self.delay, self.late, self.sent = delay, late, []
            def write(self, data):
                clock.now += self.delay; self.sent.append(bytes(data)); return len(data)
            def read(self, count):
                if self.late is not None and clock.now >= self.late:
                    head = bytes([hb.RESP_SOF, 1, 0, self.sent[-1][3]]) + self.sent[-1][4:8] + bytes(6)
                    self.late, clock.now = None, clock.now + 0.01
                    return head + hb.crc16(head).to_bytes(2, 'big')
                return b''
        for port, end, code, at in ((Silent(), 0.05, core.SEQUENCE_MISSING, 0.05),
                                    (Silent(), 9.0, core.SEQUENCE_MISSING, 1.0),
                                    (Silent(late=0.995), 9.0, core.SEQUENCE_MISSING, 1.0),
                                    (Silent(delay=2.0), 9.0, core.SEQUENCE_WRITE, 2.0)):
            with self.subTest(end=end, delay=port.delay, late=port.late):
                clock.now = 0.0
                code_space = native(port, clock)
                result = code_space['bridge_sequence'](
                    code_space['bridge_items'](self.items((1, transport.MAILBOX), (2, transport.MAILBOX+4))), end)
                self.assertEqual(result[:2], (code, 0))
                self.assertGreaterEqual(clock.now, at)
                self.assertLess(clock.now, at + 0.01)
                self.assertEqual(len(port.sent), 1, 'no packet after an unresolved phase')

    def test_host_wrapper_bounds_size_budget_reply_and_codes(self):
        adapter = object.__new__(core.WindowsSerial)
        adapter.wire_fault = False
        adapter._unknown = lambda reason: setattr(adapter, 'close_error', reason)
        calls = []
        adapter._exchange = lambda request, *, deadline: calls.append((request, deadline)) or b'\x00\x01\x00'
        with mock.patch.object(core.time, 'monotonic', return_value=100.0):
            self.assertEqual(adapter.bridge_sequence(b'x'*24, 1, deadline=110.0), (1, 0, b''))
            self.assertEqual(adapter.bridge_sequence(b'x'*24, 1, deadline=100.25), (1, 0, b''))
            with self.assertRaises(core.ConsoleError):
                adapter.bridge_sequence(b'x'*24, 1, deadline=100.0)
        self.assertEqual([r[:5] for r, _ in calls], [b'P\x00\x18\x05\xdc', b'P\x00\x18\x00\xfa'])
        for (_, deadline), expected in zip(calls, (101.6, 100.35)):
            self.assertAlmostEqual(deadline, expected)
        for data, count in ((b'x'*23, 1), (b'x'*4097, 1), (b'x'*24, 0), (b'x'*24, 65)):
            with self.assertRaises(ValueError):
                adapter.bridge_sequence(data, count, deadline=1e9)
        # Short, done>count, unknown code, OK without every item, and a stop claiming every item.
        for answer, count in ((b'\x00\x01', 1), (b'\x00\x03\x00', 1), (b'\x00\x01\x06', 1),
                              (b'\x00\x01\x00', 2), (b'\x00\x01\x01', 1)):
            with self.subTest(answer=answer), self.assertRaises(core.ConsoleError):
                adapter._sequence_reply(answer, count)
        self.assertEqual(adapter._sequence_reply(b'\x00\x00\x04', 1), (0, core.SEQUENCE_WRITE, b''))
        self.assertTrue(adapter.wire_fault)


class ScriptTests(unittest.TestCase):
    def test_embedded_script_frames_sequence_and_refuses_malformed_items(self):
        fake = '''
import sys, types
class Serial:
    def __init__(self, **kwargs):
        self.write_timeout = kwargs.get('write_timeout'); self.pending = bytearray()
    def open(self): pass
    _port_handle = 7
    def close(self): pass
    def write(self, data):
        head = bytes([0x5a, 1, 0, data[3]]) + data[4:8] + (7).to_bytes(4, 'little') + bytes(2)
        crc = 0xffff
        for byte in head:
            crc ^= byte << 8
            for _ in range(8): crc = ((crc << 1) ^ 0x1021) & 0xffff if crc & 0x8000 else (crc << 1) & 0xffff
        self.pending += b'\\xa5Z' + head + crc.to_bytes(2, 'big')
        return len(data)
    def read(self, count):
        part = bytes(self.pending[:count]); del self.pending[:count]; return part
sys.modules['serial'] = types.SimpleNamespace(Serial=Serial)
sys.argv = ['native', 'COM99', 'test', '2000000']
'''
        script = with_fake_comm(core._WINDOWS_SERIAL.replace('owner = identity()', "owner = b'fake-owner'"))
        fake += f'exec({script!r})\n'
        items = b''.join(hb.read(seq, transport.MAILBOX) + struct.pack('>II', 0xffffffff, 7) for seq in (1, 2))
        request = b'P' + len(items).to_bytes(2, 'big') + (500).to_bytes(2, 'big') + items
        run = subprocess.run([sys.executable, '-c', fake], input=request + b'C', capture_output=True, timeout=5)
        self.assertEqual(run.returncode, 0, run.stderr)
        replies, data = [], run.stdout
        while data:
            size = int.from_bytes(data[:2], 'big'); replies.append(data[2:2+size]); data = data[2+size:]
        self.assertEqual(replies[0], b'OPEN fake-owner')
        self.assertEqual(replies[1][:3], b'\x00\x02\x00')
        self.assertEqual(len(replies[1]), 3 + 2*18)  # escaped console text 'Z' is returned raw for the host
        self.assertEqual(replies[-1], b'CLOSED fake-owner')
        for bad in (request[:10] + bytes([request[10] ^ 1]) + request[11:],  # header address byte: CRC fails
                    b'P' + len(items).to_bytes(2, 'big') + (1501).to_bytes(2, 'big') + items):
            run = subprocess.run([sys.executable, '-c', fake], input=bad, capture_output=True, timeout=5)
            self.assertNotEqual(run.returncode, 0)
            self.assertRegex(run.stderr, rb'invalid bridge sequence (item|budget)')


if __name__ == '__main__':
    unittest.main()
