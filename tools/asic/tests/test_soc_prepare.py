"""Preparation safety and exact upstream-flow integration; no EDA dependency."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

from tools.asic.soc_baseline import prepare


class PrepareInputs(unittest.TestCase):
    def test_fresh_output_is_checkout_local_and_nonexistent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            wanted = root / 'workdir' / 'run'
            self.assertEqual(prepare.fresh_output(wanted, root), wanted)
            wanted.mkdir(parents=True)
            with self.assertRaisesRegex(ValueError, 'already exists'):
                prepare.fresh_output(wanted, root)
            for path in (root, root / 'elsewhere', root / 'workdir'):
                with self.assertRaisesRegex(ValueError, 'below this checkout'):
                    prepare.fresh_output(path, root)

    def test_make_path_rejects_substitution_and_whitespace(self):
        for path in ('has space', 'has\nnewline', '$(shell-command)', 'has#comment', 'has{brace'):
            with self.subTest(path=path), self.assertRaises(ValueError):
                prepare.make_path(Path(path))

    def test_mapping_hook_sources_original_flow_before_binding(self):
        text = (prepare.ROOT / 'tools/asic/soc_baseline/synth.tcl').read_text()
        self.assertLess(text.index('source [file join $::env(SCRIPTS_DIR) synth.tcl]'),
                        text.index('yosys write_json'))
        self.assertLess(text.index('yosys write_json'), text.index('exec {*}$command'))
        self.assertIn('foreach liberty $::env(LIB_FILES)', text)
        self.assertNotIn('set_false_path', text)
        self.assertNotIn('catch', text)
        self.assertEqual(text.count('exec {*}$admission'), 3)
        self.assertLess(text.index('exec {*}$admission'), text.index('source [file join'))


class ExecutionAdmission(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.out = self.root / 'workdir/prepared'
        self.out.mkdir(parents=True)
        for name in ('source.sv', 'helper.py'):
            (self.root / name).write_text('original bytes\n')
        self.views = {'view_receipt_sha256': 'test-view-receipt'}
        (self.out / 'views.json').write_text(json.dumps(self.views))
        (self.out / 'source.json').write_text(json.dumps({'sources': ['source.sv']}))
        self.receipt = {
            'schema_version': 2, 'project': 'n2d', 'root': str(self.root),
            'top': 'n2d_asic_soc', 'orfs': str(self.root / 'orfs'), 'sram': str(self.root / 'sram'),
            'execution_environment': {'VERILOG_DEFINES': ['-DSYNTHESIS'],
                                      'VERILOG_TOP_PARAMS': '', 'LIB_FILES': ['pinned.lib'],
                                      'SDC_FILE': str(self.out / 'reference.sdc')},
            'generated_sha256': {p.name: prepare.soc_inputs.digest(p) for p in self.out.iterdir()},
            'source_sha256': {'source.sv': prepare.soc_inputs.digest(self.root / 'source.sv')},
            'helper_sha256': {'helper.py': prepare.soc_inputs.digest(self.root / 'helper.py')},
        }
        (self.out / 'prepared.json').write_text(json.dumps(self.receipt))

    def verify(self, **kwargs):
        with patch.object(prepare.soc_inputs, 'validate', return_value=self.views):
            return prepare.verify(self.out, root=self.root, **kwargs)

    def test_unchanged_inputs_admitted(self):
        self.assertEqual(self.verify()['result'], 'PASS')

    def test_changed_source_or_helper_rejected(self):
        for name in ('source.sv', 'helper.py'):
            with self.subTest(name=name):
                path = self.root / name
                original = path.read_bytes()
                path.write_text('changed after preparation\n')
                with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                    self.verify()
                path.write_bytes(original)

    def test_changed_generated_hook_rejected(self):
        (self.out / 'source.json').write_text('{}')
        with self.assertRaisesRegex(ValueError, 'hash mismatch'):
            self.verify()

    def test_changed_technology_rejected(self):
        with patch.object(prepare.soc_inputs, 'validate', return_value={'changed': True}):
            with self.assertRaisesRegex(ValueError, 'technology or pinned ORFS'):
                prepare.verify(self.out, root=self.root)

    def test_wrong_flow_root_rejected(self):
        with patch.dict('os.environ', {}, clear=True):
            with self.assertRaisesRegex(ValueError, 'execution environment differs'):
                self.verify(execution=True)

    def test_execution_settings_and_liberty_cannot_be_overridden(self):
        expected = {
            'N2A_SOC_ROOT': str(self.root), 'N2A_SOC_INPUTS': str(self.out),
            'FLOW_HOME': str(self.root / 'orfs/flow'),
            'SCRIPTS_DIR': str(self.root / 'orfs/flow/scripts'),
            'DESIGN_NAME': 'n2d_asic_soc', 'PLATFORM': 'ihp-sg13g2',
            'SYNTH_MOCK_LARGE_MEMORIES': '0',
            'VERILOG_FILES': str(self.root / 'source.sv'),
            'VERILOG_DEFINES': '-DSYNTHESIS', 'VERILOG_TOP_PARAMS': '',
            'LIB_FILES': 'pinned.lib', 'SDC_FILE': str(self.out / 'reference.sdc'),
        }
        with patch.dict('os.environ', expected, clear=True):
            self.assertEqual(self.verify(execution=True)['result'], 'PASS')
        for name in ('VERILOG_FILES', 'VERILOG_DEFINES', 'VERILOG_TOP_PARAMS', 'LIB_FILES', 'SDC_FILE'):
            with self.subTest(name=name), patch.dict('os.environ', {**expected, name: 'changed'}, clear=True):
                with self.assertRaisesRegex(ValueError, 'execution'):
                    self.verify(execution=True)


if __name__ == '__main__':
    unittest.main()
