"""Real tiny subprocess trees exercise timeout/cancellation cleanup, not HDL."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

WORKER = Path(__file__).resolve().parents[1] / "process_worker.py"


class ProcessWorkerTests(unittest.TestCase):
    def launch(self, code, timeout=2, cancel=False, monitor_fault=False, deadline=None):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        out = root / "workdir/job"
        out.mkdir(parents=True)
        job = out / "job.json"
        job.write_text(json.dumps(dict(argv=[sys.executable, "-c", code], cwd=str(root), timeout=timeout, deadline=deadline)))
        command = [sys.executable, "-B", str(WORKER), str(job)]
        if monitor_fault:
            injected = (
                "import sys; from unittest.mock import patch; "
                f"sys.path.insert(0, {str(WORKER.parent)!r}); import process_worker as w; "
                "original=w.time.sleep; calls=[0]; "
                "exec('def once(seconds):\\n calls[0]+=1\\n if calls[0]==1: raise RuntimeError(\"monitor fault\")\\n original(seconds)'); "
                "sys.argv=['worker',sys.argv[1]]; "
                "exec('with patch.object(w.time, \"sleep\", once):\\n raise SystemExit(w.main())')"
            )
            command = [sys.executable, "-B", "-c", injected, str(job)]
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            if cancel:
                deadline = time.monotonic()+2
                while not (out / "tool.log").exists() and time.monotonic() < deadline:
                    time.sleep(0.01)
                process.send_signal(signal.SIGTERM)
            stdout, stderr = process.communicate(timeout=5)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        self.assertEqual(stderr, b"", (stdout, stderr))
        result = json.loads((out / "result.json").read_text())
        self.assertEqual(result["leftover_owned"], {})
        return result

    def test_success_and_failure_status(self):
        self.assertEqual(self.launch("print('done')")["result"], "PASS")
        bad = self.launch("raise SystemExit(7)")
        self.assertEqual((bad["result"], bad["returncode"]), ("FAIL", 7))

    def test_expired_absolute_deadline_never_launches_tool(self):
        result = self.launch("raise AssertionError('must not execute')", deadline=time.monotonic()-1)
        self.assertEqual(result['result'], 'TIMEOUT')
        self.assertIsNone(result['returncode'])
        self.assertEqual(result['owned_recorded'], 0)

    def test_timeout_kills_sigterm_ignoring_process(self):
        result = self.launch("import signal,time; signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(20)", timeout=0.2)
        self.assertEqual(result["result"], "TIMEOUT")
        self.assertGreaterEqual(result["owned_recorded"], 1)

    def test_detached_grandchild_does_not_survive_leader_exit(self):
        result = self.launch("import subprocess,sys; subprocess.Popen([sys.executable,'-c','import time;time.sleep(20)'],start_new_session=True)")
        self.assertEqual(result["result"], "FAIL")
        self.assertTrue(result["unexpected_descendants"])
        self.assertGreaterEqual(result["owned_recorded"], 1)

    def test_cancellation_is_terminal_not_success(self):
        result = self.launch("import time;time.sleep(20)", cancel=True)
        self.assertEqual(result["result"], "CANCELLED")
        self.assertTrue(result["cancelled"])

    def test_reaps_adopted_zombie_while_original_tool_waits(self):
        code = '''import os, signal, subprocess, sys, time
leader = subprocess.Popen([sys.executable, '-c',
    "import subprocess,sys; subprocess.Popen([sys.executable,'-c','import time;time.sleep(20)'])"], start_new_session=True)
leader.wait(timeout=1)
time.sleep(0.1)
os.killpg(leader.pid, signal.SIGKILL)
deadline = time.monotonic() + 1
while True:
    try: os.killpg(leader.pid, 0)
    except ProcessLookupError: break
    if time.monotonic() >= deadline: raise AssertionError('adopted zombie kept group alive')
    time.sleep(0.01)
'''
        result = self.launch(code)
        self.assertEqual(result['result'], 'PASS')
        self.assertFalse(result['unexpected_descendants'])

    def test_monitor_exception_still_cleans_owned_process(self):
        result = self.launch("import time;time.sleep(20)", monitor_fault=True)
        self.assertEqual(result["result"], "FAIL")
        self.assertEqual(result["monitor_error"], "RuntimeError: monitor fault")
        self.assertGreaterEqual(result["owned_recorded"], 1)


if __name__ == "__main__":
    unittest.main()
