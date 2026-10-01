"""Short host C compiles/fake MMIO only. Target helper is never executed."""
from pathlib import Path
import subprocess
import re
import tempfile
import unittest
from src.nand2linux.tools.n2l_capture_media import decode, CAPTURE_BYTES

ROOT = Path(__file__).resolve().parents[4]


class ActualCaptureHelper(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        output = ROOT / 'workdir/capture-host-tests'
        output.mkdir(parents=True, exist_ok=True)
        cls.scratch = tempfile.TemporaryDirectory(dir=output)
        cls.binary = Path(cls.scratch.name) / 'capture-fake'
        for arguments in (
            ['src/nand2linux/tools/tests/capture_fake.c', '-o', str(cls.binary)],
            ['-c', 'src/nand2linux/sw/vga_text/vga_capture.c', '-o', str(Path(cls.scratch.name) / 'capture.o')],
        ):
            result = subprocess.run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', *arguments],
                                    cwd=ROOT, capture_output=True, timeout=5)
            if result.returncode or result.stdout or result.stderr:
                raise AssertionError((result.returncode, result.stdout, result.stderr))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def test_actual_success_short_writes_and_dynamic_status(self):
        for mode in (0, 5, 15):
            with self.subTest(mode=mode):
                result = subprocess.run([self.binary, str(mode)], capture_output=True, timeout=2)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(result.stdout), CAPTURE_BYTES)
                capture = decode(result.stdout, bytes([1]) * 4096)
                self.assertEqual(capture.cells, bytes([1]) * 2400)
                self.assertEqual(capture.statuses, (1, 1, 6, 6) if mode==15 else (1, 1, 1, 1))

    def test_failures_do_not_emit_accepted_artifact(self):
        for mode in set(range(1, 20)) - {5, 15}:
            with self.subTest(mode=mode):
                result = subprocess.run([self.binary, str(mode)], capture_output=True, timeout=2)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b'')

    def test_cleanup_and_output_clock_failures_require_failed_exit(self):
        for mode in range(20, 28):
            with self.subTest(mode=mode):
                result = subprocess.run([self.binary, str(mode)], capture_output=True, timeout=2)
                self.assertNotEqual(result.returncode, 0)
                expected = CAPTURE_BYTES if mode in (20, 26, 27) else 97 if mode==23 else 0
                self.assertEqual(len(result.stdout), expected)

    def test_fixed_map_binding_rejects_owner_constant_drift(self):
        scratch = Path(self.scratch.name) / 'map-adversaries'
        capture_dir = scratch / 'vga_text'
        header_dir = scratch / 'include/n2l'
        capture_dir.mkdir(parents=True)
        header_dir.mkdir(parents=True)
        for name in ('vga_capture.c', 'text_window.h'):
            (capture_dir / name).write_bytes((ROOT / 'src/nand2linux/sw/vga_text' / name).read_bytes())
        original = (ROOT / 'src/nand2linux/sw/include/n2l/memory_map.h').read_text()
        names = ('N2L_N2L_VGA_BASE', 'N2L_N2L_VGA_CTRL_SIZE',
                 'N2L_N2L_VGA_TEXT_BASE', 'N2L_N2L_VGA_TEXT_SIZE',
                 'N2L_N2L_VGA_FONT_BASE', 'N2L_N2L_VGA_FONT_SIZE',
                 'N2L_VGA_TEXT_COLUMNS', 'N2L_VGA_TEXT_ROWS', 'N2L_VGA_TEXT_CELL_BYTES',
                 'N2L_VGA_GLYPH_WIDTH', 'N2L_VGA_GLYPH_HEIGHT', 'N2L_VGA_GLYPH_COUNT',
                 'N2L_N2L_VGA_CTRL_OFFSET', 'N2L_N2L_VGA_COLOR_OFFSET',
                 'N2L_N2L_VGA_STATUS_OFFSET', 'N2L_N2L_VGA_GEOMETRY_OFFSET')
        for name in (None, *names):
            content = original
            if name:
                content, count = re.subn(r'(?m)^(#define ' + name + r' )[^\n]+$', r'\g<1>999u', original)
                self.assertEqual(count, 1)
            (header_dir / 'memory_map.h').write_text(content)
            result = subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                                     '-fsyntax-only', str(capture_dir / 'vga_capture.c')],
                                    capture_output=True, timeout=5)
            with self.subTest(name=name):
                self.assertEqual(result.returncode == 0, name is None, result.stderr)
                if name: self.assertIn(b'static assertion failed', result.stderr)


if __name__ == '__main__': unittest.main()
