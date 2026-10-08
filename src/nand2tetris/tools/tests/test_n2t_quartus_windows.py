"""Focused contracts for the opt-in Windows SOF worker."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest import mock

from src.nand2tetris.tools import n2t_quartus as q
from src.nand2tetris.tools import n2t_quartus_windows as n
import rom_image
PILOT = "fc7507562136f704d1824a10f631e70b33933065"


class PlannerAndStaging(unittest.TestCase):
    def setUp(self):
        parent = q.ROOT / "workdir/native-unit-tests"
        parent.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix="space in path ", dir=parent)
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.enterContext(mock.patch.object(n, "recovery_gate", return_value=self.path / "recovery.json"))
        self.enterContext(mock.patch.object(n, "transaction_path", return_value=self.path / "transaction.lock"))

    def test_plan_is_argv_not_shell_and_has_no_physical_action(self):
        bin_dir = self.path / "Quartus tools with spaces"
        plan = n.plan(bin_dir, q.PROJECT, 30)
        self.assertEqual(str(bin_dir / "quartus_sh.exe"), plan["commands"][0][0])
        self.assertEqual(["--flow", "compile", q.PROJECT], plan["commands"][0][1:])
        self.assertFalse(plan["physical_actions"])
        self.assertFalse(plan["retry"])
        self.assertTrue(plan["shared_with_wsl"])
        for timeout in (0, -1, float("inf"), float("nan")):
            with self.assertRaisesRegex(ValueError, "finite"):
                n.plan(bin_dir, q.PROJECT, timeout)

    def test_missing_executable_fails_before_any_launch(self):
        with self.assertRaisesRegex(ValueError, "missing native tool"):
            n.tools(self.path)

    def test_staging_preserves_blob_bytes_and_canonical_mif(self):
        rom = self.path / "input.hex"
        rom.write_bytes(rom_image.format_hex_text(rom_image.fixture_image(16, 32768)).encode("ascii"))
        record = q.stage(self.path / "staged tree", rom)
        for name, expected in record["files"].items():
            self.assertNotIn("\\", name)
            copied = self.path / "staged tree" / name
            self.assertEqual((q.ROOT / name).read_bytes(), copied.read_bytes())
            self.assertEqual(expected, n.digest(copied))
        mif = self.path / "staged tree" / q.FPGA / q.ROM_MIF
        self.assertNotIn(b"\r", mif.read_bytes())
        self.assertEqual(record["rom"]["mif_sha256"], n.digest(mif))

    def test_real_default_tetris_rom_stages_without_translating_input(self):
        output = self.path / "actual Tetris"
        rom = q.build_rom(list(q.DEFAULT_SOURCES), output)
        self.assertNotIn(b"\r", rom.read_bytes())
        for path in (output / "program").iterdir():
            self.assertNotIn(b"\r", path.read_bytes(), path.name)
        record = q.stage(output, rom)
        self.assertEqual(n.digest(output / q.FPGA / q.ROM_MIF), record["rom"]["mif_sha256"])

    def test_dry_run_does_not_write_or_execute(self):
        output = self.path / "planned"
        stdout = io.StringIO()
        with mock.patch.object(n, "inventory", side_effect=AssertionError("must not execute")), \
                contextlib.redirect_stdout(stdout):
            rc = q.main(["build", "--native-windows", "--dry-run", "--output", str(output),
                         "--quartus-bin", str(self.path / "tool space")])
        self.assertEqual(0, rc)
        self.assertFalse(output.exists())
        self.assertEqual("native-windows-trial", json.loads(stdout.getvalue())["backend"])

    def test_program_and_update_are_denied_even_in_plan(self):
        for action in ("program", "update"):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(2, q.main([action, "--native-windows", "--dry-run",
                                           "--output", str(self.path / action)]))
            self.assertFalse((self.path / action).exists())

    def test_inventory_rejects_wrong_version_and_unknown_startup_diagnostic(self):
        for tool in n.TOOLS:
            (self.path / (tool + ".exe")).write_bytes(b"fake executable fixture")
        cases = ["Version 24.1", n.VERSION_LINE.replace("1129", "11290"),
                 n.VERSION_LINE.replace("SC Lite", "Pro"), n.VERSION_LINE + "\n" + n.VERSION_LINE,
                 n.VERSION_LINE + "\n  TBBmalloc: unknown new diagnostic",
                 n.VERSION_LINE + "\nWarning (123): unknown"]
        for text in cases:
            with mock.patch.object(n, "run", return_value=(0, 0.0, text)), \
                    self.assertRaises(ValueError):
                n.inventory(self.path, self.path)

    def test_device_query_rejects_a_new_diagnostic(self):
        for tool in n.TOOLS:
            (self.path / (tool + ".exe")).write_bytes(b"fake executable fixture")
        for diagnostic in ("  TBBmalloc: new device diagnostic", "Warning (123): unexpected query warning"):
            outputs = [(0, 0.0, n.VERSION_LINE)] * len(n.TOOLS)
            outputs += [(0, 0.0, "{Cyclone IV E}\n" + diagnostic)]
            with mock.patch.object(n, "run", side_effect=outputs), self.assertRaises(ValueError):
                n.inventory(self.path, self.path)

    def test_interrupted_communication_always_kills_and_reaps_worker(self):
        for fault in (KeyboardInterrupt(), OSError("pipe read failed")):
            process = mock.Mock(pid=12345)
            process.stdout = io.BytesIO()
            process.poll.return_value = None
            process.communicate.side_effect = fault
            process.wait.return_value = -9
            process.kill.side_effect = lambda: setattr(process.poll, "return_value", -9)
            with mock.patch.object(n.subprocess, "Popen", return_value=process), \
                    self.assertRaises(type(fault)):
                n.run([str(self.path / "quartus_sh.exe"), "--version"], self.path,
                      self.path / "interrupted.log", 2)
            process.kill.assert_called_once()
            process.wait.assert_called_once_with(timeout=15)
            self.assertTrue(process.stdout.closed)

    def test_timeout_returns_terminal_failure_without_retry(self):
        process = mock.Mock(pid=12345)
        process.stdout = io.BytesIO()
        process.poll.return_value = -9
        process.communicate.side_effect = [subprocess.TimeoutExpired("worker", 2), (b"partial", None)]
        process.wait.return_value = -9
        with mock.patch.object(n.subprocess, "Popen", return_value=process) as launch:
            rc, _, _ = n.run([str(self.path / "quartus_sh.exe")], self.path,
                             self.path / "timeout.log", 2)
        self.assertEqual(124, rc)
        launch.assert_called_once()
        process.kill.assert_called_once()
        process.wait.assert_called_once_with(timeout=15)
        self.assertIn("no automatic retry", (self.path / "timeout.log").read_text())

    def test_cleanup_error_does_not_hide_original_interruption(self):
        process = mock.Mock(pid=12345, stdout=io.BytesIO())
        fault = KeyboardInterrupt()
        process.poll.return_value = None
        process.communicate.side_effect = fault
        process.wait.side_effect = subprocess.TimeoutExpired("worker reap", 15)
        with mock.patch.object(n.subprocess, "Popen", return_value=process), \
                self.assertRaises(KeyboardInterrupt) as caught:
            n.run([str(self.path / "quartus_sh.exe")], self.path, self.path / "interrupt.log", 2)
        self.assertIs(fault, caught.exception)
        self.assertTrue(any("terminal state unverified" in note for note in fault.__notes__))

    def test_kill_failure_reaps_boundedly_and_closes_future_admission(self):
        process = mock.Mock(pid=12345, stdout=io.BytesIO())
        original = OSError("original pipe failure")
        process.poll.return_value = None
        process.communicate.side_effect = original
        process.kill.side_effect = OSError("kill denied")
        process.wait.side_effect = subprocess.TimeoutExpired("owned worker", 15)
        with mock.patch.object(n.subprocess, "Popen", return_value=process), \
                self.assertRaises(OSError) as caught:
            n.run([str(self.path / "quartus_sh.exe")], self.path, self.path / "live.log", 2)
        self.assertIs(original, caught.exception)
        process.wait.assert_called_once_with(timeout=15)
        gate = json.loads(n.recovery_gate().read_text())
        self.assertEqual("UNCERTAIN", gate["state"])
        self.assertEqual(12345, gate["worker_pid"])
        self.assertIn("kill denied", str(gate["cleanup_errors"]))
        with mock.patch.object(n.subprocess, "Popen", side_effect=AssertionError("must not launch")), \
                self.assertRaises(FileExistsError):
            n.run([str(self.path / "quartus_sh.exe")], self.path, self.path / "next.log", 2)

    def test_stdout_close_preserves_primary_and_secondary_details(self):
        process = mock.Mock(pid=12345)
        original = OSError("original pipe failure")
        process.poll.return_value = -9
        process.communicate.side_effect = original
        process.stdout.close.side_effect = OSError("secondary close failed")
        with mock.patch.object(n.subprocess, "Popen", return_value=process), \
                self.assertRaises(OSError) as caught:
            n.run([str(self.path / "quartus_sh.exe")], self.path, self.path / "close.log", 2)
        self.assertIs(original, caught.exception)
        self.assertIn("secondary close failed", str(original.__notes__))
        self.assertFalse(n.recovery_gate().exists(), "verified terminal worker retained gate")

    def test_transaction_teardown_keeps_primary_exception(self):
        primary = OSError("original owned-worker failure")
        api = SimpleNamespace(LK_NBLCK=1, LK_UNLCK=2,
                              locking=mock.Mock(side_effect=[None, OSError("unlock failed")]))
        with mock.patch.dict(sys.modules, {"msvcrt": api}), self.assertRaises(OSError) as caught:
            with n.transaction():
                raise primary
        self.assertIs(primary, caught.exception)
        self.assertIn("unlock failed", str(primary.__notes__))

    @unittest.skipUnless(os.name == "nt", "actual native lock and persistent admission gate")
    def test_uncertain_worker_blocks_next_production_transaction(self):
        process = mock.Mock(pid=12345, stdout=io.BytesIO())
        primary = OSError("primary read failure")
        process.poll.return_value = None
        process.communicate.side_effect = primary
        process.kill.side_effect = OSError("kill denied")
        process.wait.side_effect = subprocess.TimeoutExpired("worker", 15)
        with mock.patch.object(n.subprocess, "Popen", return_value=process), \
                self.assertRaises(OSError) as caught:
            with n.transaction():
                n.run([str(self.path / "quartus_sh.exe")], self.path, self.path / "uncertain.log", 2)
        self.assertIs(primary, caught.exception)
        with self.assertRaisesRegex(ValueError, "admission CLOSED"):
            with n.transaction():
                self.fail("new transaction admitted unresolved worker")
        stderr = io.StringIO()
        with mock.patch.object(n, "main", side_effect=primary), contextlib.redirect_stderr(stderr):
            self.assertEqual(2, q.main(["build", "--native-windows", "-o", str(self.path / "cli")]))
        self.assertIn("terminal state unverified", stderr.getvalue())
        self.assertIn("kill denied", stderr.getvalue())

    def test_pilot_rejects_changed_inputs_or_other_programs(self):
        with self.assertRaisesRegex(ValueError, "default Tetris"):
            n.pilot_receipt(q, [self.path / "other.hex"], {}, PILOT)
        with mock.patch.object(n.subprocess, "check_output", return_value=b"wrong approved blob"), \
                self.assertRaisesRegex(ValueError, "approved checkpoint"):
            n.pilot_receipt(q, list(q.DEFAULT_SOURCES), {q.project_files()[0]: "different hash"}, PILOT)
        with self.assertRaisesRegex(ValueError, "source-checkpoint"):
            n.pilot_receipt(q, list(q.DEFAULT_SOURCES), {}, None)

    def test_late_read_failures_retain_sof_identity_and_original_error(self):
        for fault in (FileNotFoundError("staged source disappeared"), OSError("report read failed")):
            fault.add_note("owned worker terminal state unverified; admission CLOSED")
            fault.native_cleanup = {"state": "UNCERTAIN", "worker_pid": 12345}
            output = self.path / type(fault).__name__
            args = SimpleNamespace(action="build", quartus_bin=self.path, timeout_seconds=2,
                                   dry_run=False, output=output, check_tools=False, sources=[], source_checkpoint=PILOT)
            def fake_rom(sources, out):
                out.mkdir()
                rom = out / "rom.hex"
                rom.write_bytes(b"rom")
                return rom
            def fake_stage(out, rom):
                project = out / q.FPGA
                project.mkdir(parents=True)
                (project / q.ROM_MIF).write_bytes(b"mif")
                return {"files": {}, "rom": {"mif_sha256": n.digest(project / q.ROM_MIF)}}
            def fake_run(command, project, log, timeout):
                reports = project / "output_files"
                reports.mkdir(exist_ok=True)
                (reports / f"{q.PROJECT}.sof").write_bytes(b"synthetic SOF fixture, not valid hardware")
                log.write_text("synthetic compile fixture")
                return 0, 0.0, "fixture"
            with mock.patch.object(n, "os", SimpleNamespace(name="nt", environ={})), \
                    mock.patch.object(n, "capacity", return_value={}), \
                    mock.patch.object(n, "source_receipt", return_value={}), \
                    mock.patch.object(n, "pilot_receipt", return_value={"source_sha": PILOT, "files": {}}), \
                    mock.patch.object(n.subprocess, "check_output", return_value="synthetic-worker-head"), \
                    mock.patch.object(q, "build_rom", side_effect=fake_rom), \
                    mock.patch.object(q, "stage", side_effect=fake_stage), \
                    mock.patch.object(n, "transaction", return_value=contextlib.nullcontext("fixture lock")), \
                    mock.patch.object(n, "inventory", return_value=({}, {})), \
                    mock.patch.object(n, "run", side_effect=fake_run), \
                    mock.patch.object(n, "validate", side_effect=fault), \
                    self.assertRaises(type(fault)) as caught:
                n.main(args, q)
            self.assertIs(fault, caught.exception)
            receipt = json.loads((output / "native-validation.json").read_text())
            self.assertEqual("BLOCKED", receipt["state"])
            self.assertEqual(fault.__notes__, receipt["error_notes"])
            self.assertEqual(fault.native_cleanup, receipt["native_cleanup"])
            sof = output / q.FPGA / "output_files" / f"{q.PROJECT}.sof"
            self.assertEqual(n.digest(sof), receipt["sof_sha256"])
            self.assertFalse((output / q.FPGA / "compile.json").exists())

    def test_rom_inputs_cannot_claim_an_unrelated_or_dirty_commit(self):
        source = self.path / "input.hex"
        source.write_bytes(b"declared ROM fixture")
        args = [source]
        with mock.patch.object(n.subprocess, "check_output", return_value=b"different Git blob"), \
                self.assertRaisesRegex(ValueError, "differs from Git HEAD"):
            n.source_receipt(q, args)
        self.assertEqual([source], args, "source selection mutated by receipt collection")
        with tempfile.TemporaryDirectory() as external:
            source = Path(external) / "external.hex"
            source.write_bytes(b"external input")
            with self.assertRaisesRegex(ValueError, "declared repository"):
                n.source_receipt(q, [source])

    @unittest.skipUnless(os.name == "nt", "actual native Windows resource admission")
    def test_budget_failure_cannot_start_tools(self):
        with mock.patch.object(n, "capacity", side_effect=ValueError("resource gate")), \
                mock.patch.object(n, "inventory", side_effect=AssertionError("must not execute")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(2, q.main(["build", "--native-windows", "--output", str(self.path / "blocked")]))


@unittest.skipUnless(os.name == "nt", "actual Windows Job Object, not a mock")
class NativeOwnership(unittest.TestCase):
    def test_job_timeout_kills_descendant_but_not_unrelated_process(self):
        parent = q.ROOT / "workdir/native-unit-tests"
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="owned job space ", dir=parent) as tmp:
            root = Path(tmp)
            child_mark, sibling_mark, ready = (root / name for name in ("child", "sibling", "ready"))
            child_code = "import time,pathlib,sys;time.sleep(1.5);pathlib.Path(sys.argv[1]).write_text('survived')"
            worker = root / "owned worker.py"
            worker.write_text(
                "import sys,subprocess,pathlib\n"
                f"sys.path.insert(0,{str(q.ROOT)!r})\n"
                "from src.nand2tetris.tools.n2t_quartus_windows import NativeJob\n"
                "job=NativeJob()\n"
                f"subprocess.Popen([sys.executable,'-c',{child_code!r},sys.argv[1]])\n"
                "pathlib.Path(sys.argv[2]).write_text('ready')\n"
                "job.wait_children()\n", encoding="utf-8")
            sibling = subprocess.Popen([sys.executable, "-c", child_code, str(sibling_mark)])
            process = subprocess.Popen([sys.executable, str(worker), str(child_mark), str(ready)],
                                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            try:
                deadline = time.monotonic() + 5
                while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.02)
                if not ready.exists():
                    output = process.communicate(timeout=5)[0].decode(errors="replace")
                    self.fail("native owned job did not start: " + output)
                process.kill()
                process.communicate(timeout=5)
                self.assertEqual(0, sibling.wait(timeout=5))
                time.sleep(0.2)
                self.assertFalse(child_mark.exists(), "owned descendant survived")
                self.assertTrue(sibling_mark.exists(), "unrelated process was incorrectly terminated")
            finally:
                if process.poll() is None:
                    process.kill()
                process.communicate(timeout=5)
                if sibling.poll() is None:
                    sibling.kill()
                sibling.wait(timeout=5)


class ReportAdmission(unittest.TestCase):
    setUp = PlannerAndStaging.setUp
    def fixture(self):
        reports = self.path / "output_files"
        reports.mkdir()
        for suffix in ("map.rpt", "fit.rpt", "sta.rpt", "sta.summary", "asm.rpt", "sof"):
            (reports / f"{q.PROJECT}.{suffix}").write_bytes(b"fixture")
        (reports / f"{q.PROJECT}.fit.rpt").write_text(
            "; Device ; EP4CE115F29C7 ;\n; Fitter Status ; Successful ;\n")
        (reports / f"{q.PROJECT}.asm.rpt").write_text("; Assembler Status ; Successful ;\n")
        (reports / "native-corners.tsv").write_text("slow\t85\nfast\t0\n")
        (reports / "native-clocks.tsv").write_text(
            "pll|clk[0]\t40\nvga_dac_clk\t40\njtag_tck\t100\nclk_50\t20\n")
        summary = []
        for corner in ("Slow 85C", "Fast 0C"):
            for clock, kinds in (("pll|clk[0]", ("Setup", "Hold", "Recovery", "Removal", "Minimum Pulse Width")),
                                 ("vga_dac_clk", ("Setup", "Hold")), ("jtag_tck", ("Setup", "Hold"))):
                for kind in kinds:
                    summary.append(f"Type : {corner} Model {kind} '{clock}'\nSlack : 1.0\nTNS : 0.0\n")
        (reports / f"{q.PROJECT}.sta.summary").write_text("\n".join(summary))
        categories = ("Illegal Clocks", "Unconstrained Clocks", "Unconstrained Input Ports",
                      "Unconstrained Input Port Paths", "Unconstrained Output Ports", "Unconstrained Output Port Paths")
        (reports / "native-unconstrained.rpt").write_text("\n".join(f"; {c} ; 0 ; 0 ;" for c in categories))
        (reports / "native-ignored.rpt").write_text("-----\n; SDC Assignments ;\n-----\nNo constraints were ignored.\n")
        return reports

    def test_complete_receipt_then_independent_bad_evidence_is_rejected(self):
        reports = self.fixture()
        log = "Info (293000): Quartus Prime Full Compilation was successful."
        review = {"family_override_applied": True, "timing_met": True, "critical_warnings": 0}
        with mock.patch.object(q, "review", return_value=review):
            good = n.validate(self.path, q, log)
            self.assertEqual(10, len(good["report_sha256"]))
            cases = [
                (f"{q.PROJECT}.sta.summary", "Slack : 1.0", "Slack : -0.1"),
                (f"{q.PROJECT}.sta.summary", "TNS : 0.0", "TNS : -1.0"),
                ("native-corners.tsv", "fast\t0", "fast\t10"),
                ("native-clocks.tsv", "pll|clk[0]\t40", "pll|clk[0]\t20"),
                ("native-unconstrained.rpt", "; Unconstrained Input Ports ; 0 ; 0 ;",
                 "; Unconstrained Input Ports ; 1 ; 1 ;"),
                ("native-ignored.rpt", "No constraints were ignored.", "Ignored constraint foo"),
                (f"{q.PROJECT}.fit.rpt", "EP4CE115F29C7", "10M50DAF484C7G"),
                (f"{q.PROJECT}.asm.rpt", "Successful", "Failed"),
            ]
            for name, old, new in cases:
                path = reports / name
                original = path.read_bytes()
                with self.subTest(name=name, mutation=new):
                    path.write_bytes(original.replace(old.encode(), new.encode(), 1))
                    with self.assertRaises(ValueError):
                        n.validate(self.path, q, log)
                    path.write_bytes(original)
            for bad_log in ("", log + "\nWarning (123): unexpected", log + "\nTBBmalloc: new diagnostic"):
                with self.assertRaises(ValueError):
                    n.validate(self.path, q, bad_log)
            (reports / f"{q.PROJECT}.sof").unlink()
            with self.assertRaisesRegex(ValueError, "missing native"):
                n.validate(self.path, q, log)


if __name__ == "__main__":
    unittest.main()
