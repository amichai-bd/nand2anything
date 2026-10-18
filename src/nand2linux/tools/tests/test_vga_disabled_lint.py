"""Nine exact disabled-branch diagnostics; no tool invocation."""
import hashlib
import json
from pathlib import Path
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/display/n2l_vga_disabled_lint.v'
DEVICE = 'src/nand2linux/rtl/other/n2l_vga.sv'
SIGNALS = ('scanout_enable', 'text_char_code', 'font_row', 'pix_rst', 'pixel_x',
           'pixel_y', 'raw_hsync', 'raw_vsync', 'raw_status')
PINS = {'src/nand2linux/rtl/other/n2l_vga.sv': 'cb1a0e58ee9c757749d1c99af3eca1f4996cdd055ae75cf8cdc3ebfbebc79bcb', 'src/nand2linux/dv/display/n2l_vga_scanout_fixture.sv': '0b6c8696425ca89dc199bbe1cf3ca6188f86577f10cd04012a83ad82c024bffc', 'src/nand2linux/dv/display/n2l_vga_scanout_disabled_fixture.sv': '5649a5860fe8264c19263ceec60ce3343f931bac30f0462c24a34fdcb48ac22c'}


def check_control(text):
    actual = [shlex.split(line) for line in text.splitlines()
              if line.strip() and not line.startswith('//') and line != '`verilator_config']
    expected = [['lint_off', '-rule', 'UNUSEDSIGNAL', '-file', prefix + DEVICE,
                 '-match', f"*Signal is not used: '{name}'*"]
                for name in SIGNALS for prefix in ('', '*/')]
    assert actual == expected, 'disabled controls widened/changed'
    return actual


class DisabledLint(unittest.TestCase):
    def test_exact_rules_and_hash_bound_branch(self):
        check_control((ROOT / CONTROL).read_text())
        for name, digest in PINS.items():
            self.assertEqual(hashlib.sha256((ROOT / name).read_bytes()).hexdigest(), digest)

    def test_no_leak_to_other_target(self):
        targets = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())['targets']
        self.assertEqual([n for n, t in targets.items() if CONTROL in t.get('sources', [])], ['n2l_vga_structural_disabled'])
        target = targets['n2l_vga_structural_disabled']
        self.assertEqual(target['sources'][2], CONTROL)
        self.assertEqual(target['top'], 'n2l_vga_scanout_disabled_fixture')
        self.assertEqual(target['testcase'], 'canonical_structural_disabled')

    def test_changed_category_file_signal_rule_count_rejected(self):
        text = (ROOT / CONTROL).read_text()
        for changed in (text.replace('UNUSEDSIGNAL', 'WIDTH', 1),
                        text.replace('*/src/', '*src/', 1),
                        text.replace("'pix_rst'", "'*'", 1),
                        text.replace('n2l_vga.sv', '*.sv', 1),
                        text + text.splitlines()[-1] + '\n',
                        '\n'.join(text.splitlines()[:-1])):
            with self.assertRaises(AssertionError):
                check_control(changed)


if __name__ == '__main__':
    unittest.main()
