"""Host smoke of the #109 terminal demos: compile with the host C compiler under the
same warning contract as the RV32 build, run a tiny bounded frame count with no
pacing, and check the exact 80x30 frame contract of sw/demos/README.md.

Operand parsing is checked for the full uint32 seed range and for decimal
strings that would wrap a 32-bit accumulator. Width independence: the demos
parse operands into explicit `uint32_t` values with a bound check before every
multiply-add (`digit > limit || value > (limit - digit) / 10` rejects), and a
`_Static_assert(sizeof(uint32_t) == 4)` guards the type, so the host (64-bit
long) and the RV32 ILP32 target (32-bit long) execute the same arithmetic on
the same 32-bit values; no `long` takes part in the parse. The deputy checked
that this host cannot link 32-bit executables (`gcc -m32` fails for lack of
32-bit libgcc), so no ILP32 host variant is run here; the RV32 build itself is
a root gate.

Never builds or runs a target ELF; the RV32 build and the FPGA run are root gates.
Run: timeout 10s python3 -B -m unittest src.nand2linux.tools.tests.test_terminal_demos
"""
import os
import re
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[4]
DEMOS = ROOT / 'src/nand2linux/sw/demos'
ESC_BEGIN = b'\x1b[?25l\x1b[2J'
ESC_HOME = b'\x1b[H'
ESC_END = b'\x1b[?25h\n'
COLS, ROWS = 80, 30
FRAMES = 3
CC_FLAGS = ['-std=c11', '-Os', '-Wall', '-Wextra', '-Werror']


def frames_of(output):
    """Split a demo transcript into its frames; assert the documented prefix/suffix."""
    assert output.startswith(ESC_BEGIN), output[:16]
    assert output.endswith(ESC_END), output[-16:]
    body = output[len(ESC_BEGIN):-len(ESC_END)]
    assert body.startswith(ESC_HOME)
    frames = body.split(ESC_HOME)[1:]
    return [frame.split(b'\n') for frame in frames]


class TerminalDemoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.binaries = {}
        cc = os.environ.get('CC', 'cc')
        for name in ('donut', 'matrix'):
            out = Path(cls.tmp.name) / name
            argv = [cc, *CC_FLAGS, str(DEMOS / f'{name}.c'), '-o', str(out)]
            started = time.monotonic()
            result = subprocess.run(argv, capture_output=True, text=True, timeout=20)
            assert result.returncode == 0, f'{argv}\n{result.stderr}'
            assert result.stderr == '', result.stderr
            cls.binaries[name] = (out, time.monotonic() - started)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_demo(self, name, *args):
        started = time.monotonic()
        result = subprocess.run([str(self.binaries[name][0]), *args], capture_output=True, timeout=10)
        elapsed = time.monotonic() - started
        return result, elapsed

    def check_frames(self, output, expected_frames):
        frames = frames_of(output)
        self.assertEqual(len(frames), expected_frames)
        for index, rows in enumerate(frames):
            self.assertEqual(len(rows), ROWS, f'frame {index}: {len(rows)} rows')
            for row in rows:
                self.assertEqual(len(row), COLS, f'frame {index}: row width {len(row)}')
                self.assertTrue(all(0x20 <= b < 0x7f for b in row), f'frame {index}: nonprintable byte')
        return frames

    def test_donut_frames_are_exact_and_deterministic(self):
        first, elapsed = self.run_demo('donut', str(FRAMES), '0')
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stderr, b'')
        self.assertLess(elapsed, 5.0)
        frames = self.check_frames(first.stdout, FRAMES)
        # the torus is drawn (shaded cells) and rotates (frames differ)
        self.assertGreater(sum(row.count(b'@') + row.count(b'&') + row.count(b'#') for row in frames[0]), 20)
        self.assertNotEqual(frames[0][2:28], frames[1][2:28])
        second, _ = self.run_demo('donut', str(FRAMES), '0')
        # Only geometry is deterministic; the four HUD rows contain measurements.
        other = self.check_frames(second.stdout, FRAMES)
        self.assertEqual([frame[2:28] for frame in frames], [frame[2:28] for frame in other])
        for number, rows in enumerate(frames, 1):
            self.assertEqual(rows[0].rstrip(), f'Donut frame {number}/3 | completed {number - 1}'.encode())
            self.assertIn(b'sleep ms: requested 0 avg ', rows[28])
            self.assertIn(b'HW-wide render IPC: N/A', rows[29])
        self.assertEqual(frames[0][1].rstrip(), b'avg ms: wall N/A render N/A output N/A')
        self.assertRegex(frames[-1][1].rstrip(), rb'^avg ms: wall [0-9]+\.[0-9] render [0-9]+\.[0-9] output [0-9]+\.[0-9]$')

    def test_matrix_frames_are_exact_and_seed_deterministic(self):
        first, elapsed = self.run_demo('matrix', str(FRAMES * 10), '0', '7')
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(first.stderr, b'')
        self.assertLess(elapsed, 5.0)
        frames = self.check_frames(first.stdout, FRAMES * 10)
        # rain appears within a few frames and moves
        self.assertTrue(any(b'@' in row for row in frames[-1]))
        self.assertNotEqual(frames[-1], frames[-2])
        second, _ = self.run_demo('matrix', str(FRAMES * 10), '0', '7')
        self.assertEqual(first.stdout, second.stdout)
        other, _ = self.run_demo('matrix', str(FRAMES * 10), '0', '8')
        self.assertNotEqual(first.stdout, other.stdout)

    def test_usage_errors_and_zero_frames(self):
        for name, extra in (('donut', ['1', '0', '5']), ('matrix', ['1', '0', '5', '9'])):
            for args in (['ten'], extra, ['+5'], [' 5'], ['-1'], ['5 '], [''], ['1', '10001'],
                         ['1000001'], ['00000000001' + '0']):
                bad, _ = self.run_demo(name, *args)
                self.assertEqual(bad.returncode, 2, (name, args))
                self.assertIn(b'usage', bad.stderr)
                self.assertEqual(bad.stdout, b'', (name, args))
            none, _ = self.run_demo(name, '0', '0')
            self.assertEqual(none.returncode, 0)
            self.assertEqual(none.stdout, ESC_BEGIN + ESC_END)
        # the documented caps are accepted exactly at the limit (period 10000 with zero frames)
        for name in ('donut', 'matrix'):
            cap, _ = self.run_demo(name, '0', '10000')
            self.assertEqual(cap.returncode, 0)
        seed_cap, _ = self.run_demo('matrix', '0', '0', '4294967295')
        self.assertEqual(seed_cap.returncode, 0)
        seed_over, _ = self.run_demo('matrix', '0', '0', '4294967296')
        self.assertEqual(seed_over.returncode, 2)

    def test_operands_are_32_bit_and_wrap_safe(self):
        # (a) decimal strings that would wrap a 32-bit accumulator are rejected,
        #     never read as the wrapped value (4294967296 -> 0, 42949672950 -> 0 ...)
        for text in ('4294967296', '4294967297', '42949672950', '9999999999'):
            for name, args in (('matrix', ['0', '0', text]), ('donut', [text, '0']), ('matrix', ['0', text])):
                bad, _ = self.run_demo(name, *args)
                self.assertEqual(bad.returncode, 2, (name, args))
                self.assertIn(b'usage', bad.stderr)
        # (b) the full uint32 seed range is accepted, including values above 2^31-1
        #     (negative as a 32-bit long), and each seed yields a distinct, repeatable stream
        outputs = {}
        for seed in ('0', '1', '2147483647', '2147483648', '4294967295'):
            first, _ = self.run_demo('matrix', str(FRAMES * 10), '0', seed)
            second, _ = self.run_demo('matrix', str(FRAMES * 10), '0', seed)
            self.assertEqual(first.returncode, 0, seed)
            self.assertEqual(first.stdout, second.stdout, seed)
            self.check_frames(first.stdout, FRAMES * 10)
            outputs[seed] = first.stdout
        self.assertEqual(len(set(outputs.values())), len(outputs), 'seeds must differ')
        over, _ = self.run_demo('matrix', '0', '0', '4294967296')
        self.assertEqual(over.returncode, 2)
        # (c) frames/period caps unchanged: limits accepted exactly, one above rejected
        for name in ('donut', 'matrix'):
            ok, _ = self.run_demo(name, '0', '10000')
            self.assertEqual(ok.returncode, 0)
            bad, _ = self.run_demo(name, '0', '10001')
            self.assertEqual(bad.returncode, 2)
            bad, _ = self.run_demo(name, '1000001', '0')
            self.assertEqual(bad.returncode, 2)

    def test_pacing_is_bounded(self):
        result, elapsed = self.run_demo('donut', '3', '50')
        self.assertEqual(result.returncode, 0)
        self.assertGreaterEqual(elapsed, 0.14)
        rows = self.check_frames(result.stdout, 3)[-1]
        sleep = re.fullmatch(rb'sleep ms: requested 50 avg ([0-9]+\.[0-9])', rows[28].rstrip())
        self.assertIsNotNone(sleep)
        self.assertGreaterEqual(float(sleep[1]), 49.0)
        wall = re.match(rb'avg ms: wall ([0-9]+\.[0-9])', rows[1])
        self.assertGreaterEqual(float(wall[1]), float(sleep[1]))
        self.assertLess(elapsed, 3.0)


if __name__ == '__main__':
    unittest.main()
