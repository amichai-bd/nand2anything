"""Shared-window probe against the fake packet bridge (wiki/src/nand2linux/hostbridge/DV.md).

The fake is the existing wire-level PacketBridge over a 64 KiB window and mailbox
registers; the pattern oracle below is written from the SPEC, not the module.
"""
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools import n2l_hostbridge_client as hb
from src.nand2linux.tools import n2l_mailbox_transport as transport
from src.nand2linux.tools import n2l_window_probe as probe
from src.nand2linux.tools.tests.test_n2l_mailbox_host import Memory
from src.nand2linux.tools.tests.test_n2l_mailbox_native import PacketBridge

OFFSET, LENGTH, SEED = 0xF000, 4096, 7
BACKGROUND = bytes((i * 37 + 11) & 0xff for i in range(65536))


def oracle(seed, original):
    words = []
    for i in range(0, len(original), 4):
        block = hashlib.sha256(b'n2l-window-probe' + seed.to_bytes(4, 'little') + (i // 32).to_bytes(4, 'little')).digest()
        word = block[i % 32:i % 32 + 4]
        words.append(bytes(255 - b for b in word) if word == original[i:i+4] else word)
    return b''.join(words)


class Rig:
    """Session over PacketBridge; hooks see every payload after the fake applied it."""

    def __init__(self, case, *, on_payload=None):
        root = Path('workdir/window-probe'); root.mkdir(parents=True, exist_ok=True)
        directory = tempfile.TemporaryDirectory(dir=root)
        case.addCleanup(directory.cleanup)
        self.memory = Memory()
        self.memory.window[:] = BACKGROUND
        self.target = PacketBridge(self.memory)
        self.payloads = []
        self.published = []
        original = self.target.write_bridge

        def write(packet, *, deadline):
            pending = self.target.bulk_pending
            count = original(packet, deadline=deadline)
            if pending is not None:
                self.payloads.append((pending[1], packet[:-2]))
                if on_payload is not None:
                    on_payload(self, len(self.payloads), pending[1])
            return count
        self.target.write_bridge = write
        clock = self.target.shell.clock
        self.session = core.Session(self.target, rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                                    clock=clock, sleep=clock.sleep, guest_directory=directory.name)
        self.session.status.mode = 'linux'

    def run(self, plan=probe.Plan(OFFSET, LENGTH, SEED)):
        return probe.run(self.session, plan, lambda kind, value: self.published.append((kind, value)))

    def opcodes(self):
        return [p[2] for p in self.target.requests if len(p) == 16]

    def window(self):
        return bytes(self.memory.window[OFFSET:OFFSET + LENGTH])

    def guard(self):
        return json.loads(self.session.guest_guard.path.read_text())

    def assert_quarantined(self, case, written):
        case.assertEqual((self.session.status.mode, self.session.status.health), ('unknown', 'faulted'))
        case.assertTrue(self.session.guest_guard.exists())
        case.assertIsNone(self.session._bridge_presence)
        case.assertIn('quarantine', [kind for kind, _ in self.published])
        case.assertNotIn(b'window-probe-verified', self.session.ev.getvalue())
        if written:
            record = self.guard()
            case.assertEqual(record['phase'], 'window-written-or-unknown')
            case.assertEqual(bytes.fromhex(record['original_hex']), BACKGROUND[OFFSET:OFFSET + LENGTH])


class PlanTests(unittest.TestCase):
    def test_range_and_seed_refusals(self):
        self.assertEqual(probe.read_plan(['0xF000', '4096', '7']), probe.Plan(0xF000, 4096, 7))
        self.assertEqual(probe.read_plan(['0', '4', '4294967295']).length, 4)
        for arguments in (['0xF000', '4096'], ['0xF000', '4096', '7', '8'], ['0xF002', '4096', '7'],
                          ['0xF000', '4094', '7'], ['0', '0', '7'], ['0', '4100', '7'], ['0xF004', '4096', '7'],
                          ['65536', '4', '7'], ['-4', '4', '7'], ['0o10', '4', '7'], ['0', '4', '4294967296'],
                          ['0', '4', 'seed'], ['0x', '4', '7']):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                probe.read_plan(arguments)

    def test_pattern_is_seeded_and_changes_every_word(self):
        original = BACKGROUND[:LENGTH]
        self.assertEqual(probe.pattern(SEED, original), oracle(SEED, original))
        self.assertNotEqual(probe.pattern(SEED, original), probe.pattern(SEED + 1, original))
        # Original equal to the raw stream: every word must still be inverted.
        raw = oracle(SEED, bytes(LENGTH))
        self.assertEqual(probe.pattern(SEED, raw), bytes(255 - b for b in raw))
        value = probe.pattern(SEED, original)
        self.assertTrue(all(value[i:i+4] != original[i:i+4] for i in range(0, LENGTH, 4)))


class ProbeTests(unittest.TestCase):
    def test_pattern_write_exact_readback_and_restore(self):
        rig = Rig(self)
        result = rig.run()
        expected = oracle(SEED, BACKGROUND[OFFSET:OFFSET + LENGTH])
        written = b''.join(data for _, data in rig.payloads)
        self.assertEqual(written, expected + BACKGROUND[OFFSET:OFFSET + LENGTH])
        self.assertEqual([address for address, _ in rig.payloads],
                         [transport.WINDOW + OFFSET + x for x in range(0, LENGTH, 256)] * 2)
        self.assertEqual(rig.window(), BACKGROUND[OFFSET:OFFSET + LENGTH])
        self.assertEqual(bytes(rig.memory.window), BACKGROUND)
        opcodes = rig.opcodes()
        self.assertEqual(opcodes.count(hb.CMD['WRITE_BURST']), 32)
        self.assertEqual(opcodes.count(hb.CMD['READ_BURST']), 48)
        self.assertEqual(opcodes.count(hb.CMD['READ']), 5)
        self.assertNotIn(hb.CMD['WRITE'], opcodes)
        self.assertEqual((opcodes[0], opcodes[-1]), (hb.CMD['PING'], hb.CMD['PING']))
        self.assertEqual(rig.target.token, 0)
        self.assertEqual((result['address'], result['bytes'], result['seed'], result['bursts']),
                         (f'0x{transport.WINDOW + OFFSET:08x}', LENGTH, SEED, 16))
        self.assertEqual(result['pattern_sha256'], hashlib.sha256(expected).hexdigest())
        self.assertEqual(result['original_sha256'], hashlib.sha256(BACKGROUND[OFFSET:OFFSET + LENGTH]).hexdigest())
        for key in ('save_seconds', 'write_seconds', 'read_seconds', 'restore_seconds', 'elapsed_seconds'):
            self.assertGreaterEqual(result[key], 0)
        self.assertTrue(result['released'])
        self.assertEqual(result['request_packets'], len(opcodes))
        self.assertEqual(len(rig.target.requests) - len(opcodes), len(rig.payloads))
        self.assertFalse(rig.session.guest_guard.exists())
        self.assertEqual((rig.session.status.mode, rig.session.status.health), ('linux', 'ok'))
        self.assertEqual(rig.session._bridge_presence, rig.session._bridge_provenance())
        self.assertIn(b'window-probe-verified', rig.session.ev.getvalue())

    def test_pattern_mismatch_faults_without_restore(self):
        def corrupt(rig, index, address):
            if index == 3:
                rig.memory.window[address - transport.WINDOW + 5] ^= 0x10
        rig = Rig(self, on_payload=corrupt)
        with self.assertRaisesRegex(core.ConsoleError, 'pattern readback mismatch at byte 517'):
            rig.run()
        self.assertEqual(len(rig.payloads), 16)
        rig.assert_quarantined(self, written=True)
        self.assertNotEqual(rig.target.token, 0)

    def test_failed_restore_is_a_fault(self):
        def corrupt(rig, index, address):
            if index == 17:
                rig.memory.window[address - transport.WINDOW] ^= 1
        rig = Rig(self, on_payload=corrupt)
        with self.assertRaisesRegex(core.ConsoleError, 'restore readback mismatch at byte 0'):
            rig.run()
        self.assertEqual(len(rig.payloads), 32)
        rig.assert_quarantined(self, written=True)

    def test_uncertain_write_completion_is_never_replayed(self):
        def lose(rig, index, address):
            if index == 1:
                del rig.target.rx[:]
        rig = Rig(self, on_payload=lose)
        with patch('src.nand2linux.tools.n2l_bridge_session.RESPONSE_DEADLINE_S', .01), \
                self.assertRaisesRegex(core.ConsoleError, 'bulk completion unproven'):
            rig.run()
        self.assertEqual(len(rig.payloads), 1)
        self.assertEqual(rig.opcodes().count(hb.CMD['WRITE_BURST']), 1)
        rig.assert_quarantined(self, written=True)

    def test_mailbox_commit_during_probe_faults(self):
        def commit(rig, index, address):
            if index == 20:
                rig.memory.registers[8] = 9
        rig = Rig(self, on_payload=commit)
        with self.assertRaisesRegex(core.ConsoleError, 'mailbox SEQ/STATUS changed'):
            rig.run()
        rig.assert_quarantined(self, written=True)

    def test_deadline_after_write_faults(self):
        def stall(rig, index, address):
            if index == 2:
                rig.target.shell.clock.now += probe.DEADLINE_SECONDS
        rig = Rig(self, on_payload=stall)
        with self.assertRaisesRegex(core.ConsoleError, 'deadline passed; window state unresolved'):
            rig.run()
        self.assertEqual(len(rig.payloads), 2)
        rig.assert_quarantined(self, written=True)

    def test_unproven_release_after_write_quarantines(self):
        rig = Rig(self)
        original = rig.target.write_bridge
        releases = []

        def write(packet, *, deadline):
            releasing = (len(packet) == 16 and packet[2] == hb.CMD['PING'] and
                         int.from_bytes(packet[8:12], 'little') == 0)
            count = original(packet, deadline=deadline)
            if releasing:
                # A release answer that still reports ownership is not proof.
                releases.append(packet)
                rig.target.rx[10] |= 1
                rig.target.rx[14:16] = hb.crc16(rig.target.rx[:14]).to_bytes(2, 'big')
            return count
        rig.target.write_bridge = write
        with self.assertRaisesRegex(core.ConsoleError, 'release unproven'):
            rig.run()
        self.assertEqual(len(releases), 1)
        self.assertEqual(len(rig.payloads), 32)
        self.assertEqual(rig.opcodes().count(hb.CMD['WRITE_BURST']), 32)
        rig.assert_quarantined(self, written=True)

    def test_baud_mismatch_refuses_before_any_packet(self):
        for status_baud, wire_baud in ((2000000, 115200), (9600, 9600)):
            with self.subTest(status=status_baud, wire=wire_baud):
                rig = Rig(self)
                rig.target.baudrate = wire_baud
                rig.session.status.baud = status_baud
                with self.assertRaisesRegex(core.WrongMode, 'owner baud'):
                    rig.run()
                self.assertEqual(rig.target.requests, [])
                self.assertFalse(rig.session.guest_guard.exists())
                self.assertEqual(rig.session.status.health, 'ok')

    def test_idle_refusals_release_without_window_traffic(self):
        for register, value, reason in ((4, 1, 'pending'), (0, 0, 'capability')):
            with self.subTest(reason=reason):
                rig = Rig(self)
                rig.memory.registers[register] = value
                with self.assertRaisesRegex(probe.Refused, reason):
                    rig.run()
                opcodes = rig.opcodes()
                self.assertEqual(opcodes, [hb.CMD['PING']] + [hb.CMD['READ']] * 3 + [hb.CMD['PING']])
                self.assertEqual((rig.payloads, rig.target.token), ([], 0))
                self.assertEqual(bytes(rig.memory.window), BACKGROUND)
                self.assertFalse(rig.session.guest_guard.exists())
                self.assertEqual((rig.session.status.mode, rig.session.status.health), ('linux', 'ok'))

    def test_not_idle_linux_refuses_before_any_packet(self):
        for mode in ('files', 'bridge', 'unknown'):
            with self.subTest(mode=mode):
                rig = Rig(self)
                rig.session.status.mode = mode
                with self.assertRaises(core.WrongMode):
                    rig.run()
                self.assertEqual(rig.target.requests, [])
                self.assertFalse(rig.session.guest_guard.exists())


class ControllerTests(unittest.TestCase):
    def controller(self, rig):
        from src.nand2linux.tools.n2l_console_tui import Controller
        controller = Controller(port=rig.target.port)
        controller.session = rig.session
        return controller

    def finish(self, controller):
        controller.thread.join(5)
        self.assertFalse(controller.thread.is_alive())
        controller.poll()
        return controller.results['window-probe']

    def test_command_runs_probe_and_records_bridge(self):
        rig = Rig(self)
        controller = self.controller(rig)
        controller.command('/window-probe 0xF000 4096 7')
        outcome = self.finish(controller)
        self.assertIsNone(outcome['error'])
        self.assertEqual(outcome['result']['pattern_sha256'],
                         hashlib.sha256(oracle(SEED, BACKGROUND[OFFSET:OFFSET + LENGTH])).hexdigest())
        self.assertTrue(controller.bridge_present)
        self.assertFalse(controller.live_blocked)

    def test_refusal_keeps_controller_usable_and_bad_range_queues_nothing(self):
        rig = Rig(self)
        rig.memory.registers[4] = 1
        controller = self.controller(rig)
        controller.command('/window-probe 0xF000 4096 7')
        outcome = self.finish(controller)
        self.assertIn('refused', outcome['error'])
        self.assertFalse(controller.live_blocked)
        for line in ('/window-probe', '/window-probe 0xFFFC 8 1', '/window-probe 0 4097 1'):
            with self.subTest(line=line), self.assertRaises(ValueError):
                controller.command(line)
            self.assertFalse(controller.busy)

    def test_fault_blocks_controller(self):
        def corrupt(rig, index, address):
            if index == 1:
                rig.memory.window[address - transport.WINDOW] ^= 1
        rig = Rig(self, on_payload=corrupt)
        controller = self.controller(rig)
        controller.command('/window-probe 0xF000 4096 7')
        outcome = self.finish(controller)
        self.assertIn('mismatch', outcome['error'])
        self.assertTrue(controller.live_blocked)
        self.assertIsNone(controller.bridge_present)


if __name__ == '__main__':
    unittest.main()
