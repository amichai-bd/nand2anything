"""Hardware-free public protocol, persistent Tcl, lifecycle and UART independence."""
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_jtag_keyboard as jtag
from src.nand2linux.tools import n2l_jtag_session as worker
from src.nand2linux.tools import n2l_live_session as live
from src.nand2linux.tools import n2l_bridge_session as bridge
from .test_n2l_bridge_session import FakeBridgeTransport, FakeSession, image_text


def temporary_directory():
    output = Path(__file__).resolve().parents[4] / 'workdir'
    output.mkdir(exist_ok=True)
    return tempfile.TemporaryDirectory(dir=output, prefix='jtag-test-')


def wire(code=0, accepted=0, seq=0, total=0, busy=False):
    return (0x5a << 56) | (int(busy) << 55) | (code << 51) | (accepted << 48) | (seq << 32) | total


class Device:
    """Independent minimal wire peer: records the actual submitted byte prefix."""
    def __init__(self, *, initial=0x5a00000000000000, limit=4, defect=None):
        self.value, self.limit, self.defect = initial, limit, defect
        self.injected, self.commands = bytearray(), []
        self.closed = False
        self.entered, self.resume = threading.Event(), threading.Event()

    def scan(self, ir, value=0, *, deadline=None):
        if ir == 2:
            return self.value
        self.commands.append(value)
        self.entered.set()
        if self.defect == 'stall':
            if not self.resume.wait(max(0, deadline-time.monotonic())):
                raise jtag.TransferError('bounded stalled scan')
        count, seq = (value >> 48) & 255, (value >> 40) & 255
        assert value >> 56 == 0xa3 and not (value >> 32) & 255 and 1 <= count <= 4
        accepted = min(count, self.limit)
        self.injected += (value & 0xffffffff).to_bytes(4, 'little')[:accepted]
        total = ((self.value & 0xffffffff) + accepted) & 0xffffffff
        self.value = wire(1 if accepted == count else 2, accepted, seq, total)
        if self.defect == 'lost':
            raise jtag.TransferError('lost reply after submit')
        if self.defect == 'reset': self.value = wire()
        if self.defect == 'sequence': self.value ^= 1 << 32
        if self.defect == 'total': self.value ^= 1
        if self.defect == 'error': self.value |= 1 << 54
        if self.defect == 'prefix': self.value = wire(1, 0, seq, total)
        return wire()

    def close(self):
        self.closed = True
        return 'unconfirmed' if self.defect == 'close' else 'closed'


def configure(controls):
    controls.jtag_settings = dict(jtag_cable='exact cable', jtag_device='exact device')


def wait_for(predicate, seconds=2):
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() >= deadline:
            raise AssertionError('bounded predicate timeout')
        time.sleep(0.002)


class ProtocolTests(unittest.TestCase):
    def test_attach_and_wrap_exact_prefix(self):
        d = Device(initial=wire(1, 3, 255, 0xfffffffe), limit=2)
        s = jtag.Session(d)
        self.assertEqual(s.send(b'\x11\x22\x33\x44'), 2)
        self.assertEqual((s.seq, s.total), (1, 0))
        self.assertEqual(s.send(b'\x33\x44'), 2)
        self.assertEqual(d.injected, b'\x11\x22\x33\x44')
        self.assertEqual(d.commands, [0xa304000044332211, 0xa302010000004433])

    def test_unknown_results_poison_without_replay(self):
        for defect in ('lost', 'reset', 'sequence', 'total', 'error', 'prefix'):
            with self.subTest(defect=defect):
                d = Device(defect=defect)
                s = jtag.Session(d)
                with self.assertRaises(jtag.TransferError): s.send(b'\x1c\xf0\x1c')
                with self.assertRaises(jtag.TransferError): s.send(b'\x1c\xf0\x1c')
                self.assertEqual(len(d.commands), 1)
                self.assertEqual(d.injected, b'\x1c\xf0\x1c')

    def test_discontinuity_before_send_never_submits(self):
        d = Device(initial=wire(1, 1, 9, 20))
        s = jtag.Session(d)
        d.value = wire()
        with self.assertRaises(jtag.TransferError): s.send(b'a')
        self.assertFalse(d.commands)

    def test_bad_attach_and_busy_bound(self):
        for value in (0, wire(3), wire() | 1 << 54, wire() | 1 << 40, wire(1), wire(0, total=1), wire(busy=True)):
            with self.subTest(value=value):
                with self.assertRaises(jtag.TransferError): jtag.Session(Device(initial=value), timeout=0.01)

    def test_settings_roundtrip_and_cli_make_are_hardware_free(self):
        from argparse import Namespace
        from src.nand2linux.tools import n2l_console_setup as setup
        from src.nand2linux.tools import n2l_console_app as app
        with temporary_directory() as directory:
            root = Path(directory)
            data = dict(setup.DEFAULTS, transport='Start disconnected', quartus_bin='',
                        jtag_cable='USB-Blaster [USB-0]', jtag_device='exact device')
            with patch.object(subprocess, 'Popen', side_effect=AssertionError('device/process open')):
                checked = setup.validate(data, root)
                setup.save(checked, root)
                self.assertEqual(setup.load(root)['jtag_cable'], data['jtag_cable'])
                args = Namespace(interactive=False, port='FAKE', windows_python=None, output=None,
                                 prompt='# ', nonce='a5c0de00', helper=None, text_output='stdout',
                                 host_directory=directory, sdk_manifest=None, **{k:data[k] for k in jtag.JTAG_KEYS})
                controller, _ = app.make(args)
                self.assertEqual(controller.jtag_settings['jtag_cable'], data['jtag_cable'])
                self.assertIsNone(controller.session)

    def test_windows_quartus_uses_only_native_worker_from_wsl(self):
        with temporary_directory() as directory:
            binary = Path(directory)
            (binary/'quartus_stp.exe').touch()
            python = binary/'python.exe'
            python.touch()
            data = dict(jtag_cable='USB-Blaster [USB-0]', jtag_device='exact device',
                        quartus_bin=str(binary), windows_python=str(python))
            with patch.object(jtag, 'ProcessTransport') as process:
                jtag.open_transport(data)
            argv = process.call_args.args[0]
            self.assertEqual(argv[0], str(python))
            self.assertEqual(argv[1:3], ['-I', '-u'])
            self.assertEqual(argv[4], '--native-worker')
            self.assertTrue(process.call_args.kwargs['native_proxy'])
            self.assertEqual(process.call_args.kwargs['startup_timeout'], 12)

    def test_settings_have_no_process_or_device_side_effect(self):
        from src.nand2linux.tools import n2l_console_setup as setup
        with patch.object(subprocess, 'Popen', side_effect=AssertionError('hardware access')):
            self.assertEqual(jtag.settings({})['jtag_cable'], '')
            for data in ({'jtag_cable': 'only'}, {'jtag_tck_hz': '10000001'}, {'jtag_instance': '1'}):
                with self.assertRaises(ValueError): jtag.settings(data)
            self.assertEqual(jtag.settings(setup.DEFAULTS)['jtag_instance'], '0')
            with self.assertRaisesRegex(jtag.TransferError, 'unavailable'): jtag.open_transport({})


class WorkerTests(unittest.TestCase):
    def start(self, device):
        session = FakeSession(FakeBridgeTransport(image_text('frame')))
        controls, published = live.Controls(), []
        configure(controls)
        keyboard = worker.Keyboard(session, controls, lambda k, v: published.append((k, v)), factory=lambda _: device)
        keyboard.start()
        self.addCleanup(keyboard.close)
        wait_for(lambda: controls.active)
        return keyboard, session, controls, published

    def test_known_refused_suffix_and_unsupported_byte(self):
        d = Device(limit=1)
        k, s, c, published = self.start(d)
        c.put(b'A\xff')
        wait_for(lambda: len(d.injected) == 6)
        k.close()
        self.assertEqual(d.injected.hex(), '121cf01cf012')
        self.assertEqual(len(d.commands), 6)
        self.assertEqual(k.keys_sent, 6)
        self.assertTrue(d.closed)
        self.assertTrue(any('unsupported' in str(v) for _, v in published))
        receipts = [v for kind, v in s.events if kind == 'bridge-input-ack']
        self.assertEqual([v['batch_complete'] for v in receipts], [False]*5 + [True])
        self.assertEqual(receipts[-1]['queue_end'], 2)

    def test_backpressure_deadline_is_bounded(self):
        d = Device(limit=0)
        k, s, c, published = self.start(d)
        with patch.object(jtag, 'BATCH_SECONDS', 0.03):
            c.put(b'a')
            wait_for(lambda: s.jtag_input_blocked if hasattr(s, 'jtag_input_blocked') else False)
        k.close()
        self.assertEqual(d.injected, b'')
        self.assertFalse(c.active)
        self.assertLess(len(d.commands), 20)
        self.assertIn('deadline', c.input_reason)

    def test_unknown_and_cleanup_failure_disable_input(self):
        for defect in ('lost', 'close'):
            d = Device(defect=defect)
            k, s, c, _ = self.start(d)
            c.put(b'a')
            wait_for(lambda: bool(d.commands))
            if defect == 'lost': wait_for(lambda: not c.active)
            k.close()
            self.assertTrue(s.jtag_input_blocked)
            with self.assertRaises(ValueError): c.put(b'b')
            self.assertEqual(len(d.commands), 1)

    def test_owner_cancel_during_partial_scan_reports_no_release_or_replay(self):
        d = Device(defect='stall')
        k, s, c, _ = self.start(d)
        c.put(b'A')
        self.assertTrue(d.entered.wait(1))
        c.put(b'b')
        self.assertEqual(c.cancel_input(), 1)
        d.resume.set()
        wait_for(lambda: not c.active)
        k.close()
        self.assertEqual(d.injected.hex(), '121cf01c')
        self.assertEqual(len(d.commands), 1)
        self.assertIn('partial Set-2', c.input_reason)
        self.assertTrue(s.jtag_input_blocked)
        self.assertTrue(any(kind == 'bridge-input-cancelled' for kind, _ in s.events))

    def test_owner_change_discards_held_escape_and_preserves_source_offsets(self):
        d = Device()
        k, session, c, _ = self.start(d)
        held = threading.Event()
        proceed = threading.Event()
        original = worker.hb.split_trailing_escape
        def split(data):
            result = original(data)
            if data == b'\x1b':
                held.set()
                self.assertTrue(proceed.wait(1))
            return result
        with patch.object(worker.hb, 'split_trailing_escape', side_effect=split):
            c.put(b'\x1b')
            self.assertTrue(held.wait(1))
            c.put(b'old')
            self.assertEqual(c.cancel_input(), 3)
            c.put(b'a')
            proceed.set()
            wait_for(lambda: len(d.injected) == 3)
        k.close()
        self.assertEqual(d.injected.hex(), '1cf01c')
        receipt = next(v for kind, v in session.events if kind == 'bridge-input-ack')
        self.assertEqual((receipt['queue_offset'], receipt['queue_end']), (4, 5))
        self.assertTrue(any(kind == 'bridge-input-held-cancelled' for kind, _ in session.events))

    def test_queue_bound_and_lone_escape_split_arrow(self):
        d = Device()
        k, s, c, _ = self.start(d)
        with c.lock:
            c.data.extend(b'x' * 4096)
        with self.assertRaises(ValueError): c.put(b'y' * 4097)
        c.cancel_input()
        c.put(b'\x1b')
        wait_for(lambda: d.injected.endswith(b'\x76\xf0\x76'))
        c.put(b'a'*255 + b'\x1b[A')
        wait_for(lambda: d.injected.endswith(b'\xe0\x75\xe0\xf0\x75'))
        k.close()
        self.assertEqual(d.injected.hex(), '76f076' + '1cf01c'*255 + 'e075e0f075')

    def test_unconfigured_and_open_failure_preserve_uart_frames(self):
        for configured in (False, True):
            t = FakeBridgeTransport(image_text('read only'))
            s, c, frames = FakeSession(t), live.Controls(), []
            if configured: configure(c)
            def publish(kind, value):
                if kind == 'grid':
                    frames.append(value)
                    c.exit.set()
            with patch.object(jtag, 'open_transport', side_effect=jtag.TransferError('lock failed')) as opener:
                result = bridge.run(s, c, publish)
            self.assertEqual(opener.call_count, int(configured))
            self.assertEqual(frames, [t.image])
            self.assertTrue(result['released'])
            self.assertFalse(c.active)
            self.assertNotIn(0x20, [p[2] for p in t.requests])

    def test_slow_jtag_does_not_block_frame_acquisition(self):
        from .test_n2l_bridge_stream import FrameTransport
        d = Device(defect='stall')
        t = FrameTransport(image_text('independent'))
        s, c, frames = FakeSession(t), live.Controls(), []
        configure(c)
        def publish(kind, value):
            if kind == 'keyboard' and c.active:
                c.put(b'a')
            if kind == 'grid':
                frames.append(value)
                if d.entered.is_set():
                    self.assertFalse(d.resume.is_set())
                    d.resume.set()
                    c.exit.set()
                elif len(frames) > 100:
                    self.fail('JTAG worker never started')
        with patch.object(jtag, 'open_transport', return_value=d):
            result = bridge.run(s, c, publish)
        self.assertGreater(len(frames), 0)
        self.assertTrue(result['released'])
        self.assertNotIn(0x20, [p[2] for p in t.requests])
        self.assertEqual(len(d.commands), 1)


@unittest.skipUnless(shutil.which('tclsh'), 'Linux tclsh required')
class TclProtocolTests(unittest.TestCase):
    def script(self, fault=''):
        temporary = temporary_directory()
        self.addCleanup(temporary.cleanup)
        script = Path(temporary.name) / 'peer.tcl'
        script.write_text('''package provide ::quartus::jtag 1.0
set quartus(args) [list {USB-Blaster [USB-0]} {exact device} 6000000 0 fixed-original-6mhz {}]
proc open_device {args} {}
proc device_lock {args} {}
proc device_unlock {} {}
proc close_device {} {}
rename exec real_exec
proc exec {args} {return 10M}
proc device_virtual_ir_shift {args} {global ir; set ir [lindex $args 3]}
set status 5a00000000000000
proc device_virtual_dr_shift {args} {
    global ir status
    if {$ir == 1} {set status 5a0b000000000003}
    return $status
}
''' + fault + '\nsource {' + str(jtag.Path(jtag.__file__).with_suffix('.tcl')) + '}\n')
        return script

    def test_real_tcl_stderr_protocol_persistent_process_and_close(self):
        t = jtag.ProcessTransport(['tclsh', str(self.script())])
        self.addCleanup(t.close)
        s = jtag.Session(t)
        pid = t.process.pid
        self.assertEqual(s.send(b'\x1c\xf0\x1c'), 3)
        self.assertEqual(t.process.pid, pid)
        self.assertEqual(t.close(), 'closed')
        self.assertFalse(t.reader.is_alive())

    def test_fixed_clock_never_queries_and_adjustable_verifies_exact_identity(self):
        t = jtag.ProcessTransport(['tclsh', str(self.script('proc exec {args} {error {fixed cable must not query}}'))])
        self.assertEqual(t.close(), 'closed')
        for defect in ('', 'index', 'clock', 'unsupported'):
            fault = """set quartus(args) [list {USB-BlasterII [USB-0]} {exact device} 6000000 0 adjustable 2]
proc exec {args} {
    if {[llength $args] == 1} {return {2) USB-BlasterII [USB-0]}}
    if {[lindex $args 1] eq "--getparam"} {return 6M}
    if {[lindex $args 2] ne "2" || [lindex $args 4] ne "6.0M"} {error {wrong setparam arguments}}
    return {}
}
"""
            if defect == 'index': fault = fault.replace('2) USB-', '1) USB-')
            if defect == 'clock': fault = fault.replace('return 6M', 'return 24M')
            if defect == 'unsupported': fault = fault.replace('return 6M', 'error {No parameter named JtagClock}')
            with self.subTest(defect=defect):
                if defect:
                    with self.assertRaises(jtag.TransferError):
                        jtag.ProcessTransport(['tclsh', str(self.script(fault))])
                else:
                    t = jtag.ProcessTransport(['tclsh', str(self.script(fault))])
                    self.assertEqual(t.close(), 'closed')

    def test_open_and_close_errors_and_eof_are_fail_closed(self):
        for fault in ('proc device_lock {args} {error refused}', 'proc open_device {args} {error unplugged}'):
            with self.subTest(fault=fault), self.assertRaises(jtag.TransferError):
                jtag.ProcessTransport(['tclsh', str(self.script(fault))], timeout=0.1)
        t = jtag.ProcessTransport(['tclsh', str(self.script('proc device_unlock {} {error failed}'))])
        self.assertNotEqual(t.close(), 'closed')
        t = jtag.ProcessTransport(['tclsh', str(self.script('proc device_virtual_dr_shift {args} {exit 1}'))])
        with self.assertRaises(jtag.TransferError): t.scan(2)
        self.assertNotEqual(t.close(), 'closed')

    def test_separate_cold_start_deadline_and_operation_timeout(self):
        t = jtag.ProcessTransport(['tclsh', str(self.script('after 120'))], timeout=0.02, startup_timeout=1)
        self.assertEqual(t.scan(2), wire())
        self.assertEqual(t.close(), 'closed')
        t = jtag.ProcessTransport(['tclsh', str(self.script('proc device_virtual_dr_shift {args} {after 1000; return 0}'))], timeout=0.02)
        started = time.monotonic()
        with self.assertRaises(jtag.TransferError): t.scan(1, jtag.packet(0, b'a'))
        self.assertLess(time.monotonic()-started, 1)
        self.assertNotEqual(t.close(), 'closed')


if __name__ == '__main__':
    unittest.main()
