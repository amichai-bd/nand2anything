"""The simulation-initialization fixture's authored ROM image must be tracked.

`*.hex` is ignored repository-wide for generated images; this four-word test
vector is authored input and is added explicitly, so a fresh checkout has the
file the fixture and the evidence vectors read.
"""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[4]
FIXTURE = 'src/common/dv/clock_reset/n2a_sim_init_fixture.sv'
IMAGE = 'src/common/dv/clock_reset/n2a_sim_init_rom.hex'


class SimInitInputTests(unittest.TestCase):
    def test_rom_image_is_tracked_and_referenced(self):
        tracked = subprocess.run(['git', 'ls-files', '--', FIXTURE, IMAGE], cwd=ROOT,
                                 check=True, capture_output=True, text=True).stdout.split()
        self.assertEqual(sorted([FIXTURE, IMAGE]), sorted(tracked))
        self.assertIn(f'"{IMAGE}"', (ROOT / FIXTURE).read_text())
        words = (ROOT / IMAGE).read_text().split()
        self.assertEqual(['1234', 'abcd', '0f0f', 'f00f'], words)


if __name__ == '__main__':
    unittest.main()
