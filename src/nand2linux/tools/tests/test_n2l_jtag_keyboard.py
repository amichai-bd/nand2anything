"""Console-side JTAG keyboard: settings round trip, the bridge keyboard worker and UART independence.
The wire protocol, persistent Tcl process and translation are covered by tools/jtag/tests."""
from pathlib import Path
import subprocess
import threading
import unittest
from unittest.mock import patch

from tools.jtag import n2a_jtag_keyboard as jtag
from tools.jtag.tests.test_n2a_jtag_keyboard import Device, temporary_directory, wait_for
from src.nand2linux.tools import n2l_jtag_session as worker
from src.nand2linux.tools import n2l_live_session as live
from src.nand2linux.tools import n2l_bridge_session as bridge
from .test_n2l_bridge_session import FakeBridgeTransport, FakeSession, image_text


def configure(controls):
    controls.jtag_settings = dict(jtag_cable='exact cable', jtag_device='exact device')


class ConsoleSettingsTests(unittest.TestCase):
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

    def test_settings_have_no_process_or_device_side_effect(self):
        from src.nand2linux.tools import n2l_console_setup as setup
        with patch.object(subprocess, 'Popen', side_effect=AssertionError('hardware access')):
            self.assertEqual(jtag.settings(setup.DEFAULTS)['jtag_instance'], '0')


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


if __name__ == '__main__':
    unittest.main()
