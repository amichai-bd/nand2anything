"""Fail-closed external full-SoC view admission, without EDA tools or PDKs."""
import hashlib
from pathlib import Path
import tempfile
import subprocess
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


class PinnedExecution(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ('flow/Makefile', 'flow/settings.mk', 'flow/scripts/synth.tcl'):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('# pinned source\n')
        for args in (['init', '-q'], ['add', '.'],
                     ['-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                      'commit', '-qm', 'fixture']):
            subprocess.run(['git', '-C', str(self.root), *args], check=True, capture_output=True)
        self.commit = subprocess.check_output(['git', '-C', str(self.root), 'rev-parse', 'HEAD'], text=True).strip()

    def test_actual_script_bytes_match_pinned_git_objects(self):
        result = soc_inputs.check_orfs_scripts(self.root, self.commit)
        self.assertEqual(len(result), 3)

    def test_modified_script_rejected_even_when_head_matches(self):
        (self.root / 'flow/scripts/synth.tcl').write_text('# changed source\n')
        with self.assertRaisesRegex(ValueError, 'differs from pinned commit'):
            soc_inputs.check_orfs_scripts(self.root, self.commit)

    def test_added_include_rejected(self):
        (self.root / 'flow/scripts/extra.tcl').write_text('# unpinned include\n')
        with self.assertRaisesRegex(ValueError, 'unpinned ORFS execution file'):
            soc_inputs.check_orfs_scripts(self.root, self.commit)


if __name__ == '__main__':
    unittest.main()
