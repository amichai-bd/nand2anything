"""One-owner direct UART job with independent expected bytes and fault checks."""
from __future__ import annotations

import io
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_console as core
from src.nand2linux.tools.tests.native_fakes import with_fake_comm
from src.nand2linux.tools import n2l_uart_qual as qual
from src.nand2linux.tools.n2l_console_tui import Controller

HELPER_SHA = 'a' * 64


class GuestTransport:
    port = 'COM99'
    baudrate = 2000000

    def __init__(self, mode, count, seed, *, bad_ack=False, bad_tx=False,
                 short_write=False, trailing=b'', late_trailing=b'', bad_done_extra=False,
                 done_internal_cr=False, fault_receipt=False,
                 hash_suffix=b''):
        self.mode, self.count, self.seed = mode, count, seed
        self.bad_ack = bad_ack
        self.hash_suffix = hash_suffix
        self.short_write = short_write
        self.trailing = trailing
        self.late_trailing = late_trailing
        self.late_trailing_active = False
        self.wire = bytearray()
        self.command = bytearray()
        self.bulk = bytearray()
        self.burst_lengths = []
        self.duplex_calls = 0
        self.overlap = 0
        self.bad_done_extra = bad_done_extra
        self.done_internal_cr = done_internal_cr
        self.fault_receipt = fault_receipt
        self.seeded_tx = (qual.terminal_safe_pattern(seed ^ 0xa5c39e71, count)
                          if mode == 'duplex' else qual.pattern(seed ^ 0xa5c39e71, count))
        if bad_tx:
            self.seeded_tx = bytes([self.seeded_tx[0] ^ 1]) + self.seeded_tx[1:]
        self.seeded_rx = qual.pattern(seed, count)

    def read(self, size):
        if not self.wire and self.late_trailing_active and self.late_trailing:
            self.wire += self.late_trailing
            self.late_trailing = b''
        part = bytes(self.wire[:size])
        del self.wire[:size]
        return part

    def write(self, data):
        # BusyBox echoes each typed byte (and its 80-column wrap) as it arrives.
        for byte in data:
            if byte != 0x0a:
                self.command.append(byte)
                self.wire.append(byte)
                self.column = getattr(self, 'column', 2) + 1
                if self.column == core.TERM_COLUMNS:
                    self.wire += b'\r\r\n'
                    self.column = 0
                continue
            line = self.command.decode('ascii')
            self.command.clear()
            if not line or self.column != 0:
                self.wire += b'\r\n'
            self.column = 2
            self.enter(line)
        return len(data)

    def enter(self, line):
        if line.startswith('sha256sum '):
            helper = line.split(';', 1)[0].split(' ', 1)[1]
            # Real _command: sha256sum's CRLF plus marker's leading CRLF.
            self.wire += (f'{HELPER_SHA}  {helper}'.encode() + self.hash_suffix +
                          b'\r\n\r\nRa5c0de00_uart-hash:0\r\n# ')
        else:
            self.wire += f'N2Q_READY {self.mode} {self.count} {self.seed}\n'.encode()
            if self.mode == 'tx':
                self.wire += self.seeded_tx
                self.finish()

    def write_dma(self, data, *, deadline):
        offset = len(self.bulk)
        assert data == self.seeded_rx[offset:offset + len(data)]
        self.burst_lengths.append(len(data))
        if self.short_write:
            self.bulk += data[:-1]
            return len(data) - 1
        self.bulk += data
        if self.mode == 'duplex':
            self.wire += self.seeded_tx[offset:offset + len(data)]
        self.wire += b'!' if self.bad_ack else qual.ACK
        if len(self.bulk) == self.count and not self.bad_ack:
            self.finish()
        return len(data)

    def duplex_uart(self, data, *, deadline):
        offset = len(self.bulk)
        assert self.mode == 'duplex'
        assert data == self.seeded_rx[offset:offset + len(data)]
        self.duplex_calls += 1
        if self.fault_receipt:
            observed = self.seeded_tx[offset:offset + len(data)-1] + b'N'
            self.last_duplex_receipt = dict(sent=len(data), native_fault=2,
                                            received=observed, overlap=24)
            raise core.ConsoleError('UART duplex short or late; native_fault=2 last_byte=0x4e')
        if self.short_write:
            self.bulk += data[:8]
            raise core.ConsoleError('UART duplex short or late; close only, state uncertain')
        # Model the guest only starting its TX after the first host bytes.
        incoming = self.seeded_tx[offset:offset + len(data)]
        self.bulk += data
        witness = max(0, len(data) - min(8, len(data)))
        self.overlap += witness
        self.wire += b'!' if self.bad_ack else qual.ACK
        if len(self.bulk) == self.count and not self.bad_ack:
            self.finish()
        return incoming, witness

    def finish(self):
        rx = self.count if self.mode != 'tx' else 0
        tx = self.count if self.mode != 'rx' else 0
        extra = ' 1' if self.bad_done_extra else ''
        internal_cr = '\r' if self.done_internal_cr else ''
        self.wire += f'N2Q_DONE {rx}{internal_cr} {tx}{extra} 0\r\n\nRa5c0de00_uart-qual:0\n# '.encode() + self.trailing
        self.late_trailing_active = True


class UartQualificationTest(unittest.TestCase):
    def test_long_job_budget_covers_measured_board_rate(self):
        self.assertGreater(qual.command_budget_seconds(8192), 240)
        self.assertLess(qual.command_budget_seconds(8192), 600)
        self.assertLess(qual.command_budget_seconds(65536), 3600)

    def test_q_budget_is_bounded_and_other_native_ops_keep_500_ms(self):
        adapter = object.__new__(core.WindowsSerial)
        calls = []
        adapter._exchange = lambda request, *, deadline: calls.append((request, deadline)) or b''
        with patch.object(core.time, 'monotonic', return_value=100.0):
            adapter._loader_exchange(b'Q', b'Z'*32, 102.0)
            adapter._loader_exchange(b'L', b'Z'*32, 102.0)
        self.assertEqual(int.from_bytes(calls[0][0][3:5], 'big'), 1500)
        self.assertEqual(calls[0][1], 101.6)
        self.assertEqual(int.from_bytes(calls[1][0][3:5], 'big'), 500)
        self.assertEqual(calls[1][1], 100.5)

    def test_q_only_uses_longer_host_deadline(self):
        transport, session = self.session('duplex', 32)
        session.clock = lambda: 100.0
        with patch.object(transport, 'duplex_uart', wraps=transport.duplex_uart) as burst:
            self.assertEqual(qual._duplex_burst(session, transport.seeded_rx,
                                                 transport.seeded_tx, 200.0), 24)
        self.assertEqual(burst.call_args.kwargs['deadline'], 101.6)
        transport, session = self.session('rx', 8)
        session.clock = lambda: 100.0
        with patch.object(transport, 'write_dma', wraps=transport.write_dma) as burst:
            qual._send_burst(session, transport.seeded_rx, 200.0)
        self.assertEqual(burst.call_args.kwargs['deadline'], 100.5)

    def test_native_duplex_interleaves_and_fails_closed(self):
        outbound = qual.pattern(12345, 32)
        incoming = qual.pattern(12345 ^ 0xa5c39e71, 32)
        for failure in ('none', 'ack', 'short', 'late', 'malformed'):
            with self.subTest(failure=failure):
                fake = f'''
import sys, types
class Serial:
    def __init__(self, **kwargs):
        self.write_timeout = kwargs.get('write_timeout')
        self.pending = bytearray()
        self.sent = bytearray()
    def open(self): pass
    _port_handle = 7
    def close(self): pass
    def write(self, data):
        if {failure!r} == 'short':
            self.sent += data[:-1]
            return len(data)-1
        self.sent += data
        if len(self.sent) == 4 and {failure!r} != 'late':
            self.pending += {incoming!r}
        if len(self.sent) == 32:
            self.pending += b'!' if {failure!r} == 'ack' else b'\\x06'
        return len(data)
    def read(self, count):
        if {failure!r} == 'malformed': return b'X' * (count+1)
        part = bytes(self.pending[:count]); del self.pending[:count]
        return part
sys.modules['serial'] = types.SimpleNamespace(Serial=Serial)
sys.argv = ['native', 'COM99', 'test', '2000000']
exec({with_fake_comm(core._WINDOWS_SERIAL.replace('owner = identity()', "owner = b'fake-owner'"))!r})
'''
                request = b'Q' + len(outbound).to_bytes(2, 'big') + (20 if failure == 'late' else 1500).to_bytes(2, 'big') + outbound + b'C'
                run = subprocess.run([sys.executable, '-c', fake], input=request,
                                     capture_output=True, timeout=3)
                if failure == 'none':
                    for opcode, budget in ((b'Q', 1501), (b'L', 501)):
                        over = opcode + len(outbound).to_bytes(2, 'big') + budget.to_bytes(2, 'big') + outbound
                        rejected = subprocess.run([sys.executable, '-c', fake], input=over,
                                                  capture_output=True, timeout=3)
                        self.assertNotEqual(rejected.returncode, 0)
                        self.assertIn(b'invalid loader completion budget', rejected.stderr)
                if failure == 'malformed':
                    self.assertNotEqual(run.returncode, 0)
                    self.assertIn(b'invalid duplex read', run.stderr)
                    self.assertEqual(run.stdout, b'\x00\x0fOPEN fake-owner')
                    continue
                self.assertEqual(run.returncode, 0, run.stderr)
                data = run.stdout
                packets = []
                while data:
                    self.assertGreaterEqual(len(data), 2)
                    size = int.from_bytes(data[:2], 'big')
                    self.assertGreaterEqual(len(data), size+2)
                    packets.append(data[2:2+size]); data = data[2+size:]
                self.assertEqual(packets[0], b'OPEN fake-owner')
                self.assertEqual(packets[-1], b'CLOSED fake-owner')
                response = packets[1]
                if failure in ('none', 'ack'): self.assertEqual(response[2], 0)
                elif failure == 'short': self.assertEqual(response[2] & 3, 3)
                else: self.assertEqual(response[2] & 11, 11)
                self.assertEqual(int.from_bytes(response[:2], 'big'),
                                 {'short': 3, 'late': 4}.get(failure, 32))
                if failure in ('none', 'ack'):
                    self.assertEqual(response[3], 28)
                    self.assertEqual(response[4:], incoming)

    def test_seeded_oracle_known_vectors(self):
        self.assertEqual(qual.pattern(12345, 16), bytes.fromhex('7aafa0ead3629838784cbedf42670bfc'))
        self.assertEqual(qual.pattern(12345 ^ 0xa5c39e71, 16),
                         bytes.fromhex('edfadc95b9fbb4f6baf48a14687ffb67'))
        self.assertEqual(qual.terminal_safe_pattern(12345 ^ 0xa5c39e71, 16),
                         bytes.fromhex('4f5c3e567a5d75587b564b3429405d28'))
        self.assertEqual(qual.pattern(67890 ^ 0xa5c39e71, 1024)[654:656], b'\x1bZ')
        self.assertTrue(all(32 <= value <= 126 for value in
                            qual.terminal_safe_pattern(67890 ^ 0xa5c39e71, 65536)))

    def test_native_failed_q_refuses_later_read_before_close(self):
        incoming = qual.pattern(12345 ^ 0xa5c39e71, 32)
        fake = f'''
import sys, types
class Serial:
    def __init__(self, **kwargs):
        self.write_timeout = kwargs.get('write_timeout')
        self.pending = bytearray()
        self.sent = bytearray()
    def open(self): pass
    _port_handle = 7
    def close(self): pass
    def write(self, data):
        self.sent += data
        if len(self.sent) == 4: self.pending += {incoming[:24]!r}
        return len(data)
    def read(self, count):
        part = bytes(self.pending[:count]); del self.pending[:count]
        return part
sys.modules['serial'] = types.SimpleNamespace(Serial=Serial)
sys.argv = ['native', 'COM99', 'test', '2000000']
exec({with_fake_comm(core._WINDOWS_SERIAL.replace('owner = identity()', "owner = b'fake-owner'"))!r})
'''
        outbound = qual.pattern(12345, 32)
        q = b'Q' + len(outbound).to_bytes(2, 'big') + (500).to_bytes(2, 'big') + outbound
        run = subprocess.run([sys.executable, '-c', fake], input=q+b'R\x00\x01C',
                             capture_output=True, timeout=3)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn(b'short write: close only', run.stderr)
        self.assertNotIn(b'CLOSED', run.stdout)
        packets = []
        data = run.stdout
        while data:
            size = int.from_bytes(data[:2], 'big')
            packets.append(data[2:2+size]); data = data[2+size:]
        self.assertEqual(len(packets), 2)
        self.assertEqual(packets[1][2] & 10, 10)  # short Q latched; later R was refused

    def test_owned_adapter_duplex_reply_contract(self):
        adapter = object.__new__(core.WindowsSerial)
        expected = qual.pattern(1, 32)
        calls = []
        adapter.wire_fault = False
        adapter._loader_exchange = lambda op, data, deadline: (
            calls.append((op, data, deadline)) or b'\x00\x20\x00\x18' + expected)
        self.assertEqual(adapter.duplex_uart(b'Z'*32, deadline=7), (expected, 24))
        self.assertEqual(calls, [(b'Q', b'Z'*32, 7)])
        adapter._loader_exchange = lambda op, data, deadline: b'\x00\x08\x01\x00'
        with self.assertRaisesRegex(core.ConsoleError,
                                    r'duplex short or late; sent=8/32 native_fault=1 reasons=host-short '
                                    r'received=0/32 overlap=0 last_byte=none'):
            adapter.duplex_uart(b'Z'*32, deadline=7)
        self.assertTrue(adapter.wire_fault)
        adapter.wire_fault = False
        adapter._loader_exchange = lambda op, data, deadline: b'\x00\x20\x08\x10' + b'X'*32
        with self.assertRaisesRegex(core.ConsoleError,
                                    r'sent=32/32 native_fault=8 reasons=deadline received=32/32 overlap=16 last_byte=0x58'):
            adapter.duplex_uart(b'Z'*32, deadline=7)
        self.assertTrue(adapter.wire_fault)
        self.assertEqual(adapter.last_duplex_receipt['received'], b'X'*32)

    def session(self, mode, count, *, bad_ack=False, bad_tx=False,
                short_write=False, trailing=b'', late_trailing=b'', bad_done_extra=False,
                done_internal_cr=False,
                hash_suffix=b'', fault_receipt=False):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        transport = GuestTransport(mode, count, 12345, bad_ack=bad_ack,
                                   bad_tx=bad_tx, short_write=short_write,
                                   trailing=trailing, late_trailing=late_trailing,
                                   bad_done_extra=bad_done_extra,
                                   done_internal_cr=done_internal_cr,
                                   hash_suffix=hash_suffix, fault_receipt=fault_receipt)
        session = core.Session(transport, rx=io.BytesIO(), tx=io.BytesIO(),
                               events=io.BytesIO(), sleep=lambda _: None,
                               guest_directory=directory.name)
        session.status.mode = 'linux'
        return transport, session

    def test_exact_receive_transmit_and_duplex(self):
        for mode, count in (('rx', 257), ('tx', 64), ('duplex', 97), ('duplex', 65536)):
            with self.subTest(mode=mode):
                transport, session = self.session(mode, count)
                result = session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, mode, count, 12345)
                self.assertEqual(result['host_to_guest'], 0 if mode == 'tx' else count)
                self.assertEqual(result['guest_to_host'], 0 if mode == 'rx' else count)
                self.assertEqual(result['wire_baud'], 2000000)
                self.assertEqual(bytes(transport.bulk), b'' if mode == 'tx' else qual.pattern(12345, count))
                if mode == 'rx':
                    self.assertEqual(transport.burst_lengths, [8] * 32 + [1])
                if mode == 'duplex':
                    self.assertEqual(result['host_unsent_guest_bytes'], transport.overlap)
                    self.assertEqual(transport.duplex_calls, (count + 31) // 32)
                self.assertEqual(session.status.health, 'ok')
                self.assertFalse(session.guest_guard.exists())

    def test_bad_ack_stops_next_burst_and_quarantines_guest(self):
        transport, session = self.session('rx', 64, bad_ack=True)
        with self.assertRaisesRegex(core.ConsoleError, 'acknowledgement failed'):
            session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'rx', 64, 12345)
        self.assertEqual(len(transport.bulk), 8)
        self.assertEqual(session.status.health, 'faulted')
        self.assertTrue(session.guest_guard.exists())

    def test_extra_byte_after_final_prompt_keeps_quarantine(self):
        _, session = self.session('tx', 32, trailing=b'X')
        with self.assertRaisesRegex(core.ConsoleError, 'unexplained bytes after'):
            session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'tx', 32, 12345)
        self.assertEqual(session._pending, b'X')
        self.assertEqual(session.status.health, 'faulted')
        self.assertTrue(session.guest_guard.exists())

    def test_late_byte_after_final_prompt_keeps_quarantine(self):
        _, session = self.session('tx', 32, late_trailing=b'Y')
        with self.assertRaisesRegex(core.ConsoleError, 'unexplained late bytes'):
            session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'tx', 32, 12345)
        self.assertEqual(session.status.health, 'faulted')
        self.assertTrue(session.guest_guard.exists())

    def test_corrupt_guest_tx_keeps_quarantine(self):
        _, session = self.session('tx', 32, bad_tx=True)
        with self.assertRaisesRegex(core.ConsoleError, 'guest TX mismatch'):
            session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'tx', 32, 12345)
        self.assertEqual(session.status.health, 'faulted')
        self.assertTrue(session.guest_guard.exists())

    def test_duplex_mismatch_records_exact_offset(self):
        _, session = self.session('duplex', 32, bad_tx=True)
        with self.assertRaisesRegex(core.ConsoleError, 'duplex byte mismatch'):
            session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'duplex', 32, 12345)
        events = [e for e in session.ev.getvalue().splitlines()
                  if b'"kind": "uart-duplex-byte-mismatch"' in e]
        self.assertEqual(len(events), 1)
        self.assertIn(b'"offset": 0', events[0])
        self.assertTrue(session.guest_guard.exists())

    def test_duplex_bad_ack_faults_without_another_burst(self):
        transport, session = self.session('duplex', 64, bad_ack=True)
        with self.assertRaisesRegex(core.ConsoleError, 'duplex acknowledgement mismatch'):
            session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'duplex', 64, 12345)
        self.assertEqual(transport.duplex_calls, 1)
        self.assertEqual(len(transport.bulk), 32)
        self.assertTrue(session.guest_guard.exists())

    def test_duplex_short_native_faults_without_replay(self):
        transport, session = self.session('duplex', 64, short_write=True)
        with self.assertRaisesRegex(core.ConsoleError, 'duplex short or late'):
            session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'duplex', 64, 12345)
        self.assertEqual(transport.duplex_calls, 1)
        self.assertEqual(len(transport.bulk), 8)
        self.assertTrue(session.guest_guard.exists())

    def test_duplex_failed_receipt_retains_exact_prefix_and_mismatch(self):
        transport, session = self.session('duplex', 64, fault_receipt=True)
        with self.assertRaisesRegex(core.ConsoleError, 'last_byte=0x4e'):
            session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'duplex', 64, 12345)
        self.assertEqual(transport.duplex_calls, 1)
        self.assertTrue(session.tx.getvalue().endswith(qual.pattern(12345, 32)))
        self.assertTrue(session.rx.getvalue().endswith(transport.seeded_tx[:31]+b'N'))
        events = [e for e in session.ev.getvalue().splitlines()
                  if b'"kind": "uart-duplex-failed-receipt"' in e]
        self.assertEqual(len(events), 1)
        self.assertIn(b'"matched_prefix": 31', events[0])
        self.assertIn(b'"actual_byte": 78', events[0])
        self.assertTrue(session.guest_guard.exists())

    def test_extra_done_field_faults(self):
        _, session = self.session('duplex', 32, bad_done_extra=True)
        with self.assertRaisesRegex(core.ConsoleError, 'DONE/count/status mismatch'):
            session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'duplex', 32, 12345)
        self.assertTrue(session.guest_guard.exists())

    def test_internal_done_carriage_return_faults(self):
        _, session = self.session('tx', 32, done_internal_cr=True)
        with self.assertRaisesRegex(core.ConsoleError, 'DONE/count/status mismatch'):
            session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'tx', 32, 12345)
        self.assertTrue(session.guest_guard.exists())

    def test_short_native_write_keeps_quarantine(self):
        transport, session = self.session('rx', 32, short_write=True)
        with self.assertRaisesRegex(core.ConsoleError, 'short or late write'):
            session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'rx', 32, 12345)
        self.assertEqual(len(transport.bulk), 7)
        self.assertEqual(session.status.health, 'faulted')
        self.assertTrue(session.guest_guard.exists())

    def test_bad_helper_digest_rejects_before_binary_or_guest_lease(self):
        transport, session = self.session('rx', 32)
        with self.assertRaisesRegex(core.ConsoleError, 'helper SHA256 mismatch'):
            session.qualify_uart('/tmp/n2q/uart_qual', 'b' * 64, 'rx', 32, 12345)
        self.assertEqual(bytes(transport.bulk), b'')
        self.assertFalse(session.guest_guard.exists())

    def test_helper_hash_rejects_extra_normalized_reply_bytes(self):
        for suffix in (b'X', b'\r\n', b'\x1b[31mX\x1b[0m'):
            with self.subTest(suffix=suffix):
                transport, session = self.session('rx', 32, hash_suffix=suffix)
                with self.assertRaisesRegex(core.ConsoleError, 'helper SHA256 mismatch'):
                    session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'rx', 32, 12345)
                self.assertEqual(bytes(transport.bulk), b'')
                self.assertFalse(session.guest_guard.exists())

    def test_wrong_wire_rate_rejects_before_any_command(self):
        transport, session = self.session('rx', 32)
        transport.baudrate = session.status.baud = 500000
        with self.assertRaisesRegex(ValueError, 'requires the verified 2 Mbaud session'):
            session.qualify_uart('/tmp/n2q/uart_qual', HELPER_SHA, 'rx', 32, 12345)
        self.assertEqual(bytes(transport.command), b'')

    def test_controller_admits_only_bounded_qualification(self):
        controller = Controller()
        submitted = []
        controller.submit = lambda operation, argument=None: submitted.append((operation, argument))
        controller.command(f'/uart-qual /tmp/n2q/uart_qual {HELPER_SHA} duplex 97 12345')
        self.assertEqual(submitted, [('uart-qual', ('/tmp/n2q/uart_qual', HELPER_SHA, 'duplex', 97, 12345))])
        for bad in (f'/uart-qual /etc/passwd {HELPER_SHA} rx 32 1',
                    f'/uart-qual /tmp/n2q/uart_qual {HELPER_SHA} rx 0 1',
                    f'/uart-qual /tmp/n2q/uart_qual {HELPER_SHA} rx 32 0',
                    f'/uart-qual /tmp/n2q/uart_qual {HELPER_SHA} foo 32 1',
                    '/uart-qual /tmp/n2q/uart_qual bad rx 32 1'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                controller.command(bad)
        self.assertEqual(len(submitted), 1)


if __name__ == '__main__':
    unittest.main()
