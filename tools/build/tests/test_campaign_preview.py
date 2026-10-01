"""Preview is passive, exact-command-bound and faithful to level ownership."""
from dataclasses import replace
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools.build import campaign_client, regress, regression


class PreviewTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.entry = regression.Entry('check:one', 'infra', None,
                                      ('python3', 'tools/test.py', '{output}'), 10)

    def plan(self, entries, **kwargs):
        discovered = dict(entries=[dict(id=e.id, kind='check', stages=['test']) for e in entries])
        with patch.object(regress, 'load', return_value=(entries, discovered, {})), \
             patch.object(campaign_client.run_history, 'revision', return_value='a'*40), \
             patch.object(campaign_client.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, stdout=b'')), \
             patch.object(campaign_client.execution_identity, 'digest', return_value='b'*64):
            return campaign_client.preview(self.root, python=sys.executable, **kwargs)

    def test_passive_exact_output_and_stable_repreview(self):
        before = list(self.root.iterdir())
        first = self.plan([self.entry], entry_ids=[self.entry.id])
        second = self.plan([self.entry], entry_ids=[self.entry.id], campaign_id=first['campaign_id'])
        self.assertEqual(first['id'], second['id'])
        self.assertEqual(first['jobs'][0]['argv'], regress.effective_argv(
            self.entry, first['jobs'][0]['output'], sys.executable))
        self.assertNotIn('{output}', first['jobs'][0]['argv'])
        self.assertIn(first['campaign_id'], first['jobs'][0]['argv'][-1])
        self.assertEqual(list(self.root.iterdir()), before)

    def test_new_preview_output_changes_but_selection_digest_stable(self):
        first = self.plan([self.entry], entry_ids=[self.entry.id])
        second = self.plan([self.entry], entry_ids=[self.entry.id])
        self.assertNotEqual(first['campaign_id'], second['campaign_id'])
        self.assertEqual(first['selection_digest'], second['selection_digest'])

    def test_reapproval_rejects_other_campaign_before_recheck_or_mutation(self):
        first = self.plan([self.entry], entry_ids=[self.entry.id])
        second = self.plan([self.entry], entry_ids=[self.entry.id])
        with patch.object(campaign_client, '_repreview') as recheck, \
             patch.object(campaign_client.campaign_store, 'Store') as store:
            with self.assertRaisesRegex(ValueError, 'different campaign'):
                campaign_client.approve(self.root, second['campaign_id'], first)
            recheck.assert_not_called()
            store.assert_not_called()

    def test_registry_workdir_expansion_shared(self):
        entry = replace(self.entry, id='registry:sample:test',
                        argv=('python3', '-B', 'tools/build/build.py', 'test', 'sample'))
        plan = self.plan([entry], entry_ids=[entry.id])
        argv = plan['jobs'][0]['argv']
        self.assertEqual(argv, regress.effective_argv(entry, plan['jobs'][0]['output'], sys.executable))
        # The shared expansion preserves the existing builder option ordering.
        self.assertIn('--workdir', argv)

    def test_environment_is_explicit_sanitized_and_digest_bound(self):
        env = dict(PATH=os.defpath, CXX='g++', UNRELATED_SECRET='never retain')
        first = self.plan([self.entry], entry_ids=[self.entry.id], environment=env)
        second = self.plan([self.entry], entry_ids=[self.entry.id], environment=env | {'CXX': 'clang++'},
                           campaign_id=first['campaign_id'])
        self.assertNotIn('UNRELATED_SECRET', first['environment'])
        self.assertEqual(first['environment']['CXX'], 'g++')
        self.assertNotEqual(first['id'], second['id'])

    def test_explicit_dependencies_expand_but_levels_do_not_promote(self):
        dep = replace(self.entry, id='check:dep')
        dependent = replace(self.entry, dependencies=('check:dep',))
        explicit = self.plan([dep, dependent], entry_ids=[dependent.id])
        self.assertEqual({j['id'] for j in explicit['jobs']}, {'check:dep', 'check:one'})
        measurement = dict(entry=dependent.id, recipe_sha256=regression.recipe_digest(dependent),
                           run_id='record', profile='known', cache='clean', elapsed=1, result='PASS')
        dependent = replace(dependent, level='level0', measurement=measurement)
        group = self.plan([dep, dependent], areas=['infra'], levels=['level0'])
        self.assertEqual([j['id'] for j in group['jobs']], ['check:one'])
        self.assertEqual(group['jobs'][0]['dependencies'], ['check:dep'])


if __name__ == '__main__':
    unittest.main()
