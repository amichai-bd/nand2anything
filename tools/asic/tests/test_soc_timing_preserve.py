"""Canonicalization hook contract tests; no EDA or network required."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest

from tools.asic.soc_baseline.bindings import BindingError
from tools.asic.soc_baseline.preserve import hook, verify_dump, wire_requirements


class Preservation(unittest.TestCase):
    def setUp(self):
        self.contract = {
            'schema': 'n2a-soc-timing-binding/1', 'top': 'top',
            'bindings': [{'signals': [{'net': 'u_reset.stages_q', 'width': 2},
                                     {'net': 'u_vga.status_q', 'width': 3}]}],
            'chains': [{'synchronous_reset': {'signal': {'net': 'u_vga.rst', 'width': 1}}}]}
        self.dump = r'''module \top
          attribute \keep 1
          wire width 2 \u_reset.stages_q
          wire width 3 \u_vga.status_q
          wire \u_vga.rst
        end
        '''

    def test_exact_dump_widths(self):
        self.assertEqual(3, len(verify_dump(self.dump, self.contract)))

    def test_missing_extra_and_changed_width_fail(self):
        for text in (self.dump.replace('wire \\u_vga.rst', ''),
                     self.dump + 'wire \\unexpected\n',
                     self.dump.replace('width 2', 'width 1')):
            with self.assertRaisesRegex(BindingError, 'inventory/width drift'):
                verify_dump(text, self.contract)

    def test_duplicate_wire_not_a_unique_witness(self):
        with self.assertRaisesRegex(BindingError, 'Duplicate/invalid'):
            verify_dump(self.dump + 'wire \\u_vga.rst\n', self.contract)

    def test_wildcard_selection_is_forbidden(self):
        for name in ('u_reset.*', 'u_reset.q[0]', 'u_reset/q', '$auto$1'):
            contract = deepcopy(self.contract)
            contract['bindings'][0]['signals'][0]['net'] = name
            with self.assertRaisesRegex(BindingError, 'nonliteral Yosys'):
                wire_requirements(contract)

    def test_hook_checks_before_setting_keep(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp)/'contract.json'
            source.write_text('{}')
            text = hook(source, self.contract, Path('/trusted/preserve.py'))
        self.assertIn('yosys flatten', text)
        self.assertIn('yosys select -assert-count 1', text)
        self.assertIn('--contract-sha256', text)
        self.assertLess(text.index(' verify --contract'), text.index('yosys setattr -set keep 1'))
        self.assertNotIn('set_false_path', text)
        self.assertNotIn('set_multicycle_path', text)


if __name__ == '__main__':
    unittest.main()
