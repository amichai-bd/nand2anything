"""Console settings: the `doctor_harness` key (default codex, codex|claude, persisted through the launcher
schema) next to the existing `console_input` key. Every test points the settings root at a private
temporary directory below workdir/; the repository's workdir/launchers/n2l_tui.json is never touched."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))
from src.nand2linux.tools import n2l_console_setup as setup   # noqa: E402


class DoctorHarnessSettingTests(unittest.TestCase):
    def setUp(self):
        (ROOT / 'workdir').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / 'workdir', prefix='test-setup-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'workdir').mkdir()
        root = patch.object(setup, 'ROOT', self.root)
        root.start(); self.addCleanup(root.stop)

    def base(self):
        return {'transport': 'Start disconnected', 'port': 'COM7', 'host_directory': str(self.root), 'sdk_manifest': '', 'prompt': '# ',
                'helper': '', 'console_input': 'legacy', 'quartus_bin': '', 'wsl_distro': '', 'boot_dir': ''}

    def test_default_is_codex_and_both_harnesses_validate(self):
        self.assertEqual(setup.DEFAULTS['doctor_harness'], 'codex')
        self.assertEqual(setup.DOCTOR_HARNESSES, ('codex', 'claude'))
        self.assertIn('doctor_harness', setup.HINTS)
        self.assertEqual(setup.validate(self.base(), root=self.root)['doctor_harness'], 'codex')
        for harness in setup.DOCTOR_HARNESSES:
            self.assertEqual(setup.validate({**self.base(), 'doctor_harness': harness}, root=self.root)['doctor_harness'], harness)
        with self.assertRaisesRegex(ValueError, 'doctor_harness: codex or claude'):
            setup.validate({**self.base(), 'doctor_harness': 'gemini'}, root=self.root)

    def test_save_and_load_round_trip_the_harness_and_normalize_an_unknown_saved_value(self):
        with patch.object(setup, 'guess_windows_python', return_value=None):
            setup.save({**self.base(), 'doctor_harness': 'claude'})
            self.assertEqual(setup.load()['doctor_harness'], 'claude')
            self.assertEqual(setup.load()['console_input'], 'legacy')
            saved = setup._launcher().read_settings(self.root)
            self.assertEqual(saved['doctor_harness'], 'claude')
            self.assertEqual(set(saved) <= set(setup.KEYS), True)
            setup._launcher().save_settings({**saved, 'doctor_harness': 'gemini'}, self.root)
            self.assertEqual(setup.load()['doctor_harness'], 'codex')   # an unknown saved value falls back, never breaks the form
        self.assertTrue((self.root / 'workdir/launchers/n2l_tui.json').is_file())   # the private root, not the repository's settings file
        self.assertEqual(setup._launcher().read_settings(self.root)['doctor_harness'], 'gemini')   # the launcher stores, setup normalises

    def test_files_backend_new_default_imported_legacy_and_explicit_upgrade(self):
        with patch.object(setup, 'guess_windows_python', return_value=None):
            self.assertEqual(setup.load()['files_backend'], 'mailbox')
            setup.save(self.base())
            self.assertEqual(setup.load()['files_backend'], 'relay')
            upgraded = setup.validate({**self.base(), 'files_backend': 'mailbox'})
            setup.save(upgraded)
            self.assertEqual(setup.load()['files_backend'], 'mailbox')
            self.assertEqual(setup._launcher().read_settings(self.root)['files_backend'], 'mailbox')
        with self.assertRaisesRegex(ValueError, 'files_backend'):
            setup.validate({**self.base(), 'files_backend': 'automatic'})


if __name__ == '__main__':
    unittest.main()
