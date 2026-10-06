"""n2t_quartus staging, planning, report review and action records without Quartus.

Vendor tools are replaced by a fake `run`; the review parser is checked on
report tables in the Quartus format (wiki/src/nand2tetris/fpga/DE2-115.md).
"""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from src.nand2tetris.tools import n2t_quartus as q
from src.nand2tetris.tools.n2t_quartus import ROOT, FPGA, PROJECT, QuartusError

sys.path.insert(0, str(ROOT / "tools/build"))
import rom_image  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"

FIT_RPT = """
+-----------------------------------------------+
; Fitter Summary                                ;
+-----------------------+-----------------------+
; Fitter Status         ; Successful            ;
; Total logic elements  ; 1,234 / 114,480 ( 1 % ) ;
; Total registers       ; 300                   ;
; Total memory bits     ; 917,504 / 3,981,312 ( 23 % ) ;
; Total PLLs            ; 1 / 4 ( 25 % )        ;
+-----------------------+-----------------------+

+---------------------------------------------------+
; Fitter Resource Usage Summary                     ;
+-------------------------------+-------------------+
; Resource                      ; Usage             ;
+-------------------------------+-------------------+
; M9Ks                          ; 112 / 432 ( 26 % ) ;
+-------------------------------+-------------------+
"""
STA_RPT = """
+--------------------------------------------------------------------+
; Slow 1200mV 85C Model Fmax Summary                                 ;
+-----------+-----------------+--------------------------------+------+
; Fmax      ; Restricted Fmax ; Clock Name                     ; Note ;
+-----------+-----------------+--------------------------------+------+
; 71.5 MHz  ; 71.5 MHz        ; u_pll|altpll_component|pll|clk[0] ;      ;
; 250.0 MHz ; 250.0 MHz       ; clk_50                         ;      ;
+-----------+-----------------+--------------------------------+------+

+-------------------------------------------------+
; Slow 1200mV 85C Model Setup Summary             ;
+--------------------------------+--------+-------+
; Clock                          ; Slack  ; End Point TNS ;
+--------------------------------+--------+-------+
; clk_50                         ; 15.000 ; 0.000 ;
; vga_dac_clk                    ; 2.500  ; 0.000 ;
+--------------------------------+--------+-------+

+-------------------------------------------------+
; Slow 1200mV 85C Model Hold Summary              ;
+--------------------------------+--------+-------+
; Clock                          ; Slack  ; End Point TNS ;
+--------------------------------+--------+-------+
; clk_50                         ; 0.400  ; 0.000 ;
+--------------------------------+--------+-------+

+-------------------------------------------------+
; Fast 1200mV 0C Model Hold Summary               ;
+--------------------------------+--------+-------+
; Clock                          ; Slack  ; End Point TNS ;
+--------------------------------+--------+-------+
; clk_50                         ; {hold} ; 0.000 ;
+--------------------------------+--------+-------+
"""
MAP_RPT = """
+------------------------------------------------------------------------------------------+
; Parameter Settings for Inferred Entity Instance: hack_computer:u_hack_computer|n2a_rom:u_rom ;
+---------------------+------------------+-------------+
; Parameter Name      ; Value            ; Type        ;
+---------------------+------------------+-------------+
; DATA_WIDTH          ; 16               ; Signed Integer ;
; INTEL_DEVICE_FAMILY ; {rom}            ; String      ;
+---------------------+------------------+-------------+

+------------------------------------------------------------------------------------------+
; Parameter Settings for Inferred Entity Instance: hack_computer:u_hack_computer|n2a_sync_ram:u_ram ;
+---------------------+------------------+-------------+
; Parameter Name      ; Value            ; Type        ;
+---------------------+------------------+-------------+
; INTEL_DEVICE_FAMILY ; Cyclone IV E     ; String      ;
+---------------------+------------------+-------------+

+------------------------------------------------------------------------------------------+
; Parameter Settings for Inferred Entity Instance: hack_computer:u_hack_computer|n2a_tdp_ram:u_screen ;
+---------------------+------------------+-------------+
; Parameter Name      ; Value            ; Type        ;
+---------------------+------------------+-------------+
; INTEL_DEVICE_FAMILY ; Cyclone IV E     ; String      ;
+---------------------+------------------+-------------+
"""
LOG = """Info: Running Quartus Prime Analysis & Synthesis
Warning (10034): Output port "x" has no driver
Critical Warning (332012): Synopsys Design Constraints File file not found
Warning (10034): Output port "y" has no driver
Warning (13024): Output pins are stuck at VCC or GND
    Warning (13410): Pin "VGA_SYNC_N" is stuck at GND
    Critical Warning (332148): Timing requirements not met
Info (293000): Quartus Prime Full Compilation was successful.
"""


class FakeQuartus:
    """Stands in for n2t_quartus.run: records argv, writes the files a tool would."""

    def __init__(self, project_dir, *, rom="Cyclone IV E", hold="0.100", pgm_text="Configuration succeeded"):
        self.project_dir, self.rom, self.hold, self.pgm_text, self.calls = project_dir, rom, hold, pgm_text, []

    def __call__(self, argv, cwd, log, timeout):
        self.calls.append(argv)
        tool = Path(argv[0]).name
        reports = self.project_dir / "output_files"
        if tool == "quartus_sh":
            reports.mkdir(exist_ok=True)
            (reports / f"{PROJECT}.fit.rpt").write_text(FIT_RPT)
            (reports / f"{PROJECT}.sta.rpt").write_text(STA_RPT.replace("{hold}", self.hold))
            (reports / f"{PROJECT}.map.rpt").write_text(MAP_RPT.replace("{rom}", self.rom))
            (reports / f"{PROJECT}.sof").write_bytes(b"sof-v1")
            return 0, 100.0, LOG
        if tool == "quartus_asm":
            (reports / f"{PROJECT}.sof").write_bytes(b"sof-v2:" + q.sha256(self.project_dir / q.ROM_MIF).encode())
            return 0, 3.0, "Info: assembled"
        if tool == "jtagconfig":
            return 0, 0.4, "1) USB-Blaster [1-1.2]\n  020F70DD   10CL120(Y|Z)/EP3C120/EP4CE115\n"
        if tool == "quartus_pgm":
            return 0, 5.0, f"Info: {self.pgm_text}"
        return 0, 2.0, ""


class QuartusFlowTests(unittest.TestCase):
    def setUp(self):
        parent = ROOT / "workdir/n2t/unit-tests"
        parent.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.temporary.cleanup)
        self.tree = Path(self.temporary.name)
        self.rom = rom_image.fixture_image(16, 32768)
        self.rom_hex = self.tree / "rom.hex"
        self.rom_hex.write_text(rom_image.format_hex_text(self.rom))
        # Never touch the shared host locks from a unit test.
        for name in ("HEAVY_LOCK", "QUARTUS_LOCK"):
            patch = mock.patch.object(q, name, str(self.tree / name.lower()))
            patch.start()
            self.addCleanup(patch.stop)

    def test_project_closure_names_every_qsf_source_and_include(self):
        files = q.project_files()
        self.assertEqual(files[:2], [f"{FPGA}/{PROJECT}.qsf", f"{FPGA}/{PROJECT}.qpf"])
        self.assertIn(f"{FPGA}/{PROJECT}.sdc", files)
        self.assertIn("src/nand2tetris/rtl/system/hack_computer.sv", files)
        self.assertIn("src/common/rtl/n2a_rom_intel.sv", files)
        self.assertIn("src/common/rtl/macros.vh", files, "the `include closure is staged")
        self.assertIn("src/common/rtl/assertion_macros.vh", files)
        self.assertEqual(len(files), len(set(files)))
        for name in files:
            self.assertTrue((ROOT / name).is_file(), name)
            self.assertFalse(name.startswith(("/", "..")), name)

    def test_stage_copies_the_closure_and_writes_the_exact_mif(self):
        out = self.tree / "run"
        record = q.stage(out, self.rom_hex)
        project_dir = out / FPGA
        self.assertEqual(str(project_dir), record["project_dir"])
        for name, digest in record["files"].items():
            self.assertEqual((ROOT / name).read_bytes(), (out / name).read_bytes(), name)
            self.assertEqual(q.sha256(out / name), digest)
        mif_text = (project_dir / q.ROM_MIF).read_text()
        self.assertEqual(self.rom, rom_image.parse_mif_text(mif_text))
        self.assertEqual(rom_image.sha256_text(mif_text), record["rom"]["mif_sha256"])
        self.assertEqual("pass", record["rom"]["completeness_check"])
        self.assertEqual(record, json.loads((out / "stage.json").read_text()))
        with self.assertRaisesRegex(QuartusError, "exists"):
            q.stage(out, self.rom_hex)
        with self.assertRaisesRegex(n2t_build_error(), "below"):
            q.stage(ROOT / "src/nand2tetris/out", self.rom_hex)

    def test_write_mif_rejects_an_incomplete_image(self):
        short = self.tree / "short.hex"
        short.write_text("0000\n0001\n")
        with self.assertRaisesRegex(QuartusError, "short.hex"):
            q.write_mif(self.tree, short)
        self.assertFalse((self.tree / q.ROM_MIF).exists())

    def test_build_rom_passes_a_hex_through_or_builds_sources(self):
        self.assertEqual(self.rom_hex, q.build_rom([self.rom_hex], self.tree / "a"))
        rom = q.build_rom([FIXTURES / "demo", FIXTURES / "os_stub"], self.tree / "b")
        self.assertEqual(self.tree / "b/program/rom.hex", rom)
        self.assertEqual(32768, len(rom_image.parse_hex_file(rom, 16, 32768).words))
        with self.assertRaisesRegex(QuartusError, "program build"):
            q.build_rom([self.tree / "missing"], self.tree / "c")

    def test_commands_run_under_the_board_host_locks(self):
        build, = q.commands("build", wsl=False)
        self.assertEqual(["flock", q.HEAVY_LOCK, "flock", q.QUARTUS_LOCK], build[:4])
        self.assertEqual([str(q.QUARTUS_BIN / "quartus_sh"), "--flow", "compile", PROJECT], build[4:])
        cdb, asm = q.commands("update", wsl=False)
        self.assertEqual([PROJECT, "--update_mif"], cdb[-2:])
        self.assertEqual("quartus_asm", Path(asm[4]).name)
        jtag, pgm = q.commands("program", wsl=False)
        self.assertEqual(["flock", q.QUARTUS_LOCK], jtag[:2], "board actions do not wait for heavy jobs")
        self.assertNotIn(q.HEAVY_LOCK, pgm)
        self.assertEqual(["-m", "jtag", "-o", "p;<sof>@1"], pgm[-4:])
        self.assertEqual([q.HEAVY_LOCK, q.QUARTUS_LOCK], q.lock_paths(True, wsl=False))
        self.assertEqual([q.QUARTUS_LOCK], q.lock_paths(False, wsl=False))

    def test_build_host_takes_no_heavy_lock(self):
        for action in ("build", "update", "program"):
            for argv in q.commands(action, wsl=True):
                self.assertEqual(["flock", q.QUARTUS_LOCK], argv[:2], action)
                self.assertNotIn(q.HEAVY_LOCK, argv, action)
        self.assertEqual([q.QUARTUS_LOCK], q.lock_paths(True, wsl=True))
        self.assertEqual([q.QUARTUS_LOCK], q.lock_paths(False, wsl=True))
        for wsl in (True, False):
            with mock.patch.object(q, "build_host", return_value=wsl):
                self.assertEqual(q.lock_paths(True, wsl=wsl), q.lock_paths(True), "defaults to the detected host")

    def test_build_host_is_detected_from_the_wsl_kernel(self):
        for release, wsl in (("6.6.87.2-microsoft-standard-WSL2", True), ("6.9.1-arch1-1", False)):
            with mock.patch.object(q.host_check.Host, "osrelease", return_value=release), \
                    mock.patch.dict(os.environ):
                os.environ.pop("WSL_DISTRO_NAME", None)
                self.assertEqual(wsl, q.build_host(), release)

    def test_locked_holds_the_lock_files_around_the_tools(self):
        heavy, quartus = q.HEAVY_LOCK, q.QUARTUS_LOCK
        with q.locked(wsl=False):
            probe = subprocess.run(["flock", "-n", quartus, "true"])
            self.assertEqual(1, probe.returncode, "the Quartus lock is held while inside")
            probe = subprocess.run(["flock", "-n", heavy, "true"])
            self.assertEqual(1, probe.returncode, "the heavy lock is held on the board host")
        self.assertEqual(0, subprocess.run(["flock", "-n", quartus, "true"]).returncode)
        self.assertEqual(0, subprocess.run(["flock", "-n", heavy, "true"]).returncode)
        for heavy_action in (True, False):
            with q.locked(heavy=heavy_action, wsl=True):
                self.assertEqual(0, subprocess.run(["flock", "-n", heavy, "true"]).returncode,
                                 "the build host takes no heavy lock")
                self.assertEqual(1, subprocess.run(["flock", "-n", quartus, "true"]).returncode)
        with q.locked(heavy=False, wsl=False):
            self.assertEqual(0, subprocess.run(["flock", "-n", heavy, "true"]).returncode)
            self.assertEqual(1, subprocess.run(["flock", "-n", quartus, "true"]).returncode)
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(0, q.main(["update", "--dry-run", "-o", "workdir/none"]))
        self.assertEqual([" ".join(c) for c in q.commands("update")], stdout.getvalue().splitlines())

    def test_review_reads_fit_timing_family_and_warnings(self):
        project_dir = self.tree / FPGA
        fake = FakeQuartus(project_dir)
        with mock.patch.object(q, "run", fake):
            q.stage(self.tree, self.rom_hex)
            result = q.compile(project_dir)
        self.assertEqual("1,234 / 114,480 ( 1 % )", result["resources"]["Total logic elements"])
        self.assertEqual("112 / 432 ( 26 % )", result["resources"]["M9Ks"])
        self.assertEqual({"Setup": 2.5, "Hold": 0.1}, result["worst_slack_ns"])
        self.assertEqual("71.5 MHz", result["fmax"]["u_pll|altpll_component|pll|clk[0]"])
        self.assertEqual({name: "Cyclone IV E" for name in q.FAMILY_INSTANCES}, result["intel_device_family"])
        self.assertTrue(result["family_override_applied"])
        self.assertTrue(result["timing_met"])
        self.assertEqual(["Critical Warning (332012)", "Critical Warning (332148)", "Warning (10034)",
                          "Warning (13024)", "Warning (13410)"], result["warnings"], "indented diagnostics count")
        self.assertEqual(2, result["critical_warnings"])
        self.assertEqual(100.0, result["seconds"])
        self.assertEqual(q.sha256(project_dir / "output_files" / f"{PROJECT}.sof"), result["sof_sha256"])
        self.assertEqual(result, json.loads((project_dir / "compile.json").read_text()))

    def test_run_logs_the_command_and_bounds_it(self):
        log = self.tree / "run.log"
        rc, seconds, text = q.run(["sh", "-c", "echo hello; exit 3"], self.tree, log, timeout=10)
        self.assertEqual((3, "hello\n"), (rc, text))
        self.assertGreater(seconds, 0)
        self.assertEqual("$ sh -c echo hello; exit 3\nhello\n", log.read_text())
        rc, _seconds, text = q.run(["sleep", "5"], self.tree, log, timeout=0.2)
        self.assertEqual(124, rc)
        self.assertIn("timeout after 0.2 s", text)
        self.assertIn("[timeout after 0.2 s]", log.read_text())

    def test_timeout_kills_the_tool_descendants_before_returning(self):
        """A launcher like quartus_sh forks children; a timeout must not leave
        one running (and writing) after run() returns and the locks go."""
        marker = self.tree / "survivor.txt"
        launcher = ("( sleep 1.5; echo survived > " + str(marker) + " ) & "
                    "( sleep 1.5; echo survived-too >> " + str(marker) + " ) & "
                    "echo children started; sleep 5")
        rc, seconds, text = q.run(["sh", "-c", launcher], self.tree, self.tree / "run.log", timeout=0.3)
        self.assertEqual(124, rc)
        self.assertIn("children started", text)
        self.assertLess(seconds, 3, "the kill does not wait for the children's sleep")
        time.sleep(1.8)
        self.assertFalse(marker.exists(), "no descendant survived the timeout")

    def test_review_flags_a_missing_override_and_negative_slack(self):
        project_dir = self.tree / FPGA
        with mock.patch.object(q, "run", FakeQuartus(project_dir, rom="MAX 10", hold="-0.050")):
            q.stage(self.tree, self.rom_hex)
            result = q.compile(project_dir)
        self.assertFalse(result["family_override_applied"])
        self.assertEqual("MAX 10", result["intel_device_family"]["n2a_rom:u_rom"])
        self.assertFalse(result["timing_met"])
        self.assertEqual(-0.05, result["worst_slack_ns"]["Hold"])

    def test_failed_tool_raises_with_its_log(self):
        project_dir = self.tree / FPGA
        q.stage(self.tree, self.rom_hex)
        with mock.patch.object(q, "run", lambda argv, cwd, log, timeout: (3, 1.0, "Error: boom")):
            with self.assertRaisesRegex(QuartusError, "compile exited 3; see .*compile.log"):
                q.compile(project_dir)
        with self.assertRaisesRegex(QuartusError, "compile first"):
            q.update_mif(project_dir, self.rom_hex)

    def test_update_mif_rewrites_the_mif_and_reassembles(self):
        project_dir = self.tree / FPGA
        fake = FakeQuartus(project_dir)
        with mock.patch.object(q, "run", fake):
            q.stage(self.tree, self.rom_hex)
            first = q.compile(project_dir)
            new = rom_image.RomImage(16, 32768, (0x1234, 0x5678) + self.rom.words[2:])
            new_hex = self.tree / "new.hex"
            new_hex.write_text(rom_image.format_hex_text(new))
            result = q.update_mif(project_dir, new_hex)
        self.assertEqual(["quartus_cdb", "quartus_asm"], [Path(c[0]).name for c in fake.calls[1:]])
        self.assertEqual(new, rom_image.parse_mif_text((project_dir / q.ROM_MIF).read_text()))
        self.assertEqual(rom_image.sha256_text(rom_image.format_mif_text(new)), result["rom"]["mif_sha256"])
        self.assertNotEqual(first["sof_sha256"], result["sof_sha256"])
        self.assertEqual(q.sha256(project_dir / "output_files" / f"{PROJECT}.sof"), result["sof_sha256"])
        self.assertEqual(5.0, result["seconds"], "cdb 2.0 s + asm 3.0 s")
        self.assertEqual(result, json.loads((project_dir / "update.json").read_text()))

    def test_concurrent_updates_each_see_their_own_mif(self):
        """Two updates racing for the lock: each CDB run must consume the MIF
        its own call wrote, and each record must hash that same MIF."""
        project_dir = self.tree / FPGA
        seen = {}
        fake = FakeQuartus(project_dir)

        def slow_fake(argv, cwd, log, timeout):
            if Path(argv[0]).name == "quartus_cdb":
                time.sleep(0.3)   # widen the window in which the other update could clobber the MIF
                seen[threading.current_thread().name] = q.sha256(project_dir / q.ROM_MIF)
            return fake(argv, cwd, log, timeout)

        images = {}
        for name, word in (("a", 0x1111), ("b", 0x2222)):
            image = rom_image.RomImage(16, 32768, (word,) + self.rom.words[1:])
            (self.tree / f"{name}.hex").write_text(rom_image.format_hex_text(image))
            images[name] = rom_image.sha256_text(rom_image.format_mif_text(image))
        results = {}
        with mock.patch.object(q, "run", slow_fake):
            q.stage(self.tree, self.rom_hex)
            q.compile(project_dir)
            threads = [threading.Thread(name=name, target=lambda n=name: results.__setitem__(
                n, q.update_mif(project_dir, self.tree / f"{n}.hex"))) for name in ("a", "b")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
        self.assertEqual({"a", "b"}, set(results))
        for name in ("a", "b"):
            self.assertEqual(images[name], results[name]["rom"]["mif_sha256"], f"record {name}")
            self.assertEqual(images[name], seen[name], f"CDB of update {name} consumed its own MIF")
        self.assertNotEqual(results["a"]["sof_sha256"], results["b"]["sof_sha256"])

    def test_program_detects_the_cable_and_needs_the_success_line(self):
        project_dir = self.tree / FPGA
        fake = FakeQuartus(project_dir)
        with mock.patch.object(q, "run", fake):
            q.stage(self.tree, self.rom_hex)
            q.compile(project_dir)
            sof = project_dir / "output_files" / f"{PROJECT}.sof"
            result = q.program(sof)
        self.assertEqual("USB-Blaster [1-1.2]", result["cable"])
        self.assertEqual(["-c", "USB-Blaster [1-1.2]", "-m", "jtag", "-o", f"p;{sof}@1"], fake.calls[-1][-6:])
        self.assertEqual(result, json.loads((project_dir / "program.json").read_text()))
        with mock.patch.object(q, "run", FakeQuartus(project_dir, pgm_text="nothing")):
            with self.assertRaisesRegex(QuartusError, "without a success line"):
                q.program(sof, cable="USB-Blaster [1-1.2]")
        with self.assertRaisesRegex(QuartusError, "no such SOF"):
            q.program(self.tree / "missing.sof")

    def test_cli_runs_build_update_and_program(self):
        out = self.tree / "cli"
        project_dir = out / FPGA
        fake = FakeQuartus(project_dir)
        stdout = io.StringIO()
        with mock.patch.object(q, "run", fake), contextlib.redirect_stdout(stdout):
            self.assertEqual(0, q.main(["build", str(self.rom_hex), "-o", str(out)]))
            self.assertEqual(0, q.main(["update", str(FIXTURES / "demo"), str(FIXTURES / "os_stub"), "-o", str(out)]))
            self.assertEqual(0, q.main(["program", "-o", str(out), "--cable", "USB-Blaster [1-1.2]"]))
        self.assertEqual(["quartus_sh", "quartus_cdb", "quartus_asm", "quartus_pgm"],
                         [Path(c[0]).name for c in fake.calls])
        self.assertTrue((project_dir / "compile.json").exists())
        self.assertTrue((project_dir / "update.json").exists())
        self.assertTrue((project_dir / "program.json").exists())
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(2, q.main(["build", "-o", str(out)]))
        self.assertIn("exists", stderr.getvalue())


def n2t_build_error():
    from src.nand2tetris.tools.n2t_build import BuildError
    return BuildError


if __name__ == "__main__":
    unittest.main()
