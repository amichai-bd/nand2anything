"""Dashboard membership uses runner validation, never runtime guesses."""
from pathlib import Path
import unittest
import tempfile
import json
from unittest.mock import patch
from regression_view import attach
from tools.build.regression import Entry
from catalog import select_rows, row


class MembershipTests(unittest.TestCase):
    def test_failed_membership_keeps_source_ownership_without_qualification(self):
        rows = [row('linux', 'Linux check', 'src/nand2linux/cfg/targets.json'),
                row('tool', 'Tool check', 'tools/check.py'),
                row('shared', 'Shared registry', 'cfg/targets.json')]
        status = {}
        with patch('regression_view.load', side_effect=ValueError('changed recipe needs measurement')):
            notes = attach(Path('.'), rows, status=status)
        self.assertEqual([r['area'] for r in rows], ['linux', 'infra', 'unassigned'])
        self.assertTrue(all(r['level'] == 'not catalogued' and not r['runnable'] for r in rows))
        self.assertFalse(status['available'])
        self.assertIn('changed recipe needs measurement', status['error'])
        self.assertIn(status['error'], notes)
        entry = Entry('linux', 'linux', None, ('python3',), 5)
        with patch('regression_view.load', return_value=([entry], {'entries': []}, {})):
            attach(Path('.'), rows, status=status)
        self.assertEqual(status, dict(available=True, error=None))
        self.assertTrue(rows[0]['runnable'])
        self.assertEqual(rows[0]['level'], 'pending measurement')

    def test_include_symlink_is_rejected_before_loading_target(self):
        from tools.build.build import load_targets
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'targets.json').write_text(json.dumps({'schema_version': 2, 'targets': {'x': {}},
                                                         'project_registries': ['alias.json']}))
            (root / 'real.json').write_text('{}')
            (root / 'alias.json').symlink_to(root / 'real.json')
            def reader(path):
                if path.is_symlink():
                    raise ValueError('symlink rejected')
                return path.read_text()
            with self.assertRaisesRegex(ValueError, 'symlink rejected'):
                load_targets(root / 'targets.json', root, read_source=reader)
    def test_membership_refuses_oversize_source_before_parsing(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'test_large.py'
            path.write_bytes(b'#' * (1024*1024+1))
            def probe(root, **options):
                options['read_source'](path)
                self.fail('oversize input must not reach parsing')
            with patch('regression_view.load', side_effect=probe):
                self.assertIn('unavailable', attach(Path(directory), [row('x', 'x', 'tools/x.py')])[0])

    def test_real_loader_bounds_registry_before_json_parsing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'cfg').mkdir()
            (root / 'cfg/targets.json').write_bytes(b' ' * (1024*1024+1))
            with patch('tools.build.build.json.loads', side_effect=AssertionError('must reject before parse')):
                self.assertIn('unavailable', attach(root, [row('x', 'x', 'tools/x.py')])[0])

    def test_pending_alias_and_physical_stay_distinct(self):
        rows = [row(key, key, 'tools/example.py') for key in ('a', 'alias', 'board')]
        rows[2]['stage'] = 'physical'
        entry = Entry('a', 'common', None, ('python3',), 5)
        with patch('regression_view.load', return_value=([entry], {'entries': []}, {'alias': 'a'})):
            attach(Path('.'), rows)
        self.assertEqual([r['level'] for r in rows],
                         ['pending measurement', 'alias (not scheduled)', 'physical authorization'])
        self.assertEqual([r['id'] for r in select_rows(rows, query='common measurement')], ['a'])

    def test_debt_metadata_is_searchable(self):
        entry = Entry('a', 'linux', 'levelfail', ('python3',), 5,
                      owner='review-crew', failure_issue='#20', optimization_issue='#21')
        rows = [row('a', 'A', 'tools/example.py')]
        with patch('regression_view.load', return_value=([entry], {'entries': []}, {})):
            attach(Path('.'), rows)
        self.assertEqual(len(select_rows(rows, query='linux levelfail #21 review-crew')), 1)
        self.assertEqual(rows[0]['budget_status'], 'whole-level evidence pending')
