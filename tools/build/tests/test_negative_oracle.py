"""A negative test passes only its exact RTL witness after successful compile."""
import unittest
from pathlib import Path
import json
import re
from tools.build.build import load_targets
from tools.build.negative_oracle import accepts, witnesses


class NegativeOracleTests(unittest.TestCase):
    rule = dict(file='ram.sv', hierarchy='fixture.dut.g_bad', message='depth is invalid')
    line = '[0] %Fatal: ram.sv:19: Assertion failed in TOP.fixture.dut.g_bad: depth is invalid'

    def check(self, text, **changes):
        args = dict(compile_passed=True, test_failed=True, returncode=1, builder_failed=True, supervision_ok=True)
        args.update(changes)
        return accepts(text, self.rule, **args)

    def test_exact_witness(self):
        self.assertTrue(self.check(self.line))
        self.assertTrue(self.check(self.line.replace(':19:', ':20:')))
        self.assertTrue(self.check(self.line+'\n%Error: ram.sv:19: Verilog $stop'))
        for extra in ('%Warning: unrelated', '%Error: other.sv:19: Verilog $stop',
                      '%Error: ram.sv:20: Verilog $stop', '%Error: unrelated'):
            self.assertFalse(self.check(self.line+'\n'+extra))

    def test_other_failures_never_count(self):
        for text in (self.line+'\n%Fatal malformed', self.line+'\n'+self.line,
                     self.line.replace('depth is invalid', 'fallback did not fire'),
                     self.line.replace('fixture.dut', 'fixture_evil.dut'),
                     self.line.replace('ram.sv', 'other.sv'), 'compile error'):
            self.assertFalse(self.check(text))
        for args in (dict(compile_passed=False), dict(test_failed=False), dict(returncode=0),
                     dict(returncode=75), dict(returncode=124), dict(timed_out=True), dict(leftovers=True),
                     dict(builder_failed=False), dict(supervision_ok=False)):
            self.assertFalse(self.check(self.line, **args))

    def test_alternatives_still_require_exactly_one_fatal(self):
        second = dict(self.rule, hierarchy='fixture.dut.inner.g_bad')
        rule = {'any_of': [self.rule, second]}
        args = dict(compile_passed=True, test_failed=True, returncode=1,
                    builder_failed=True, supervision_ok=True)
        inner = self.line.replace('fixture.dut.g_bad', second['hierarchy'])
        for text in (self.line, inner):
            self.assertTrue(accepts(text, rule, **args))
        for text in (self.line+'\n'+inner, inner+'\n%Fatal malformed',
                     inner.replace('depth is invalid', 'unexpected failure')):
            self.assertFalse(accepts(text, rule, **args))
        for bad in ({'any_of': []}, {'any_of': [self.rule, self.rule]},
                    {'any_of': [None]}, {'any_of': self.rule},
                    {'any_of': [self.rule], 'message': 'wildcard'}):
            with self.subTest(rule=bad), self.assertRaises(ValueError):
                witnesses(bad)

    def test_configured_witnesses_bind_to_declared_rtl_and_fixture(self):
        root = Path(__file__).resolve().parents[3]
        targets = load_targets(root / 'cfg/targets.json', root)
        entries = json.loads((root / 'cfg/regression.json').read_text())['entries']
        canonical = json.loads((root / 'src/common/dv/memory/negative_oracles.json').read_text())
        for key, config in entries.items():
            rule = config.get('expected_fatal')
            if rule is None:
                continue
            if key in ('registry:n2m_dual_port_ram_dual_collision_fail:test',
                       'registry:n2m_partial_read_write_fail:test'):
                target = targets[key.split(':')[1]]
                labels = (['g_dual_clock_b.dual_clock_collision_a', 'g_dual_clock_b.dual_clock_collision_b']
                          if 'dual_collision' in key else ['a_read_write_all_lanes'])
                self.assertEqual(witnesses(rule), [dict(file='n2m_dual_port_ram.sv',
                    hierarchy=target.top+'.dut.'+label, message='N2A assertion failed') for label in labels])
                source = next(root / path for path in target.sources if Path(path).name == 'n2m_dual_port_ram.sv')
                for label in labels:
                    self.assertIn('`N2A_ASSERT('+label.split('.')[-1]+',', source.read_text())
                continue
            if 'any_of' in rule:
                target = targets[key.split(':')[1]]
                self.assertEqual(witnesses(rule), [dict(file=item['rtl'], hierarchy=item['scope'],
                                                       message=item['message'])
                                                  for item in canonical[target.name]['any_of']])
                for item in witnesses(rule):
                    source = next(root / path for path in target.sources if Path(path).name == item['file'])
                    self.assertIn('"'+item['message']+'"', source.read_text())
                    self.assertIn('`N2A_ASSERT_PARAM('+item['hierarchy'].split('.')[-1]+',', source.read_text())
                continue
            with self.subTest(entry=key):
                target = targets[key.split(':')[1]]
                sources = [root / path for path in target.sources if Path(path).name == rule['file']]
                self.assertEqual(len(sources), 1)
                text = sources[0].read_text()
                if target.name == 'common_assertion_fail':
                    self.assertEqual(rule, dict(file='n2a_macros_fixture.sv',
                                               hierarchy=target.top+'.p_forbidden', message='N2A assertion failed'))
                    self.assertIn('`N2A_ASSERT_NEVER(p_forbidden,', text)
                    self.assertIn('"'+rule['message']+'"', (root / 'src/common/rtl/assertion_macros.vh').read_text())
                    continue
                if rule['message'] == 'N2A assertion failed':
                    # A project RTL assertion through a common macro: the message
                    # text lives in the macro header, the label in the RTL file.
                    hierarchy = rule['hierarchy'].split('.')
                    self.assertEqual(hierarchy[0], target.top)
                    self.assertTrue(any('`'+macro+'('+hierarchy[-1]+',' in text
                                        for macro in ('N2A_ASSERT', 'N2A_ASSERT_NEVER')))
                    self.assertIn('"'+rule['message']+'"', (root / 'src/common/rtl/assertion_macros.vh').read_text())
                    continue
                self.assertIn('"'+rule['message']+'"', text)
                if target.name == 'n2m_sdram_refresh_fail':
                    # The timing model reports a direct fatal at its instance,
                    # rather than a named parameter assertion inside the DUT.
                    self.assertEqual(rule, dict(file='n2m_sdram_model.sv',
                                               hierarchy=target.top+'.u_sdram',
                                               message='n2m_sdram_model: refresh interval exceeded'))
                    self.assertIn('$fatal(1, "'+rule['message']+'")', text)
                    fixture = next(root / path for path in target.sources if Path(path).stem == target.top)
                    self.assertRegex(fixture.read_text(),
                                     r'n2m_sdram_model\s*#\([^;]*\)\s+u_sdram\s*\(')
                    continue
                if target.name in ('common_clocked_assertion_fail', 'common_sim_init', 'common_rom_missing_plusarg'):
                    scope = target.top + ('.dut.g_init_plusarg' if target.name == 'common_rom_missing_plusarg' else '')
                    self.assertEqual(rule['hierarchy'], scope)
                    macro = 'N2A_ASSERT_CLOCKED_FATAL' if target.name == 'common_clocked_assertion_fail' else 'N2A_MEM_INIT_PLUSARG'
                    self.assertIn('`'+macro+'(', text)
                    continue
                hierarchy = rule['hierarchy'].split('.')
                self.assertEqual(hierarchy[:2], [target.top, 'dut'])
                if rule['file'] == 'n2a_altsyncram_port_stub.sv':
                    witness = canonical[target.name]['any_of']
                    self.assertEqual(witness, [dict(rtl=rule['file'], scope=rule['hierarchy'], message=rule['message'])])
                    uncommented = re.sub(r'/\*.*?\*/|//[^\n]*', '', text, flags=re.S)
                    self.assertRegex(uncommented, r'begin\s*:\s*' + re.escape(hierarchy[-1])
                                     + r'\s+initial\s+\$fatal\(1,\s*"' + re.escape(rule['message']) + r'"\);')
                else:
                    self.assertIn('`N2A_ASSERT_PARAM('+hierarchy[-1]+',', text)
                fixture = next(root / path for path in target.sources if Path(path).stem == target.top)
                self.assertRegex(fixture.read_text(), r'\)\s+dut\s*\(')
                if rule['file'] == 'n2a_altsyncram_port_stub.sv':
                    fatal = f"%Fatal: {rule['file']}:1: Assertion failed in {rule['hierarchy']}: {rule['message']}"
                    kwargs = dict(compile_passed=True, test_failed=True, returncode=1, builder_failed=True, supervision_ok=True)
                    self.assertTrue(accepts(fatal, rule, **kwargs))
                    fallbacks = re.findall(r'\$fatal\(1,\s*"([^"]+)"', fixture.read_text())
                    self.assertEqual(len(fallbacks), 1)
                    self.assertIn(canonical[target.name]['forbid'], fallbacks[0])
                    self.assertFalse(accepts(fatal.replace(rule['message'], fallbacks[0]), rule, **kwargs))
