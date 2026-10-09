"""Unit tests for the retroactive IPC backfill driver (#401)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import n2l_perf_backfill as backfill  # noqa: E402


class OverlayTest(unittest.TestCase):
    def tree(self, text):
        root = Path(tempfile.mkdtemp())
        path = root / backfill.VIPT_TEST
        path.parent.mkdir(parents=True)
        path.write_text(text)
        return root, path

    def test_overlay_adds_retired_once(self):
        root, path = self.tree('x\n' + backfill.OLD_LINE + '\n')
        self.assertEqual(backfill.overlay(root), 'overlay')
        self.assertIn('total_retired', path.read_text())
        self.assertEqual(backfill.overlay(root), 'native')

    def test_unknown_test_is_not_patched(self):
        root, path = self.tree('something else\n')
        self.assertEqual(backfill.overlay(root), 'unpatchable')
        self.assertEqual(path.read_text(), 'something else\n')

    def test_main_test_is_native(self):
        repo = Path(__file__).resolve().parents[4]
        self.assertEqual(backfill.overlay(repo), 'native')

    def test_summarize(self):
        row = dict(sha='a' * 40, pr=7,
                   donut=dict(data=[dict(name='baseline', cycles=200, retired=100)]),
                   vipt=dict(data=dict(total=1000, total_retired=250, cycles={'hit': 5})))
        flat = backfill.summarize(row)
        self.assertEqual(flat['donut_baseline_ipc'], 0.5)
        self.assertEqual(flat['vipt_ipc'], 0.25)


if __name__ == '__main__':
    unittest.main()
