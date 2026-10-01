"""Legacy CLI adapter uses mandatory recording and existing owned workers."""
import os
from pathlib import Path
import tempfile
import signal
import time
import unittest
from unittest.mock import patch
from tools.build.python_run import run
from tools.build.run_history import History

ROOT = Path(__file__).resolve().parents[3]


class PythonRunTests(unittest.TestCase):
    def test_setup_deadline_and_cancellation_prevent_worker_launch(self):
        from tools.build import execution_identity
        original = execution_identity.snapshot
        for cancel in (False, True):
            with self.subTest(cancel=cancel), tempfile.TemporaryDirectory(dir=ROOT / 'workdir') as directory:
                def delayed(*args, **kwargs):
                    result = original(*args, **kwargs)
                    if cancel:
                        os.kill(os.getpid(), signal.SIGTERM)
                    else:
                        time.sleep(0.15)
                    return result
                with patch.dict(os.environ, {'N2A_RUN_DB': str(Path(directory) / 'history.sqlite3')}), patch.object(execution_identity, 'snapshot', side_effect=delayed):
                    code, summary = run(ROOT, [dict(start='tools/build/tests', pattern='test_rom_image.py')],
                                        cap_each=10, cap_total=10 if cancel else 0.1)
                self.assertEqual(code, 130 if cancel else 124)
                self.assertEqual(list(summary.parent.rglob('worker.log')), [])

    def test_actual_module_records_step_and_no_legacy_json(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'workdir') as directory:
            db = Path(directory) / 'history.sqlite3'
            with patch.dict(os.environ, {'N2A_RUN_DB': str(db)}):
                code, summary = run(ROOT, [dict(start='tools/build/tests', pattern='test_rom_image.py')], cap_each=10)
            self.assertEqual(code, 0)
            self.assertTrue(summary.is_file())
            with History(db, readonly=True) as store:
                row = store.completed('regression:python:tools/build/tests/test_rom_image.py')['latest']
                self.assertEqual(row['result'], 'PASS')
                self.assertEqual(store.db.execute('SELECT name,result FROM steps WHERE run_id=?', (row['id'],)).fetchone()[:], ('test', 'PASS'))

    def test_invalid_plans_and_bounds_do_not_execute(self):
        for plan, cap in [([], 1), ([dict(start='../outside', pattern='test_x.py')], 1),
                          ([dict(start='tools', pattern='test_*.py')], 1),
                          ([dict(start='tools', pattern='test_x.py')], float('nan'))]:
            with self.assertRaises(ValueError):
                run(ROOT, plan, cap_each=cap)

    def test_unavailable_database_prevents_launch(self):
        with tempfile.TemporaryDirectory(dir=ROOT / 'workdir') as directory:
            with patch.dict(os.environ, {'N2A_RUN_DB': directory}):
                code, summary = run(ROOT, [dict(start='tools/build/tests', pattern='test_rom_image.py')], cap_each=10)
            self.assertEqual(code, 75)
            self.assertEqual(list(summary.parent.rglob('tool.log')), [])
            self.assertEqual(list(summary.parent.rglob('result.json')), [])
