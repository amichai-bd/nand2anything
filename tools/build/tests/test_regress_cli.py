"""Executable regression path, tiny fake commands and isolated recording."""
import json
import io
from contextlib import redirect_stdout
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from dataclasses import replace

from tools.build.regress import execute, load, main
from tools.build.regression import Entry, recipe_digest
from tools.build.run_history import History

ROOT = Path(__file__).resolve().parents[3]


class RegressCLITests(unittest.TestCase):
    def test_direct_script_lists_linux_candidates_from_checkout(self):
        env = dict(os.environ)
        env.pop('PYTHONPATH', None)
        completed = subprocess.run(
            [sys.executable, 'tools/build/regress.py', 'list', '--area', 'linux'],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=15,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        entries = json.loads(completed.stdout)['entries']
        self.assertTrue(entries)
        self.assertTrue(all(entry['area'] == 'linux' for entry in entries))

    def test_campaign_is_recorded_before_scheduler_admission(self):
        from tools.build.tests.test_regression import entry
        job = entry('campaign-test')
        def run(*args, **kwargs):
            with History(self.database, readonly=True) as store:
                record = store.db.execute("SELECT * FROM runs WHERE entry='regression-campaign'").fetchone()
                self.assertEqual(record['result'], 'RUNNING')
                self.assertEqual(json.loads(record['metadata'])['members'], ['campaign-test'])
            return dict(returncode=0, outcomes={}, groups=[], elapsed=0.01)
        with mock.patch('tools.build.regress.load', return_value=([job], {}, {})), \
                mock.patch('tools.build.regress.regression.run', side_effect=run), redirect_stdout(io.StringIO()):
            self.assertEqual(main(['run', '--area', 'infra', '--level', 'level0']), 0)
        with History(self.database, readonly=True) as store:
            self.assertEqual(store.completed('regression-campaign')['latest']['result'], 'PASS')

    def test_campaign_recording_failure_prevents_scheduler_admission(self):
        from tools.build.tests.test_regression import entry
        from tools.build.run_history import RecordingError
        with mock.patch('tools.build.regress.load', return_value=([entry('campaign-test')], {}, {})), \
                mock.patch('tools.build.regress.run_history.record_action', side_effect=RecordingError('unavailable')), \
                mock.patch('tools.build.regress.regression.run') as run, redirect_stdout(io.StringIO()):
            self.assertEqual(main(['run', '--area', 'infra', '--level', 'level0']), 75)
        run.assert_not_called()

    def test_list_filters_are_intersections_without_execution(self):
        entries = [Entry('one', 'infra', 'level0', ('x',), 1),
                   Entry('two', 'common', 'level1', ('x',), 1),
                   Entry('pending', 'infra', None, ('x',), 1)]
        for flags, expected in [(['--area', 'infra'], ['one', 'pending']),
                                (['--level', 'all-tests'], ['one', 'two']),
                                (['--area', 'infra', '--level', 'level1'], []),
                                (['--entry', 'pending'], ['pending'])]:
            output = io.StringIO()
            with mock.patch('tools.build.regress.load', return_value=(entries, {'complete': False, 'notes': []}, {})), redirect_stdout(output), mock.patch('tools.build.regress.execute', side_effect=AssertionError('read-only list')):
                self.assertEqual(main(['list', *flags]), 0)
            self.assertEqual([e['id'] for e in json.loads(output.getvalue())['entries']], expected)

    def run_selection(self, flags, env=None):
        """Selection and jobs that reach the scheduler, or the usage exit."""
        from tools.build.tests.test_regression import entry
        entries = [entry('one'), entry('two', area='common', level='level1'),
                   entry('pending', level=None, measurement=None),
                   entry('board', physical=True, level=None, measurement=None)]
        seen = {}
        def run(selected, _execute, **kwargs):
            seen.update(ids=[e.id for e in selected], adapters=kwargs.get('adapters'))
            return dict(returncode=0, outcomes={}, groups=[], elapsed=0.01)
        with mock.patch('tools.build.regress.load', return_value=(entries, {}, {})), \
                mock.patch('tools.build.regress.regression.run', side_effect=run), \
                mock.patch.dict(os.environ, env or {}), redirect_stdout(io.StringIO()), \
                mock.patch('sys.stderr', io.StringIO()):
            if env is None:
                os.environ.pop('N2A_REGRESS_JOBS', None)
            try:
                code = main(['run', *flags])
            except SystemExit as error:
                return error.code, None
        return code, seen

    def test_run_entry_selects_exactly_or_errors(self):
        for flags, expected in [(['--entry', 'one'], ['one']),
                                (['--entry', 'pending'], ['pending']),
                                (['--entry', 'one', '--entry', 'pending'], ['one', 'pending']),
                                (['--entry', 'one', '--level', 'level0'], ['one']),
                                (['--entry', 'one', '--area', 'infra', '--level', 'all-tests'], ['one']),
                                (['--entry', 'one', '--entry', 'two', '--level', 'level0', '--level', 'level1'],
                                 ['one', 'two'])]:
            code, seen = self.run_selection(flags)
            self.assertEqual((code, seen['ids']), (0, expected), flags)
        for flags in (['--entry', 'one', '--level', 'level1'],
                      ['--entry', 'one', '--area', 'common'],
                      ['--entry', 'two', '--area', 'infra', '--level', 'level1'],
                      ['--entry', 'pending', '--level', 'level0'],
                      ['--entry', 'missing'],
                      ['--entry', 'board']):
            self.assertEqual(self.run_selection(flags), (2, None), flags)

    def test_jobs_bound_reaches_scheduler_from_flag_or_environment(self):
        self.assertEqual(self.run_selection(['--level', 'level0'])[1]['adapters'], 4)
        self.assertEqual(self.run_selection(['--level', 'level0', '--jobs', '1'])[1]['adapters'], 1)
        self.assertEqual(self.run_selection(['--level', 'level0'], {'N2A_REGRESS_JOBS': '2'})[1]['adapters'], 2)
        self.assertEqual(self.run_selection(['--level', 'level0', '--jobs', '3'],
                                            {'N2A_REGRESS_JOBS': '2'})[1]['adapters'], 3)
        for flags, env in [(['--jobs', '0'], None), (['--jobs', '5'], None),
                           ([], {'N2A_REGRESS_JOBS': 'many'}), ([], {'N2A_REGRESS_JOBS': '9'})]:
            self.assertEqual(self.run_selection(['--level', 'level0', *flags], env), (2, None), (flags, env))
        with mock.patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit):
            main(['list', '--jobs', '1'])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(dir=ROOT / "workdir")
        self.addCleanup(temporary.cleanup)
        self.out = Path(temporary.name)
        self.database = self.out / "history.sqlite3"
        patch = mock.patch.dict(os.environ, {"N2A_RUN_DB": str(self.database)})
        patch.start()
        self.addCleanup(patch.stop)

    def job(self, name, code, *, timeout=2):
        return Entry(name, "infra", None, (sys.executable, "-c", code), timeout)

    def test_python_adapter_recording_failure_is_incomplete(self):
        outcome = execute(ROOT, self.out, self.job('python:adapter', 'raise SystemExit(75)'), lambda: False)
        self.assertEqual(outcome.result, 'RECORDING_ERROR')
        self.assertTrue(outcome.metrics['recording_failed'])
        self.assertEqual(outcome.metrics['returncode'], 75)
        self.assertEqual(outcome.metrics['leftover_owned'], {})
        with History(self.database, readonly=True) as db:
            self.assertEqual(db.completed('regression:python:adapter')['latest']['result'], 'INCOMPLETE')

    def test_declared_tool_default_reaches_child(self):
        job = replace(self.job('fake:tool-default',
                      "import os,sys;assert os.environ['N2A_FAKE_TOOL']==sys.executable"),
                      tools={'N2A_FAKE_TOOL': sys.executable})
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('N2A_FAKE_TOOL', None)
            outcome = execute(ROOT, self.out, job, lambda: False)
        self.assertEqual(outcome.result, 'PASS')

    def test_declared_bare_tool_becomes_executable_path(self):
        job = replace(self.job('fake:bare-tool',
                      "import os;assert os.path.isabs(os.environ['N2A_FAKE_TOOL']);assert os.access(os.environ['N2A_FAKE_TOOL'],os.X_OK)"),
                      tools={'N2A_FAKE_TOOL': 'sh'})
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop('N2A_FAKE_TOOL', None)
            outcome = execute(ROOT, self.out, job, lambda: False)
        self.assertEqual(outcome.result, 'PASS')

    def test_repository_alias_resolves_without_duplicate_run(self):
        entries, snapshot, aliases = load(ROOT)
        self.assertFalse(snapshot["complete"])
        ids = {e.id for e in entries}
        self.assertNotIn("registry:n2d_rv32_regfile:test", ids)
        self.assertIn("registry:common_rv32_regfile:test", ids)
        self.assertEqual(aliases["registry:n2d_rv32_regfile:test"], "registry:common_rv32_regfile:test")
        fingerprints = {item['id']: item['configuration_sha256'] for item in snapshot['entries']}
        for entry in entries:
            self.assertEqual(entry.configuration_sha256, fingerprints[entry.id])

    def test_registry_seed_drift_changes_recipe_with_identical_argv(self):
        before, _, _ = load(ROOT)
        registry = ROOT / 'src/nand2tetris/cfg/targets.json'
        data = json.loads(registry.read_text())
        data['targets']['hack_cpu_step']['default_seed'] += 1
        with self.assertRaisesRegex(ValueError, 'qualifying clean measurement required'):
            load(ROOT, read_source=lambda path:
                 json.dumps(data) if path == registry else path.read_text())
        # Inspect the changed recipe as an unclassified candidate after proving
        # the published old measurement cannot silently authorize the new seed.
        config = json.loads((ROOT / 'cfg/regression.json').read_text())
        config['entries']['registry:hack_cpu_step:test']['level'] = None
        after, _, _ = load(ROOT, read_source=lambda path:
                           json.dumps(data) if path == registry else
                           json.dumps(config) if path == ROOT / 'cfg/regression.json' else path.read_text())
        old = next(e for e in before if e.id == 'registry:hack_cpu_step:test')
        new = next(e for e in after if e.id == old.id)
        self.assertEqual(old.argv, new.argv)
        self.assertNotEqual(recipe_digest(old), recipe_digest(new))

    def test_cocotb_cannot_underdeclare_fixed_compile_workers(self):
        config = json.loads((ROOT / 'cfg/regression.json').read_text())
        config['entries']['registry:common_sync_ram:test'] = {'workers': 1}
        def read(path):
            return json.dumps(config) if path == ROOT / 'cfg/regression.json' else path.read_text()
        with self.assertRaisesRegex(ValueError, 'at least two compiler workers'):
            load(ROOT, read_source=read)

    def test_real_tiny_worker_and_database_result(self):
        outcome = execute(ROOT, self.out, self.job("fake:a", "print('ok')"), lambda: False)
        self.assertEqual(outcome.result, "PASS")
        self.assertTrue(outcome.metrics['identity_stability']['unchanged'])
        with History(self.database, readonly=True) as db:
            recorded = db.completed("regression:fake:a")["latest"]
            self.assertEqual(recorded['result'], "PASS")
        receipt = json.loads((ROOT / 'workdir/run-history' / (recorded['id'] + '.json')).read_text())
        self.assertEqual(receipt['metadata']['post_run_identity_check'], outcome.metrics['identity_stability'])
        self.assertEqual(receipt['metadata']['preparation_inclusive_seconds'], outcome.elapsed)

    def test_changed_identity_prevents_stability_claim_without_hiding_tool_result(self):
        snapshots = [dict(snapshot_sha256='a'*64, clean_checkout=True),
                     dict(snapshot_sha256='b'*64, clean_checkout=False)]
        with mock.patch('tools.build.regress.execution_identity.snapshot', side_effect=snapshots):
            outcome = execute(ROOT, self.out, self.job('fake:changed', 'pass'), lambda: False)
        self.assertEqual(outcome.result, 'PASS')
        self.assertFalse(outcome.metrics['identity_stability']['unchanged'])
        self.assertFalse(outcome.metrics['identity_stability']['clean_after'])

    def test_timeout_cleans_before_adapter_returns(self):
        # Exercise a launched worker, not an incidental timeout in the real
        # Git/tool identity scan (which has its own pre-launch deadline test).
        identity = dict(snapshot_sha256='a'*64, clean_checkout=True)
        with mock.patch('tools.build.regress.execution_identity.snapshot', return_value=identity):
            outcome = execute(ROOT, self.out, self.job("fake:timeout", "import time;time.sleep(20)", timeout=1), lambda: False)
        self.assertEqual(outcome.result, "TIMEOUT")
        self.assertGreater(outcome.metrics['owned_recorded'], 0)
        self.assertEqual(outcome.metrics["leftover_owned"], {})

    def test_compiler_cache_bypass_overrides_inherited_settings(self):
        code = "import os; assert os.environ['CCACHE_DISABLE'] == '1'; assert os.environ['SCCACHE_DISABLE'] == '1'"
        with mock.patch.dict(os.environ, {'CCACHE_DISABLE': '0', 'SCCACHE_DISABLE': '0'}):
            outcome = execute(ROOT, self.out, self.job('fake:cache', code), lambda: False)
        self.assertEqual(outcome.result, 'PASS')

    def test_zero_test_unittest_command_is_incomplete(self):
        outcome = execute(ROOT, self.out, self.job("python:empty", "print('Ran 0 tests in 0.001s\\n\\nOK')"), lambda: False)
        self.assertEqual(outcome.result, "SKIPPED")
        with History(self.database, readonly=True) as db:
            self.assertEqual(db.completed("regression:python:empty")["latest"]["result"], "SKIPPED")

    def test_missing_tool_is_recorded_skip(self):
        entry = Entry("fake:missing", "infra", None, ("not-a-real-tool-n2a",), 1)
        outcome = execute(ROOT, self.out, entry, lambda: False)
        self.assertEqual(outcome.result, "SKIPPED")
        self.assertIn("missing tools", outcome.detail)

    def test_declared_tool_environment_overrides_default_before_launch(self):
        entry = replace(self.job('check:tool-input', 'raise AssertionError("must not launch")'),
                        tools={'ISSUE19_TEST_TOOL': sys.executable})
        with mock.patch.dict(os.environ, {'ISSUE19_TEST_TOOL': 'absent-issue19-tool'}):
            outcome = execute(ROOT, self.out, entry, lambda: False)
        self.assertEqual(outcome.result, 'SKIPPED')
        self.assertIn('absent-issue19-tool', outcome.detail)

    def test_standalone_output_and_required_artifact(self):
        code = "import pathlib,sys; p=pathlib.Path(sys.argv[1]);p.mkdir();(p/'result.bin').write_bytes(b'OK')"
        entry = replace(self.job('check:output', code),
                        argv=(sys.executable, '-c', code, '{output}'), artifacts=('result.bin',))
        outcome = execute(ROOT, self.out, entry, lambda: False)
        self.assertEqual(outcome.result, 'PASS')
        self.assertEqual(outcome.metrics['artifacts']['result.bin']['size'], 2)
        missing = replace(self.job('check:no-output', 'pass'), artifacts=('result.bin',))
        self.assertEqual(execute(ROOT, self.out, missing, lambda: False).result, 'FAIL')

    def test_missing_declared_input_skips_before_launch(self):
        entry = replace(self.job('check:missing-input', 'raise AssertionError("must not launch")'),
                        inputs=('workdir/definitely-absent-issue19-input',))
        outcome = execute(ROOT, self.out, entry, lambda: False)
        self.assertEqual(outcome.result, 'SKIPPED')
        self.assertIn('definitely-absent', outcome.detail)

    def test_standalone_stage_preserves_pass_and_skip(self):
        for suffix, inputs, expected in [('ok', (), 'PASS'), ('absent', ('workdir/absent-stage-input',), 'SKIPPED')]:
            entry = replace(self.job('check:stage-' + suffix, 'pass'), inputs=inputs, stage='build')
            outcome = execute(ROOT, self.out, entry, lambda: False)
            self.assertEqual(outcome.result, expected)
            with History(self.database, readonly=True) as db:
                rid = db.completed('regression:' + entry.id)['latest']['id']
                steps = db.db.execute('SELECT name,result,duration FROM steps WHERE run_id=?', (rid,)).fetchall()
                self.assertEqual(len(steps), 1)
                self.assertEqual(tuple(steps[0])[:2], ('build', expected))
                self.assertGreaterEqual(steps[0]['duration'], 0)

    def test_symlink_input_is_not_hashed_or_consumed(self):
        link = self.out / 'linked-input'
        link.symlink_to(ROOT / 'cfg/regression.json')
        entry = replace(self.job('check:linked-input', 'raise AssertionError("must not launch")'),
                        inputs=(link.relative_to(ROOT).as_posix(),))
        self.assertEqual(execute(ROOT, self.out, entry, lambda: False).result, 'SKIPPED')

    def test_malformed_worker_result_reports_unverified_cleanup(self):
        original = Path.read_text
        def read(path, *args, **kwargs):
            return '{broken' if path.name == 'result.json' else original(path, *args, **kwargs)
        with mock.patch.object(Path, 'read_text', read):
            outcome = execute(ROOT, self.out, self.job('fake:broken', 'pass'), lambda: False)
        self.assertEqual(outcome.result, 'FAIL')
        self.assertTrue(outcome.metrics['leftover_owned'])

    def test_builder_recording_error_stops_admission(self):
        # The registry adapter inserts its workdir before argv[3]; this fake
        # script accepts those arguments and returns the reserved builder code.
        script = self.out / 'fake_builder.py'
        script.write_text('raise SystemExit(75)\n')
        entry = Entry('registry:fake:test', 'infra', None,
                      (sys.executable, '-B', str(script)), 2)
        with mock.patch.dict(os.environ, {'VERILATOR': sys.executable}):
            outcome = execute(ROOT, self.out, entry, lambda: False)
        self.assertEqual(outcome.result, 'RECORDING_ERROR')
        self.assertEqual(outcome.metrics['returncode'], 75)
        with History(self.database, readonly=True) as db:
            self.assertEqual(db.completed('regression:registry:fake:test')['latest']['result'], 'INCOMPLETE')

    def test_missing_worker_returncode_is_unverified_cleanup(self):
        original = Path.read_text
        def read(path, *args, **kwargs):
            value = original(path, *args, **kwargs)
            if path.name == 'result.json':
                data = json.loads(value)
                data.pop('returncode')
                return json.dumps(data)
            return value
        with mock.patch.object(Path, 'read_text', read):
            outcome = execute(ROOT, self.out, self.job('fake:missing-status', 'raise SystemExit(1)'), lambda: False)
        self.assertEqual(outcome.result, 'FAIL')
        self.assertTrue(outcome.metrics['leftover_owned'])


if __name__ == "__main__":
    unittest.main()
