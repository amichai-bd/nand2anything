"""Fail-closed external full-SoC view admission, without EDA tools or PDKs."""
import hashlib
from pathlib import Path
import tempfile
import unittest

from tools.asic import soc_inputs


class LockedViews(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'view.lib').write_bytes(b'owned test view')
        self.hash = hashlib.sha256(b'owned test view').hexdigest()

    def test_exact_file_and_internal_symlink(self):
        (self.root / 'alias.lib').symlink_to('view.lib')
        expected = {'view.lib': self.hash, 'alias.lib': self.hash}
        self.assertEqual(soc_inputs.check_files(self.root, expected), expected)

    def test_tamper_rejected(self):
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            soc_inputs.check_files(self.root, {'view.lib': '0' * 64})

    def test_missing_rejected(self):
        with self.assertRaises(FileNotFoundError):
            soc_inputs.check_files(self.root, {'absent.lib': self.hash})

    def test_escaping_paths_rejected(self):
        for path in ('../view.lib', '/tmp/view.lib'):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'unsafe'):
                soc_inputs.check_files(self.root, {path: self.hash})
        (self.root / 'escape').symlink_to(self.root.parent)
        with self.assertRaisesRegex(ValueError, 'escapes'):
            soc_inputs.check_files(self.root, {'escape': self.hash})


if __name__ == '__main__':
    unittest.main()
