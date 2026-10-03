"""Clock-owner handoff, independent of the hardware's recorded ROM pin."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from src.nand2linux.tools import n2l1 as n
from src.nand2linux.tools.tests import loader_profile_fixture as fixture

ROOT = Path(__file__).resolve().parents[4]


class ClockOwnerTests(unittest.TestCase):
    def load(self, directory, value):
        path = Path(directory)/'profile.json'
        path.write_text(json.dumps(value))
        return n.load_profile(path, approved_sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    def test_profile_uses_platform_facts_without_recipe_clock_duplicates(self):
        profile = fixture.value()
        recipe = json.loads((ROOT/'src/nand2linux/cfg/software.json').read_text())
        self.assertNotIn('clock_hz', recipe)
        self.assertNotIn('uart_clock_hz', recipe)
        (ROOT/'workdir').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'workdir') as d:
            actual = self.load(d, profile)
            self.assertEqual(actual['fast_divisor'], 25)
            self.assertEqual(actual['uart']['clock_source'], 'src/nand2linux/cfg/platform.json')
            profile['uart']['clock_source'] = 'src/nand2linux/cfg/software.json'
            with self.assertRaisesRegex(ValueError, 'canonical platform facts'):
                self.load(d, profile)

    def test_wrong_platform_clock_is_not_accepted_or_fallback(self):
        original = n._read
        def bad(path, *args, **kwargs):
            raw = original(path, *args, **kwargs)
            if Path(path) == n.linux_software.CONFIG:
                value = json.loads(raw); value['uart_clock_hz'] = 25000000
                return json.dumps(value).encode()
            return raw
        (ROOT/'workdir').mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT/'workdir') as d, patch.object(n, '_read', bad):
            with self.assertRaisesRegex(ValueError, 'UART reference clock mismatch'):
                self.load(d, fixture.value())

    def test_actual_pure_imports_succeed_without_hardware_evidence(self):
        for module in ('n2l1', 'n2l_console_loader'):
            run = subprocess.run([sys.executable, '-B', '-c', f'from src.nand2linux.tools import {module}'],
                                 cwd=ROOT, capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == '__main__':
    unittest.main()
