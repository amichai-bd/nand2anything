"""Guard the exact diagnostic boundary of idle-JTAG SoC compositions."""
import hashlib
import json
from pathlib import Path
import re
import shlex
import unittest

ROOT = Path(__file__).resolve().parents[4]
CONTROL = 'src/nand2linux/dv/input/n2l_jtag_soc_lint.v'
RESET = 'src/common/rtl/n2a_reset_sync.sv'
ENDPOINT = 'src/common/rtl/n2a_jtag_keyboard.sv'
PINS = {CONTROL: '93136d447b795feb45cd410eda9c24191d2c577949551e1827578d2d8dbba717',
        RESET: '205ede2e19864809f93f10432635971538ade842805cb5b3755dc9daf46f4160',
        ENDPOINT: '729695429d0635c7016a905f5a71f363b3474c86b1514d7c581c9b8796ec29ff'}


def check_rules(text):
    rules = [shlex.split(line) for line in text.splitlines() if line.startswith('lint_off')]
    assert len(rules) == 44 and len({tuple(r) for r in rules}) == 44
    for rule in rules:
        assert len(rule) == 7 and rule[0] == 'lint_off' and rule[1::2] == ['-rule', '-file', '-match']
        kind, path, message = rule[2::2]
        plain = path.removeprefix('*/')
        assert path in (plain, '*/' + plain) and plain in (RESET, ENDPOINT)
        assert not any(char in message for char in '*?')
        if kind == 'TIMESCALEMOD':
            assert message == 'Timescale missing on this module as other modules have it (IEEE 1800-2023 3.14.2.3)'
        else:
            assert kind == 'SYNCASYNCNET' and plain == RESET
            assert re.fullmatch(r"Signal flopped as both synchronous and async: 'n2l_[a-z0-9_]+(?:\.[a-z0-9_]+)*\.u_jtag_keyboard\.u_(?:sys|scan)_reset\.stages_q'", message)
    return rules


class JtagSocLintTests(unittest.TestCase):
    def test_source_bound_rules_and_exact_consumer_boundary(self):
        for path, expected in PINS.items():
            self.assertEqual(hashlib.sha256((ROOT/path).read_bytes()).hexdigest(), expected, path)
        check_rules((ROOT/CONTROL).read_text())
        targets = json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        for name, target in targets.items():
            sources = target['sources']
            if name == 'n2l_asic_core_smoke':
                record = json.loads((ROOT/'src/nand2linux/cfg/asic_core_lint.json').read_text())
                self.assertEqual(target, record['target'])
                self.assertNotIn(CONTROL, sources)
                continue
            self.assertEqual(CONTROL in sources, 'src/nand2linux/rtl/other/n2l_soc.sv' in sources, name)
            if CONTROL in sources:
                self.assertEqual(sources.count(CONTROL), 1)
                self.assertEqual(sources.index(CONTROL), sources.index(ENDPOINT) + 1)

    def test_loader_guard_names_this_companion(self):
        from src.nand2linux.tools.tests import test_loader_lint
        self.assertEqual(test_loader_lint.JTAG_SOC_LINT, CONTROL)

    def test_widened_class_path_net_and_duplicate_are_rejected(self):
        text = (ROOT/CONTROL).read_text()
        for old, new in [('SYNCASYNCNET', 'UNOPTFLAT'), ('stages_q', '*'),
                         (RESET, 'src/common/rtl/*.sv'), ('u_sys_reset', 'u_foreign_reset')]:
            with self.subTest(old=old), self.assertRaises(AssertionError):
                check_rules(text.replace(old, new))
        with self.assertRaises(AssertionError):
            check_rules(text + text.splitlines()[-1] + '\n')


if __name__ == '__main__':
    unittest.main()
