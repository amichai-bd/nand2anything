"""Rendered-interaction gate wrapper.

The fast part checks the launch line without starting anything. The
browser-driven part runs only when ``RTL_DIAGRAM_BROWSER`` names an installed
Chromium-based executable; it builds the fixture viewer (with one elaborated
and one blocked profile) through the fake Verilator and drives it headless.
"""

from __future__ import annotations

import os
from pathlib import Path
import unittest
from unittest import mock

from support import TempRepo
import browser_gate
import rtl_diagram


class LaunchLineTests(unittest.TestCase):
    def test_argv_is_isolated_offline_and_pipe_only(self) -> None:
        argv = browser_gate.browser_argv("/usr/bin/google-chrome", Path("/tmp/x/profile"))
        self.assertEqual(argv[0], "/usr/bin/google-chrome")
        for flag in ("--headless=new", "--remote-debugging-pipe", "--user-data-dir=/tmp/x/profile", "--host-resolver-rules=MAP * ~NOTFOUND", "--disable-extensions", "--disable-sync", "--disable-background-networking", "--no-first-run"):
            self.assertIn(flag, argv)
        self.assertFalse(any(flag.startswith("--remote-debugging-port") for flag in argv), "no TCP debugging port")
        self.assertEqual(argv[-1], "about:blank")

    def test_child_sees_devtools_pipes_on_fds_3_and_4(self) -> None:
        """Prove the exact CLI fd layout survives close_fds: a fake child reads
        a message on fd 3 and answers on fd 4, reporting what it saw."""
        import subprocess
        import sys

        child = (
            "import os, sys, json, stat\n"
            "msg = b''\n"
            "while not msg.endswith(b'\\0'):\n"
            "    msg += os.read(3, 1)\n"
            "kinds = {fd: stat.S_ISFIFO(os.fstat(fd).st_mode) for fd in (3, 4)}\n"
            "open_fds = sorted(int(n) for n in os.listdir('/proc/self/fd')) if os.path.isdir('/proc/self/fd') else []\n"
            "reply = {'id': json.loads(msg[:-1])['id'], 'result': {'fifo': kinds, 'fds': open_fds, 'pgid_is_self': os.getpgid(0) == os.getpid()}}\n"
            "os.write(4, json.dumps(reply).encode() + b'\\0')\n"
            "os.read(3, 1)\n"
        )
        process, write_fd, read_fd = browser_gate.launch_with_pipe([sys.executable, "-c", child], subprocess.DEVNULL, dict(os.environ))
        try:
            dev = browser_gate.Devtools(process, write_fd, read_fd, __import__("time").monotonic() + 10)
            result = dev.send("Probe.echo", {})
            self.assertEqual(result["fifo"], {"3": True, "4": True}, "fds 3 and 4 in the child are the pipes")
            self.assertTrue(result["pgid_is_self"], "child leads its own process group")
            stray = [fd for fd in result["fds"] if fd > 4 and fd != max(result["fds"])]  # the /proc listing fd itself is transient
            self.assertEqual(stray, [], f"no other inherited descriptors: {result['fds']}")
        finally:
            browser_gate.terminate_group(process)
            for fd in (write_fd, read_fd):
                os.close(fd)
        self.assertFalse(browser_gate.group_alive(process.pid))

    def test_terminate_group_kills_children_after_leader_exit(self) -> None:
        import subprocess
        import sys

        # Leader spawns a child in the same group and exits immediately; the child would linger.
        leader = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']); sys.exit(0)"
        process, write_fd, read_fd = browser_gate.launch_with_pipe([sys.executable, "-c", leader], subprocess.DEVNULL, dict(os.environ))
        try:
            process.wait(timeout=10)
            self.assertTrue(browser_gate.group_alive(process.pid), "orphan child keeps the group alive")
            browser_gate.terminate_group(process)
            self.assertFalse(browser_gate.group_alive(process.pid), "terminate_group reaps the whole owned group")
        finally:
            for fd in (write_fd, read_fd):
                os.close(fd)

    def test_broken_pipe_is_a_gate_error(self) -> None:
        import subprocess
        import sys

        process, write_fd, read_fd = browser_gate.launch_with_pipe([sys.executable, "-c", "pass"], subprocess.DEVNULL, dict(os.environ))
        try:
            process.wait(timeout=10)
            dev = browser_gate.Devtools(process, write_fd, read_fd, __import__("time").monotonic() + 5)
            with self.assertRaises(browser_gate.GateError):
                dev.send("Probe.echo", {})
                dev.send("Probe.echo", {})
        finally:
            browser_gate.terminate_group(process)
            for fd in (write_fd, read_fd):
                os.close(fd)

    def test_release_resources_completes_even_when_termination_raises(self) -> None:
        import tempfile
        from pathlib import Path as P

        read_fd, write_fd = os.pipe()
        with tempfile.TemporaryDirectory() as tmp:
            profile = P(tmp) / "chrome-profile-x"
            profile.mkdir()
            log = (P(tmp) / "x-stderr.log").open("wb")
            with mock.patch.object(browser_gate, "terminate_group", side_effect=browser_gate.GateError("group survived")):
                with self.assertRaisesRegex(browser_gate.GateError, "group survived"):
                    browser_gate.release_resources(object(), [read_fd, write_fd], log, profile)
            for fd in (read_fd, write_fd):
                with self.assertRaises(OSError, msg=f"fd {fd} must be closed"):
                    os.fstat(fd)
            self.assertTrue(log.closed, "stderr log handle closed")
            self.assertFalse(profile.exists(), "temporary profile removed")
            self.assertTrue((P(tmp) / "x-stderr.log").exists(), "stderr log kept as evidence")

    def test_launch_failure_releases_profile_directory(self) -> None:
        import tempfile
        from pathlib import Path as P
        with tempfile.TemporaryDirectory() as tmp:
            fake_browser = P(tmp) / "browser"
            fake_browser.write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
            fake_browser.chmod(0o755)
            html = P(tmp) / "x.html"
            html.write_text("<html></html>", encoding="utf-8")
            workdir = P(tmp) / "gate"
            with self.assertRaises(browser_gate.GateError):
                browser_gate.run_gate(str(fake_browser), html, 5.0, workdir)
            leftovers = [p for p in workdir.iterdir() if p.is_dir()]
            self.assertEqual(leftovers, [], "temporary profile directories are removed on launch failure")
            self.assertTrue(any(p.name.endswith("-stderr.log") for p in workdir.iterdir()), "stderr log is retained as evidence")

    def test_dry_run_prints_without_launching(self) -> None:
        import io
        from contextlib import redirect_stdout

        out = io.StringIO()
        with redirect_stdout(out):
            status = browser_gate.main(["--browser", "/nonexistent/chrome", "--html", "x.html", "--dry-run"])
        self.assertEqual(status, 0)
        self.assertIn("--remote-debugging-pipe", out.getvalue())
        self.assertIn("file://", out.getvalue())


@unittest.skipUnless(os.environ.get("RTL_DIAGRAM_BROWSER"), "set RTL_DIAGRAM_BROWSER to an installed Chrome to run the rendered gate")
class RenderedInteractionTests(unittest.TestCase):
    def test_viewer_interaction_in_headless_chrome(self) -> None:
        repo = TempRepo()
        try:
            repo.registry["targets"]["blocked_t"] = dict(repo.registry["targets"]["demo_top"], top="unreached")
            repo.write_json("cfg/targets.json", repo.registry)
            repo.config["projects"]["demo"]["profiles"]["blocked"] = {
                "kind": "simulation", "summary": "Deliberately blocked fixture profile.", "top": "unreached",
                "blocked": "fixture blocked reason", "sources": {"registry": "cfg/targets.json", "target": "blocked_t"},
            }
            repo.write_json("cfg/rtl_diagram.json", repo.config)
            with mock.patch.object(rtl_diagram, "repository_root", return_value=repo.root):
                with mock.patch.dict(os.environ, {"FAKE_VERILATOR_FAIL_TOP": "unreached"}):
                    status = rtl_diagram.main(["build", "demo", "--verilator", str(repo.fake_verilator)])
            self.assertEqual(status, 0)
            html = repo.root / "workdir" / "rtl_diagram" / "demo" / "demo-rtl-diagram.html"
            passed = browser_gate.run_gate(os.environ["RTL_DIAGRAM_BROWSER"], html, 30.0, repo.root / "workdir" / "browser-gate")
            for name in ("one-focusable-box-per-instance", "click-fills-details", "arrow-key-hierarchy-navigation", "search-focus-select-clear", "blocked-profile-keys-are-inert", "malformed-fragment-tolerated", "no-page-errors", "no-network-requests"):
                self.assertIn(name, passed)
        finally:
            repo.cleanup()


if __name__ == "__main__":
    unittest.main()
