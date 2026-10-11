"""Native PTY proof of the streaming protocol, not a guest/hardware claim.

The decoder and canonical EOF are real host programs/TTY operations. PTYs do
not reliably generate IXOFF automatically, so the bounded saturation fixture
holds the decoder behind a FIFO and asks the slave TTY to emit TCIOFF/TCION at
its high/low watermarks. The sender sees only the public master byte stream.
"""
import array
import base64
import fcntl
import gzip
import hashlib
import os
from pathlib import Path
import pty
import random
import select
import signal
import subprocess
import tempfile
import termios
import time
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_donut_check as check


def process_states(pids):
    """Read only the known shell and decoder PIDs owned by this fixture."""
    return {pid: (Path('/proc') / str(pid) / 'stat').read_text().rsplit(')', 1)[1].split()[0]
            for pid in pids}


def wait_processes_stopped(pids, timeout=2):
    deadline = time.monotonic() + timeout
    while True:
        states = process_states(pids)
        if states and all(state == 'T' for state in states.values()):
            return states
        if time.monotonic() >= deadline:
            raise TimeoutError(f'PTY decoder stop barrier timed out: {states}')
        time.sleep(.001)


class UARTProtocolTests(unittest.TestCase):
    def test_stop_barrier_waits_for_decoder_not_only_shell(self):
        # Deterministically challenge the observed CI order: Bash stops first,
        # while the decoder remains able to drain one canonical line.
        states = [{10: 'T', 11: 'R'}, {10: 'T', 11: 'R'}, {10: 'T', 11: 'T'}]
        with patch(__name__ + '.process_states', side_effect=states) as probe, \
             patch(__name__ + '.time.sleep') as sleep:
            self.assertEqual(wait_processes_stopped((10, 11)), states[-1])
        self.assertEqual((probe.call_count, sleep.call_count), (3, 2))

    def test_stop_barrier_has_finite_timeout(self):
        with patch(__name__ + '.process_states', return_value={10: 'T', 11: 'R'}), \
             patch(__name__ + '.time.monotonic', side_effect=[0, 0, 2]), \
             patch(__name__ + '.time.sleep'):
            with self.assertRaisesRegex(TimeoutError, 'decoder stop barrier'):
                wait_processes_stopped((10, 11))

    def test_programmed_character_cadence_and_rejected_divisors(self):
        state = {'uart.dll': 14, 'uart.dlm': 0, 'uart.lcr': 0x13}
        self.assertEqual(check.uart_character_cycles(state, 224)['character_cycles'], 2240)
        for frame in range(16):
            state['uart.lcr'] = frame
            expected = 1 + (5 + (frame % 4)) + bool(frame & 8) + (2 if frame & 4 else 1)
            self.assertEqual(check.uart_character_cycles(state, 224)['character_bits'], expected)
        for dll, dlm, live in ((0, 0, 0), (14, 0, 223), (14, 1, 224)):
            with self.assertRaisesRegex(ValueError, 'divisor/live'):
                check.uart_character_cycles(dict(state, **{'uart.dll': dll, 'uart.dlm': dlm}), live)
        state.update({'uart.dll': 1, 'uart.dlm': 1, 'uart.lcr': 3})
        self.assertEqual(check.uart_character_cycles(state, 257 * 16)['character_cycles'], 41120)

    def test_diagnostic_rejects_first_drop_frame_error_and_wrap(self):
        self.assertEqual(check.check_uart_diagnostic(0, 0), {'rx_drop': 0, 'phy_error': 0})
        self.assertEqual(check.check_uart_diagnostic(0x30002, 0x30002), {'rx_drop': 3, 'phy_error': 2})
        for value, baseline, reason in ((0x10000, 0, 'RX FIFO'), (1, 0, 'PHY frame'),
                                         (0, 0xffff0000, 'RX FIFO'), (0, 65535, 'PHY frame')):
            with self.assertRaisesRegex(ValueError, reason):
                check.check_uart_diagnostic(value, baseline)

    def test_flow_deadline_duplicates_and_resume(self):
        flow = check.UARTFlow()
        flow.feed('normal\x13', 10)
        flow.feed('\x13', 19)  # repeated XOFF must not extend the deadline
        self.assertFalse(flow.can_send(29, 20))
        with self.assertRaisesRegex(TimeoutError, 'XOFF without XON'):
            flow.can_send(30, 20)
        flow.feed('\x11\x11', 31)
        self.assertTrue(flow.can_send(31, 20))
        self.assertEqual((flow.pauses, flow.resumes), (1, 1))

    def test_payload_is_bounded_canonical_lines_with_final_newline(self):
        for size in (0, 1, 1000, 33000):
            data = random.Random(212).randbytes(size)
            payload = check.stream_payload(data)
            self.assertTrue(payload.endswith('\n'))
            self.assertTrue(all(0 < len(line) <= 240 for line in payload.splitlines()))
            self.assertEqual(gzip.decompress(base64.b64decode(payload)), data)
            self.assertEqual(payload, check.stream_payload(data))

    def test_digest_rejects_wrong_missing_duplicate_and_echoed_value(self):
        digest, path = 'a' * 64, '/tmp/n2l-donut'
        valid = f'{digest}  {path}\r\n'
        check.check_upload_sha(valid, path, digest)
        for reply in ('', valid.replace(digest, 'b' * 64), valid * 2, 'echo ' + valid):
            with self.assertRaises(ValueError):
                check.check_upload_sha(reply, path, digest)


class StreamingPTYTests(unittest.TestCase):
    def setUp(self):
        root = check.ROOT / 'workdir/donut-uart-unit'
        root.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=root)
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.master, self.slave = pty.openpty()
        self.proc = subprocess.Popen(['/bin/bash', '--noprofile', '--norc', '-i'],
            stdin=self.slave, stdout=self.slave, stderr=self.slave,
            env=dict(os.environ, PS1='# ', PS2='> '), start_new_session=True)
        self.addCleanup(self.close)
        self.text = ''
        self.flow = check.UARTFlow()
        self.until('# ')
        self.command("stty icanon -echo -echonl eof '^D' ixoff", 99)

    def close(self):
        if self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc.wait(timeout=2)
        os.close(self.master)
        os.close(self.slave)

    def pump(self, timeout=0.01):
        if select.select([self.master], [], [], timeout)[0]:
            chunk = os.read(self.master, 4096).decode('latin-1')
            self.text += chunk
            self.flow.feed(chunk, time.monotonic())

    def until(self, marker, start=0, timeout=5):
        deadline = time.monotonic() + timeout
        while marker not in self.text[start:] and time.monotonic() < deadline:
            self.pump()
        self.assertIn(marker, self.text[start:])
        return self.text[start:]

    def command(self, command, sequence):
        start = len(self.text)
        os.write(self.master, (command + f'; r=$?; printf "\\nN2L_DONE_{sequence}:%s\\n" "$r"\n').encode())
        self.until(f'N2L_DONE_{sequence}:', start)
        self.until('# ', start)
        result = check.command_completion(self.text[start:], sequence)
        self.assertIsNotNone(result)
        return result[1], self.text[start:]

    def receiver(self, sequence, held=False):
        destination = str(self.path / 'binary')
        if held:
            self.gate = self.path / 'gate'
            os.mkfifo(self.gate)
            status, _ = self.command(f'base64() {{ read -r release < {self.gate}; command base64 "$@"; }}', 98)
            self.assertEqual(status, 0)
        start = len(self.text)
        command = check.stream_receiver(destination, sequence)
        os.write(self.master, (command + f'; r=$?; printf "\\nN2L_DONE_{sequence}:%s\\n" "$r"\n').encode())
        self.until(f'\r\nN2L_RX_READY_{sequence}\r\n', start)
        return destination, start

    def test_saturated_input_pauses_resumes_decodes_and_returns_prompt(self):
        data = random.Random(212).randbytes(33000)
        payload = (check.stream_payload(data) + '\x04').encode()
        destination, start = self.receiver(0, held=True)
        sent = 0
        # Fill almost the entire 4096-byte canonical queue while decoder is held.
        # 16 complete lines use 3856 bytes; leave headroom for in-flight bytes.
        while sent < 16 * 241:
            part = payload[sent:sent+241]
            self.assertEqual(os.write(self.master, part), len(part))
            sent += len(part)
        queued = array.array('i', [0])
        deadline = time.monotonic() + 2
        while queued[0] < sent and time.monotonic() < deadline:
            fcntl.ioctl(self.slave, termios.FIONREAD, queued, True)
            time.sleep(.001)
        self.assertEqual(queued[0], sent)
        termios.tcflow(self.slave, termios.TCIOFF)
        self.until('\x13', start)
        frozen = sent
        for _ in range(5):
            self.assertFalse(self.flow.can_send(time.monotonic(), 5))
            self.pump()
        self.assertEqual(sent, frozen)
        with self.gate.open('w') as gate:
            gate.write('release\n')
        while queued[0] and time.monotonic() < deadline:
            fcntl.ioctl(self.slave, termios.FIONREAD, queued, True)
            time.sleep(.001)
        self.assertEqual(queued[0], 0)
        termios.tcflow(self.slave, termios.TCION)
        self.until('\x11', start)
        while sent < len(payload):
            self.pump(.001)
            if self.flow.can_send(time.monotonic(), 5):
                part = payload[sent:sent+64]
                sent += os.write(self.master, part)
        self.until('N2L_DONE_0:0\r\n', start)
        self.until('# ', start)
        self.assertEqual((self.flow.pauses, self.flow.resumes), (1, 1))
        status, reply = self.command(f'gunzip {destination}.gz && chmod 755 {destination} && sha256sum {destination}', 1)
        self.assertEqual(status, 0)
        check.check_upload_sha(reply, destination, hashlib.sha256(data).hexdigest())
        self.assertEqual(Path(destination).read_bytes(), data)
        # The same actual decoded binary is rejected against a wrong SHA.
        with self.assertRaises(ValueError):
            check.check_upload_sha(reply, destination, '0' * 64)
        self.assertEqual(self.command('printf "shell survives EOF\\n"', 2)[0], 0)

    def test_three_saturated_pause_resume_cycles(self):
        data = random.Random(212).randbytes(33000)
        payload = (check.stream_payload(data) + '\x04').encode()
        decoder_pid = self.path / 'decoder.pid'
        # Expose the actual decoder PID so its asynchronous group stop can be
        # observed independently of Bash. Explicit stdin keeps the background
        # child connected to the PTY; wait preserves its exact exit status.
        identify = (f'base64() {{ command base64 "$@" <&0 & decoder=$!; '
                    f'printf "%s\\n" "$decoder" > {decoder_pid}; wait "$decoder"; }}')
        self.assertEqual(self.command('set +m; ' + identify, 97)[0], 0)
        destination, start = self.receiver(0)
        deadline, pid_text = time.monotonic() + 2, ''
        while time.monotonic() < deadline:
            if decoder_pid.exists():
                pid_text = decoder_pid.read_text()
                if pid_text.endswith('\n') and pid_text[:-1].isdecimal():
                    break
            self.pump(.001)
        self.assertTrue(pid_text.endswith('\n') and pid_text[:-1].isdecimal())
        decoder = int(pid_text)
        self.assertGreater(decoder, 0)
        sent = 0
        for cycle in range(3):
            os.killpg(self.proc.pid, signal.SIGSTOP)
            _, status = os.waitpid(self.proc.pid, os.WUNTRACED)
            self.assertTrue(os.WIFSTOPPED(status))
            # waitpid above observes only Bash. SIGSTOP delivery to its base64
            # child is asynchronous; wait for every live owned reader before
            # writing the exact 16-line saturation batch.
            wait_processes_stopped((self.proc.pid, decoder))
            for _ in range(16):
                part = payload[sent:sent+241]
                sent += os.write(self.master, part)
            queued = array.array('i', [0])
            end = time.monotonic() + 2
            while queued[0] != 3856 and time.monotonic() < end:
                fcntl.ioctl(self.slave, termios.FIONREAD, queued, True)
                time.sleep(.001)
            self.assertEqual(queued[0], 3856)
            mark = len(self.text)
            termios.tcflow(self.slave, termios.TCIOFF)
            self.until('\x13', mark)
            self.assertFalse(self.flow.can_send(time.monotonic(), 2))
            os.killpg(self.proc.pid, signal.SIGCONT)
            while queued[0] and time.monotonic() < end:
                fcntl.ioctl(self.slave, termios.FIONREAD, queued, True)
                time.sleep(.001)
            self.assertEqual(queued[0], 0)
            mark = len(self.text)
            termios.tcflow(self.slave, termios.TCION)
            self.until('\x11', mark)
            self.assertTrue(self.flow.can_send(time.monotonic(), 2))
        while sent < len(payload):
            self.pump(.001)
            if self.flow.can_send(time.monotonic(), 2):
                sent += os.write(self.master, payload[sent:sent+64])
        self.until('N2L_DONE_0:0\r\n', start)
        self.until('# ', start)
        self.assertEqual((self.flow.pauses, self.flow.resumes), (3, 3))
        status, reply = self.command(f'gunzip {destination}.gz && sha256sum {destination}', 1)
        self.assertEqual(status, 0)
        check.check_upload_sha(reply, destination, hashlib.sha256(data).hexdigest())

    def test_line_and_padding_boundaries(self):
        for sequence, size in enumerate((0, 1, 2, 3, 156, 157, 158, 159, 160, 336, 337, 338)):
            data = random.Random(212).randbytes(size)
            destination, start = self.receiver(sequence)
            os.write(self.master, (check.stream_payload(data)+'\x04').encode())
            self.until(f'N2L_DONE_{sequence}:0\r\n', start)
            self.until('# ', start)
            status, reply = self.command(f'gunzip {destination}.gz && sha256sum {destination}', sequence+20)
            self.assertEqual(status, 0)
            check.check_upload_sha(reply, destination, hashlib.sha256(data).hexdigest())
            Path(destination).unlink()

    def test_invalid_decoder_data_returns_nonzero_and_prompt(self):
        _, start = self.receiver(0)
        os.write(self.master, b'not!base64\n\x04')
        self.until('N2L_DONE_0:1\r\n', start)
        self.until('# ', start)
        self.assertEqual(check.command_completion(self.text[start:], 0)[1], 1)

    def test_public_xoff_without_resume_has_finite_timeout(self):
        _, start = self.receiver(0, held=True)
        termios.tcflow(self.slave, termios.TCIOFF)
        self.until('\x13', start)
        with self.assertRaisesRegex(TimeoutError, 'XOFF without XON'):
            self.flow.can_send(self.flow.since + 5, 5)
        self.assertNotIn('N2L_DONE_0:', self.text[start:])


if __name__ == '__main__':
    unittest.main()
