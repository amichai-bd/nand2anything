"""Controller-only G3 registration must not imply full consolidation acceptance."""
import ast
import copy
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[4]
SOURCES = [
    'src/nand2linux/dv/memory/n2l_sdram_g3_lint.v',
    'src/nand2linux/rtl/core/n2l_pkg.sv',
    'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv',
    'src/nand2linux/rtl/ls/n2l_sdram_ctrl.sv',
    'src/nand2linux/dv/memory/n2l_sdram_model.sv',
    'src/nand2linux/dv/memory/n2l_sdram_g3_fixture.sv',
]

def check_target(t):
    assert t['kind'] == 'cocotb' and t['top'] == 'n2l_sdram_g3_fixture'
    assert t['sources'] == SOURCES
    assert t['test_module'] == 'src.nand2linux.dv.memory.test_sdram_g3'
    assert t['testcase'] == 'canonical_sdram_directed'
    assert (t['clock_hz'], t['timeout_seconds'], t['max_cycles'],
            t['default_seed'], t['public_depth']) == (25_000_000, 60, 20_000, 102, 1)
    assert not (set(t) - {'kind', 'description', 'top', 'sources', 'clock_hz',
                         'timeout_seconds', 'test_module', 'testcase',
                         'default_seed', 'max_cycles', 'public_depth'})

class G3RegistryTests(unittest.TestCase):
    def setUp(self):
        self.t = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())['targets']['n2l_sdram_g3_directed']

    def test_exact_target_and_public_testcase(self):
        check_target(self.t)
        for path in SOURCES: self.assertTrue((ROOT / path).is_file())
        module = ast.parse((ROOT / 'src/nand2linux/dv/memory/test_sdram_g3.py').read_text())
        tests = [n.name for n in module.body if isinstance(n, ast.AsyncFunctionDef) and n.decorator_list]
        self.assertEqual(tests, [self.t['testcase']])

    def test_reject_scope_budget_profile_and_waiver_mutations(self):
        for key, value in [('sources', SOURCES + ['src/nand2linux/dv/other/n2l_unit_lint.v']),
                           ('clock_hz', 12_500_000), ('max_cycles', 30_000),
                           ('timeout_seconds', 120), ('default_seed', 85),
                           ('public_depth', 99), ('top', 'n2l_soc'),
                           ('testcase', 'historical_phase'), ('verilator_args', ['-Wno-fatal'])]:
            with self.subTest(key=key):
                changed = copy.deepcopy(self.t)
                changed[key] = value
                with self.assertRaises(AssertionError): check_target(changed)

    def test_g3_coverage_preserves_separate_executed_scopes(self):
        mapping = json.loads((ROOT / 'src/nand2linux/cfg/consolidation_map.json').read_text())
        rows = [r for r in mapping['obligations'] if r['target'] in ('n2l_sdram_phase','n2l_sdram_historical')]
        self.assertEqual({r['target'] for r in rows}, {'n2l_sdram_phase', 'n2l_sdram_historical'})
        for row in rows:
            self.assertEqual(row['status'], 'covered')
            # Accepted history spans controller, board capture and composed MC;
            # a controller-only PASS still cannot stand for these other scopes.
            heads={e['commit'] for e in row['retained_evidence']}
            self.assertTrue({'131e036','38997c1','4eb92dc','b58ace4'} <= {h[:7] for h in heads})
            self.assertIn('not standalone deletion authority', row['dependency_before_deletion'])
            self.assertTrue(any('not current integrated closure' in e['note'] for e in row['retained_evidence']))

if __name__ == '__main__':
    unittest.main()
