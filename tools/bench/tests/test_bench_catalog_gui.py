"""Browser lifecycle regressions execute the shipped JS over fake DOM/HTTP/WS."""
import os
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[3]


class CatalogGUI(unittest.TestCase):
    def test_catalog_lifecycle(self):
        result = subprocess.run([os.environ.get('BENCH_NODE', 'node'),
                                 'tools/bench/tests/fixtures/catalog_gui.cjs'],
                                cwd=ROOT, text=True, capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('catalog lifecycle: 6 scenarios PASS', result.stdout)


if __name__ == '__main__':
    unittest.main()
