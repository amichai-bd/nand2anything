"""Positive and adverse checks for profile-safe mechanical relocation."""
import copy
import importlib.util
import json
import re
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location('rtl_mapping', Path(__file__).parents[1]/'rtl_mapping.py')
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)


class MappingTests(unittest.TestCase):
    def setUp(self):
        self.mapping = json.loads(M.MAP.read_text())

    def test_all_sources_match_at_migrated_commit(self):
        result = M.validate()
        self.assertEqual(result['status'], 'PASS_MECHANICAL_TOKENS')
        self.assertEqual(result['migrated'], M.MIGRATED_COMMIT)

    def test_current_tree_is_not_the_subject(self):
        self.assertFalse((M.ROOT/self.mapping['files'][1]['new']).exists())
        with self.assertRaisesRegex(ValueError, 'missing or unmapped'):
            M.validate(commit='HEAD')

    def test_duplicate_destination_rejected(self):
        self.mapping['files'][1]['new'] = self.mapping['files'][0]['new']
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            M.validate_map(self.mapping)

    def test_nested_and_unprefixed_rejected(self):
        for name in ('src/nand2linux/rtl/core/n2l_cpu.sv', 'src/nand2linux/rtl/cpu.sv'):
            m = copy.deepcopy(self.mapping)
            m['files'][0]['new'] = name
            with self.assertRaisesRegex(ValueError, 'flat/prefixed'):
                M.validate_map(m)

    def test_cached_profile_substitution_rejected(self):
        self.mapping['files'][0]['new'] = 'src/nand2linux/rtl/n2l_wrong.sv'
        with self.assertRaisesRegex(ValueError, 'cached identity'):
            M.validate_map(self.mapping)

    def test_literal_and_reset_changes_rejected(self):
        for after in ('q <= 2;', 'q = 1;', 'if (en) q <= 1;'):
            with self.assertRaisesRegex(ValueError, 'non-mechanical'):
                M.compare('q <= 1;', after, self.mapping, 'retained')

    def test_nba_expansion_preserves_priority_and_old_state(self):
        before = "always_ff @(posedge clk) if (rst) q <= 0; else if (en) q <= d; r <= q;"
        after = "always_ff @(posedge clk) if (rst) `N2A_NBA(q, 0); else if (en) `N2A_NBA(q, d); `N2A_NBA(r, q);"
        M.compare(before, after, self.mapping, 'retained')
        with self.assertRaisesRegex(ValueError, 'non-mechanical'):
            M.compare(before, after.replace('r, q', 'r, d'), self.mapping, 'retained')
        M.compare('q <= {a,b};', '`N2A_NBA(q, ({a,b}));', self.mapping, 'retained')

    def test_nba_bad_arguments_rejected(self):
        for source in ('`N2A_NBA(q);', '`N2A_NBA(q, a, b);'):
            with self.assertRaises(ValueError):
                M.expand_nba(source)

    def test_legacy_adapter_must_preserve_arguments(self):
        row = next(r for r in self.mapping['files'] if r['new'].endswith('/n2l_cached_macros.svh'))
        before = M.historical_bytes(row['old']).decode()
        after = M.show(M.MIGRATED_COMMIT, row['new']).decode()
        M.compare_legacy_header(before, after)
        with self.assertRaisesRegex(ValueError, 'non-thin'):
            M.compare_legacy_header(before, after.replace('`N2A_COMPAT_DFF(Q, D, CLK)', '`N2A_COMPAT_DFF(D, Q, CLK)'))
        with self.assertRaisesRegex(ValueError, 'changed compatible'):
            M.compare_legacy_header(before.replace('$error(', '$fatal('), after)

    def test_legacy_names_are_derived_from_the_pinned_headers(self):
        row = next(r for r in self.mapping['files'] if r['new'].endswith('/n2l_cached_macros.svh'))
        after = M.show(M.MIGRATED_COMMIT, row['new']).decode()
        aliases = M.legacy_alias_table(after)
        self.assertEqual(len(aliases), 12)
        self.assertTrue(all(v.startswith('N2A_COMPAT_') for v in aliases.values()))
        synthesis, switch = M.guard_names(M.ROOT, M.MIGRATED_COMMIT)
        self.assertEqual(synthesis, 'SYNTHESIS')
        self.assertNotEqual(switch, 'SYNTHESIS')
        self.assertIn('`ifndef ' + switch, M.show(M.MIGRATED_COMMIT, 'src/common/rtl/assertion_macros.vh').decode())
        # Fail closed: a dropped adapter, a non-call body, or a mismatched formal list.
        first = next(k for k in aliases)
        for broken in (re.sub(r'`define ' + first + r'\([^\n]*\n', '', after),
                       after.replace('`' + aliases[first] + '(', 'N2A_X(', 1),
                       after.replace('(Q, D, CLK) `N2A_COMPAT_DFF(Q, D, CLK)', '(Q, D, CLK) `N2A_COMPAT_DFF(D, Q, CLK)')):
            with self.subTest(), self.assertRaises(ValueError):
                M.legacy_alias_table(broken)
        with self.assertRaisesRegex(ValueError, 'guard names'):
            M.guard_names(M.ROOT, self.mapping['base_commit'])

    def test_comments_and_identifier_strings(self):
        M.compare('// rv_cpu notice\nrv_cpu u(); $display("rv_cpu");',
                  '// rv_cpu notice\nn2l_cached_cpu u(); $display("rv_cpu");', self.mapping, 'cached')
        with self.assertRaisesRegex(ValueError, 'non-mechanical'):
            M.compare('$display("rv_cpu");', '$display("n2l_cached_cpu");', self.mapping, 'cached')


if __name__ == '__main__':
    unittest.main()
