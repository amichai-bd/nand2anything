"""Native PTY checks for the direct Linux UART qualification helper."""
from __future__ import annotations

import os
import pty
import re
import select
import subprocess
import tempfile
import termios
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / 'src/nand2linux/sw/uart_qual/uart_qual.c'


def pattern(seed: int, count: int) -> bytes:
    data = bytearray()
    for _ in range(count):
        seed ^= seed << 13 & 0xffffffff
        seed ^= seed >> 17
        seed ^= seed << 5 & 0xffffffff
        seed &= 0xffffffff
        data.append(seed & 0xff)
    return bytes(data)


class GuestUartQualificationTest(unittest.TestCase):
    def run_case(self, mode: str, count: int, *, corrupt: bool = False,
                 check_credit: bool = False, seed: int = 12345):
        master, slave = pty.openpty()
        saved = termios.tcgetattr(slave)
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / 'uart_qual'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2',
                            str(SOURCE), '-o', str(executable)], check=True,
                           capture_output=True, timeout=10)
            process = subprocess.Popen([str(executable), mode, str(count), str(seed)],
                                       stdin=slave, stdout=slave, stderr=slave)
            self.addCleanup(lambda: process.kill() if process.poll() is None else None)
            deadline = time.monotonic() + 5
            buffered = bytearray()

            def take(size: int) -> bytes:
                while len(buffered) < size:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0 or not select.select([master], [], [], remaining)[0]:
                        self.fail(f'PTY timeout after {len(buffered)}/{size} bytes')
                    buffered.extend(os.read(master, 4096))
                result = bytes(buffered[:size])
                del buffered[:size]
                return result

            self.assertEqual(take(len(f'N2Q_READY {mode} {count} {seed}\n')),
                             f'N2Q_READY {mode} {count} {seed}\n'.encode())
            rx = pattern(seed, count)
            tx_raw = pattern(seed ^ 0xa5c39e71, count)
            tx = (bytes(32 + value % 95 for value in tx_raw)
                  if mode == 'duplex' else tx_raw)
            if mode == 'rx':
                if corrupt:
                    rx = bytes([rx[0] ^ 1]) + rx[1:]
                for offset in range(0, count, 8):
                    os.write(master, rx[offset:offset + 8])
                    if corrupt:
                        break
                    self.assertEqual(take(1), b'\x06')
            elif mode == 'tx':
                self.assertEqual(take(count), tx)
            else:
                overlap_bytes = 0
                for offset in range(0, count, 32):
                    width = min(32, count - offset)
                    for part in range(0, width, 4):
                        size = min(4, width - part)
                        os.write(master, rx[offset + part:offset + part + size])
                        self.assertEqual(take(size), tx[offset + part:offset + part + size])
                        if part + size < width:
                            overlap_bytes += size
                            if check_credit and offset == 0:
                                self.assertFalse(buffered, 'guest TX ran ahead of RX credit')
                                self.assertFalse(select.select([master], [], [], 0.025)[0],
                                                 'guest emitted later TX bytes before RX credit')
                    self.assertEqual(take(1), b'\x06')
                if count > 8:
                    self.assertGreater(overlap_bytes, 0)
            line = bytearray()
            while not line.endswith(b'\n') and len(line) < 80:
                line += take(1)
            match = re.fullmatch(rb'N2Q_DONE (\d+) (\d+) (\d+)\r\n', line)
            self.assertIsNotNone(match, line)
            self.assertEqual((int(match[1]), int(match[2])),
                             (0 if mode == 'tx' or corrupt else count,
                              0 if mode == 'rx' or corrupt else count))
            self.assertEqual(int(match[3]), 1 if corrupt else 0)
            self.assertEqual(process.wait(timeout=2), 1 if corrupt else 0)
            self.assertEqual(termios.tcgetattr(slave), saved)

    def test_receive_exact(self):
        self.run_case('rx', 64)

    def test_receive_tail_exact(self):
        self.run_case('rx', 25)

    def test_transmit_exact(self):
        self.run_case('tx', 64)

    def test_duplex_exact(self):
        self.run_case('duplex', 96, check_credit=True)

    def test_duplex_max_count(self):
        self.run_case('duplex', 65536)

    def test_duplex_board_failure_seed_avoids_vt_query_through_byte_660(self):
        self.run_case('duplex', 1024, seed=67890)

    def test_corrupt_receive_fails(self):
        self.run_case('rx', 64, corrupt=True)

    def test_non_terminal_descriptors_refuse_before_ready(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / 'uart_qual'
            subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2',
                            str(SOURCE), '-o', str(executable)], check=True,
                           capture_output=True, timeout=10)
            run = subprocess.run([str(executable), 'rx', '8', '12345'],
                                 input=b'', capture_output=True, timeout=2)
            self.assertEqual(run.returncode, 3)
            self.assertEqual(run.stdout, b'')


if __name__ == '__main__':
    unittest.main()
