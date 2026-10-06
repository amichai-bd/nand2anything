from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
import io
import json
import os
from pathlib import Path
import stat
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "tools" / "build"))

import build  # noqa: E402


class BuildToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.temp_parent = REPO_ROOT / "workdir" / "unit-tests"
        cls.temp_parent.mkdir(parents=True, exist_ok=True)

    def setUp(self) -> None:
        self.temp_directory = tempfile.TemporaryDirectory(dir=self.temp_parent)
        self.temp_path = Path(self.temp_directory.name)
        database = mock.patch.dict(os.environ, {"N2A_RUN_DB": str(self.temp_path / "runs.sqlite3")})
        database.start()
        self.addCleanup(database.stop)
        revision = mock.patch.object(build.history, "revision", return_value="test-revision")
        revision.start()
        self.addCleanup(revision.stop)

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def _write_registry(self, target: dict[str, object]) -> Path:
        registry = self.temp_path / "targets.json"
        registry.write_text(
            json.dumps({"schema_version": 2, "targets": {"unit": target}}),
            encoding="utf-8",
        )
        return registry

    def _write_fake_verilator(self, status: int = 0) -> Path:
        executable = self.temp_path / f"fake-verilator-{status}"
        executable.write_text(f"#!/bin/sh\nexit {status}\n", encoding="utf-8")
        executable.chmod(executable.stat().st_mode | stat.S_IXUSR)
        return executable

    def _cocotb_plan(
        self, output: Path, *, waves: bool = False
    ) -> build.CocotbPlan:
        target = build.load_targets(
            REPO_ROOT / "cfg" / "targets.json", REPO_ROOT
        )["cocotb_fixture"]
        return build.make_cocotb_plan(
            target,
            "test",
            sys.executable,
            "/usr/bin/verilator",
            output,
            REPO_ROOT,
            None,
            waves,
        )

    def test_public_depth_is_optional_positive_and_cocotb_only(self):
        raw = json.loads((REPO_ROOT / "cfg/targets.json").read_text())["targets"]["cocotb_fixture"]
        for value in (0, -1, True, "1"):
            with self.subTest(value=value), self.assertRaises(build.BuildError):
                build.load_targets(self._write_registry(raw | {"public_depth": value}), REPO_ROOT)
        target = build.load_targets(self._write_registry(raw | {"public_depth": 1}), REPO_ROOT)["unit"]
        plan = build.make_cocotb_plan(target, "test", sys.executable, "verilator", self.temp_path, REPO_ROOT, None, False)
        self.assertIn("--public-depth", plan.command)
        native = {k:v for k,v in raw.items() if k in build.BASE_TARGET_FIELDS}
        native["kind"] = "native"
        with self.assertRaises(build.BuildError):
            build.load_targets(self._write_registry(native | {"public_depth": 1}), REPO_ROOT)

    def test_parameters_are_optional_integer_cocotb_overrides(self):
        raw = json.loads((REPO_ROOT / "cfg/targets.json").read_text())["targets"]["cocotb_fixture"]
        for value in ({}, [], {"WIDTH": True}, {"WIDTH": "6"}, {"9WIDTH": 6}, {"WIDTH": 6.0}):
            with self.subTest(value=value), self.assertRaises(build.BuildError):
                build.load_targets(self._write_registry(raw | {"parameters": value}), REPO_ROOT)
        target = build.load_targets(self._write_registry(raw | {"parameters": {"B": 2, "A": 6}}), REPO_ROOT)["unit"]
        plan = build.make_cocotb_plan(target, "test", sys.executable, "verilator", self.temp_path, REPO_ROOT, None, False)
        index = plan.command.index("--parameter")
        self.assertEqual(plan.command[index:index + 4], ("--parameter", "A=6", "--parameter", "B=2"))
        native = {k:v for k,v in raw.items() if k in build.BASE_TARGET_FIELDS}
        native["kind"] = "native"
        with self.assertRaises(build.BuildError):
            build.load_targets(self._write_registry(native | {"parameters": {"A": 6}}), REPO_ROOT)

    def test_recording_failure_prevents_any_tool_launch(self):
        with mock.patch.object(build.history.History, "start", side_effect=sqlite3.OperationalError("full")), \
                mock.patch.object(build, "find_verilator") as discover, \
                redirect_stderr(io.StringIO()):
            status = build.main(["test", "build_fixture"], REPO_ROOT)
        self.assertEqual(status, 75)
        discover.assert_not_called()

    def test_public_failure_is_recorded_with_original_status(self):
        executable = self._write_fake_verilator(7)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            status = build.main(["--workdir", str(self.temp_path), "compile", "build_fixture",
                                 "--verilator", str(executable)], REPO_ROOT)
        self.assertEqual(status, 7)
        with build.history.History(self.temp_path / "runs.sqlite3", readonly=True) as history:
            result = history.completed("registry:build_fixture:compile")["latest"]
        self.assertEqual((result["result"], result["returncode"]), ("FAIL", 7))
        self.assertIsNotNone(result["duration"])

    def test_timescale_validation_and_plan(self):
        raw = json.loads((REPO_ROOT / "cfg/targets.json").read_text())["targets"]["cocotb_fixture"]
        for value in (None, True, 1, [], {}, "", "1ns", "1ns/2ps", "0ns/1ps",
                      "01ns/1ps", "1 ns/1ps", "1NS/1ps", "1ps/1ns", "1ns/10ns",
                      "1ns/1ps --Wall", "1ns/1ps\n"):
            with self.subTest(value=value), self.assertRaises(build.BuildError):
                build.load_targets(self._write_registry(raw | {"timescale": value}), REPO_ROOT)
        for value in ("1ns/1ps", "10ns/1ns", "100ps/10ps", "1fs/1fs", "1s/100ms"):
            with self.subTest(value=value):
                target = build.load_targets(self._write_registry(raw | {"timescale": value}), REPO_ROOT)["unit"]
                plan = build.make_cocotb_plan(target, "test", sys.executable, "verilator", self.temp_path, REPO_ROOT, None, False)
                self.assertEqual(plan.command[plan.command.index("--timescale")+1], value)
                self.assertEqual(build.parse_timescale(value), tuple(value.split("/")))
        self.assertNotIn("--timescale", self._cocotb_plan(self.temp_path).command)
        native = {k:v for k,v in raw.items() if k in build.BASE_TARGET_FIELDS}
        native["kind"] = "native"
        with self.assertRaises(build.BuildError):
            build.load_targets(self._write_registry(native | {"timescale": "1ns/1ps"}), REPO_ROOT)

    def test_loads_valid_repository_registry(self) -> None:
        targets = build.load_targets(REPO_ROOT / "cfg" / "targets.json", REPO_ROOT)

        self.assertEqual(25_000_000, targets["build_fixture"].clock_hz)
        self.assertEqual("cocotb", targets["cocotb_fixture"].kind)
        self.assertEqual(20260916, targets["cocotb_fixture"].default_seed)
        self.assertEqual("cocotb", targets["common_sync_ram"].kind)
        self.assertEqual(20, targets["common_sync_ram"].default_seed)
        self.assertEqual(16, targets["common_sync_ram"].max_cycles)
        self.assertEqual(200_000_000, targets["n2d_doom_system"].max_cycles)
        self.assertEqual(
            "n2a_sync_ram_invalid_addr_width_fixture",
            targets["common_sync_ram_invalid_addr_width"].top,
        )
        self.assertEqual(
            "n2a_sync_ram_invalid_data_width_fixture",
            targets["common_sync_ram_invalid_data_width"].top,
        )
        self.assertEqual(
            "n2a_sync_ram_invalid_depth_fixture",
            targets["common_sync_ram_invalid_depth"].top,
        )
        self.assertEqual(
            "n2a_sync_ram_invalid_min_depth_fixture",
            targets["common_sync_ram_invalid_min_depth"].top,
        )
        self.assertEqual("cocotb", targets["common_uart_byte_phy"].kind)
        self.assertEqual(8, targets["common_uart_byte_phy"].default_seed)
        self.assertEqual(2_304, targets["common_uart_byte_phy"].max_cycles)
        self.assertEqual(
            "src.common.dv.uart.test_uart_byte_phy",
            targets["common_uart_byte_phy"].test_module,
        )
        self.assertEqual("cocotb", targets["common_rv32_regfile"].kind)
        self.assertEqual(192, targets["common_rv32_regfile"].max_cycles)
        self.assertEqual(
            "src.common.dv.riscv.test_rv32_regfile",
            targets["common_rv32_regfile"].test_module,
        )
        self.assertEqual("cocotb", targets["common_vga_timing"].kind)
        self.assertEqual(9, targets["common_vga_timing"].default_seed)
        self.assertEqual(49, targets["common_vga_timing"].max_cycles)
        self.assertEqual(
            "src.common.dv.vga.test_vga_timing",
            targets["common_vga_timing"].test_module,
        )
        self.assertEqual(
            "n2a_vga_timing",
            targets["common_vga_timing_640x480"].top,
        )
        self.assertEqual(
            "n2a_vga_timing_invalid_horizontal_fixture",
            targets["common_vga_timing_invalid_horizontal"].top,
        )
        self.assertEqual(
            "n2a_vga_timing_invalid_vertical_fixture",
            targets["common_vga_timing_invalid_vertical"].top,
        )
        self.assertEqual(
            "n2a_vga_timing_invalid_h_width_fixture",
            targets["common_vga_timing_invalid_h_width"].top,
        )
        self.assertEqual(
            "n2a_vga_timing_invalid_v_width_fixture",
            targets["common_vga_timing_invalid_v_width"].top,
        )

    def test_rejects_source_path_escape(self) -> None:
        registry = self._write_registry(
            {
                "kind": "native",
                "description": "invalid",
                "top": "unit",
                "sources": ["../outside.sv"],
                "clock_hz": 25_000_000,
                "timeout_seconds": 1,
            }
        )

        with self.assertRaisesRegex(build.BuildError, "repository-relative"):
            build.load_targets(registry, REPO_ROOT)

    def test_plan_is_deterministic_and_non_mutating(self) -> None:
        output = self.temp_path / "planned-output"
        arguments = [
            "--workdir",
            str(output),
            "plan",
            "build_fixture",
            "--action",
            "test",
        ]

        first_stdout = io.StringIO()
        with redirect_stdout(first_stdout):
            first_status = build.main(arguments, REPO_ROOT)
        second_stdout = io.StringIO()
        with redirect_stdout(second_stdout):
            second_status = build.main(arguments, REPO_ROOT)

        self.assertEqual(0, first_status)
        self.assertEqual(0, second_status)
        self.assertEqual(first_stdout.getvalue(), second_stdout.getvalue())
        self.assertIn("--Wall", first_stdout.getvalue())
        self.assertFalse(output.exists())

    def test_cocotb_plan_has_deterministic_defaults_and_is_non_mutating(self) -> None:
        output = self.temp_path / "cocotb-plan"
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            status = build.main(
                [
                    "--workdir",
                    str(output),
                    "plan",
                    "cocotb_fixture",
                    "--action",
                    "test",
                ],
                REPO_ROOT,
            )

        self.assertEqual(0, status)
        self.assertIn("kind: cocotb", stdout.getvalue())
        self.assertIn("seed: 20260916", stdout.getvalue())
        self.assertIn("max_cycles: 12", stdout.getvalue())
        self.assertIn("waves: off", stdout.getvalue())
        self.assertFalse(output.exists())

    def test_cocotb_plan_accepts_seed_and_waves_overrides(self) -> None:
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            status = build.main(
                [
                    "plan",
                    "cocotb_fixture",
                    "--seed",
                    "7",
                    "--waves",
                ],
                REPO_ROOT,
            )

        self.assertEqual(0, status)
        self.assertIn("seed: 7", stdout.getvalue())
        self.assertIn("waves: on", stdout.getvalue())

    def test_missing_cocotb_is_actionable_and_does_not_create_output(self) -> None:
        output = self.temp_path / "missing-cocotb-output"
        stderr = io.StringIO()
        with mock.patch.object(build.importlib.util, "find_spec", return_value=None):
            with redirect_stderr(stderr):
                status = build.main(
                    [
                        "--workdir",
                        str(output),
                        "test",
                        "cocotb_fixture",
                        "--verilator",
                        str(self._write_fake_verilator()),
                    ],
                    REPO_ROOT,
                )

        self.assertEqual(2, status)
        self.assertIn("cocotb is not installed", stderr.getvalue())
        self.assertIn("requirements-dv.txt", stderr.getvalue())
        self.assertFalse(output.exists())

    def test_verilator_environment_override_is_supported(self) -> None:
        executable = self._write_fake_verilator()
        with mock.patch.dict(build.os.environ, {"VERILATOR": str(executable)}):
            self.assertEqual(str(executable), build.find_verilator(None))

    def test_cocotb_adapter_uses_current_sources_api(self) -> None:
        driver = (REPO_ROOT / "tools" / "build" / "cocotb_driver.py").read_text(
            encoding="utf-8"
        )

        self.assertIn("sources=sources", driver)
        self.assertNotIn("verilog_sources", driver)

    def test_cocotb_rejects_nested_symlink_output_escape(self) -> None:
        output = self.temp_path / "cocotb-symlink-output"
        output.mkdir()
        (output / "cocotb").symlink_to(
            REPO_ROOT / "tools", target_is_directory=True
        )

        with self.assertRaisesRegex(build.BuildError, "escapes the repository workdir"):
            self._cocotb_plan(output)

    def test_cocotb_disables_bytecode_for_symlinked_pycache_probe(self) -> None:
        plan = self._cocotb_plan(self.temp_path / "cocotb-pycache-probe")
        plan.output_dir.mkdir(parents=True)
        probe_module = self.temp_path / "bytecode_probe_module.py"
        probe_module.write_text("VALUE = 1\n", encoding="utf-8")
        with tempfile.TemporaryDirectory() as external_directory:
            external = Path(external_directory)
            (plan.output_dir / "pycache").symlink_to(
                external, target_is_directory=True
            )
            script = (
                "import pathlib,sys; "
                f"sys.path.insert(0, {str(self.temp_path)!r}); "
                "import bytecode_probe_module; "
                f"b=pathlib.Path({str(plan.binary_path)!r}); "
                "b.parent.mkdir(parents=True,exist_ok=True); "
                "b.write_text('fresh'); b.chmod(0o700); "
                f"r=pathlib.Path({str(plan.results_path)!r}); "
                "r.parent.mkdir(parents=True,exist_ok=True); "
                "r.write_text('<testsuite tests=\"1\" failures=\"0\"/>')"
            )
            plan = replace(plan, command=(sys.executable, "-c", script))

            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                status = build.run_cocotb_plan(
                    plan, REPO_ROOT, "/usr/bin/verilator"
                )

            self.assertEqual(0, status)
            self.assertEqual([], list(external.iterdir()))

    def test_cocotb_rejects_wave_symlink_escape_before_execution(self) -> None:
        output = self.temp_path / "cocotb-wave-symlink"
        wave = output / "cocotb" / "cocotb_fixture" / "test" / "dump.vcd"
        wave.parent.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as external_directory:
            sentinel = Path(external_directory) / "outside.vcd"
            sentinel.write_text("sentinel", encoding="utf-8")
            wave.symlink_to(sentinel)
            process = mock.Mock()
            process.wait.return_value = 0
            with mock.patch.object(build, "require_cocotb"):
                with mock.patch.object(
                    build.subprocess, "Popen", return_value=process
                ) as popen:
                    with redirect_stderr(io.StringIO()):
                        status = build.main(
                            [
                                "--workdir",
                                str(output),
                                "test",
                                "cocotb_fixture",
                                "--waves",
                                "--verilator",
                                str(self._write_fake_verilator()),
                            ],
                            REPO_ROOT,
                        )

            self.assertEqual(2, status)
            self.assertEqual("sentinel", sentinel.read_text(encoding="utf-8"))
            popen.assert_not_called()

    def test_cocotb_waves_require_a_fresh_regular_artifact(self) -> None:
        plan = self._cocotb_plan(
            self.temp_path / "cocotb-stale-wave", waves=True
        )
        plan.wave_path.parent.mkdir(parents=True)
        plan.wave_path.write_text("stale", encoding="utf-8")

        def create_non_wave_artifacts(*args, **kwargs):
            plan.binary_path.parent.mkdir(parents=True, exist_ok=True)
            plan.binary_path.write_text("fresh", encoding="utf-8")
            plan.binary_path.chmod(plan.binary_path.stat().st_mode | stat.S_IXUSR)
            plan.results_path.parent.mkdir(parents=True, exist_ok=True)
            plan.results_path.write_text("results", encoding="utf-8")
            process = mock.Mock()
            process.wait.return_value = 0
            return process

        with mock.patch.object(
            build.subprocess, "Popen", side_effect=create_non_wave_artifacts
        ):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                status = build.run_cocotb_plan(
                    plan, REPO_ROOT, "/usr/bin/verilator"
                )

        self.assertEqual(1, status)
        self.assertFalse(plan.wave_path.exists())

    def test_cocotb_zero_exit_without_artifact_fails(self) -> None:
        plan = self._cocotb_plan(self.temp_path / "cocotb-no-artifact")
        process = mock.Mock()
        process.wait.return_value = 0
        with mock.patch.object(build.subprocess, "Popen", return_value=process):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                status = build.run_cocotb_plan(plan, REPO_ROOT, "/usr/bin/verilator")

        self.assertEqual(1, status)
        self.assertFalse(plan.binary_path.exists())

    def test_cocotb_stale_artifact_cannot_satisfy_action(self) -> None:
        plan = self._cocotb_plan(self.temp_path / "cocotb-stale-artifact")
        plan.binary_path.parent.mkdir(parents=True)
        plan.binary_path.write_text("stale", encoding="utf-8")
        plan.binary_path.chmod(plan.binary_path.stat().st_mode | stat.S_IXUSR)
        process = mock.Mock()
        process.wait.return_value = 0
        with mock.patch.object(build.subprocess, "Popen", return_value=process):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                status = build.run_cocotb_plan(plan, REPO_ROOT, "/usr/bin/verilator")

        self.assertEqual(1, status)
        self.assertFalse(plan.binary_path.exists())

    def test_cocotb_wall_timeout_is_bounded_and_nonzero(self) -> None:
        plan = self._cocotb_plan(self.temp_path / "cocotb-timeout")
        process = mock.Mock(pid=1234)
        process.wait.side_effect = [
            build.subprocess.TimeoutExpired(plan.command, plan.target.timeout_seconds),
            0,
        ]
        stderr = io.StringIO()
        with mock.patch.object(build.subprocess, "Popen", return_value=process):
            with mock.patch.object(build.os, "killpg") as killpg:
                with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
                    status = build.run_cocotb_plan(
                        plan, REPO_ROOT, "/usr/bin/verilator"
                    )

        self.assertEqual(124, status)
        killpg.assert_called_once_with(1234, build.signal.SIGTERM)
        self.assertIn("not an acceptance limit", stderr.getvalue())
        self.assertIn("--timeout-seconds", stderr.getvalue())

    def test_timeout_override_replaces_recommended_bound(self) -> None:
        args = build.create_parser().parse_args(
            ["test", "build_fixture", "--timeout-seconds", "900"])
        self.assertEqual(900, args.timeout_seconds)
        for bad in ("0", "-5"):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                build.create_parser().parse_args(
                    ["compile", "build_fixture", "--timeout-seconds", bad])
        seen = []
        with mock.patch.object(build, "run_plan",
                               side_effect=lambda plan, root: seen.append(plan) or 0):
            with mock.patch.object(build, "find_verilator", return_value="/usr/bin/verilator"):
                with redirect_stdout(io.StringIO()):
                    status = build.main(["--workdir", str(self.temp_path), "compile",
                                         "build_fixture", "--timeout-seconds", "900"], REPO_ROOT)
        self.assertEqual(0, status)
        self.assertEqual(900, seen[0].target.timeout_seconds)

    def test_unknown_target_is_actionable_and_nonzero(self) -> None:
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            status = build.main(["plan", "missing"], REPO_ROOT)

        self.assertEqual(2, status)
        self.assertIn("unknown target 'missing'", stderr.getvalue())
        self.assertIn("build_fixture", stderr.getvalue())

    def test_missing_verilator_is_actionable_and_nonzero(self) -> None:
        output = self.temp_path / "missing-tool-output"
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            status = build.main(
                [
                    "--workdir",
                    str(output),
                    "compile",
                    "build_fixture",
                    "--verilator",
                    str(self.temp_path / "not-verilator"),
                ],
                REPO_ROOT,
            )

        self.assertEqual(2, status)
        self.assertIn("pass --verilator /path/to/verilator", stderr.getvalue())
        self.assertIn("set VERILATOR", stderr.getvalue())
        self.assertFalse(output.exists())

    def test_compile_propagates_verilator_exit_status(self) -> None:
        fake_verilator = self._write_fake_verilator(7)
        stderr = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            status = build.main(
                [
                    "--workdir",
                    str(self.temp_path / "failure-output"),
                    "compile",
                    "build_fixture",
                    "--verilator",
                    str(fake_verilator),
                ],
                REPO_ROOT,
            )

        self.assertEqual(7, status)
        self.assertIn("status 7", stderr.getvalue())

    def test_rejects_nested_symlink_output_escape(self) -> None:
        output = self.temp_path / "symlink-output"
        output.mkdir()
        (output / "verilator").symlink_to(
            REPO_ROOT / "tools", target_is_directory=True
        )
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            status = build.main(
                [
                    "--workdir",
                    str(output),
                    "compile",
                    "build_fixture",
                    "--verilator",
                    str(self._write_fake_verilator()),
                ],
                REPO_ROOT,
            )

        self.assertEqual(2, status)
        self.assertIn("escapes the repository workdir", stderr.getvalue())
        self.assertFalse((REPO_ROOT / "tools" / "build_fixture").exists())

    def test_zero_exit_without_artifact_fails(self) -> None:
        output = self.temp_path / "no-artifact-output"
        stderr = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            status = build.main(
                [
                    "--workdir",
                    str(output),
                    "compile",
                    "build_fixture",
                    "--verilator",
                    str(self._write_fake_verilator()),
                ],
                REPO_ROOT,
            )

        binary = (
            output / "verilator" / "build_fixture" / "obj" / "build_fixture_sim"
        )
        self.assertEqual(1, status)
        self.assertIn("did not produce the expected executable", stderr.getvalue())
        self.assertFalse(binary.exists())

    def test_stale_artifact_cannot_satisfy_compile(self) -> None:
        output = self.temp_path / "stale-artifact-output"
        binary = (
            output / "verilator" / "build_fixture" / "obj" / "build_fixture_sim"
        )
        binary.parent.mkdir(parents=True)
        binary.write_text("stale", encoding="utf-8")
        binary.chmod(binary.stat().st_mode | stat.S_IXUSR)
        stderr = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(stderr):
            status = build.main(
                [
                    "--workdir",
                    str(output),
                    "compile",
                    "build_fixture",
                    "--verilator",
                    str(self._write_fake_verilator()),
                ],
                REPO_ROOT,
            )

        self.assertEqual(1, status)
        self.assertIn("did not produce the expected executable", stderr.getvalue())
        self.assertFalse(binary.exists())


    def test_actions_use_mandatory_sqlite_not_legacy_json(self) -> None:
        fake = self._write_fake_verilator(7)
        workdir = self.temp_path / "record-output"
        argv = ["--workdir", str(workdir), "compile", "build_fixture", "--verilator", str(fake)]
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(build.main(argv, REPO_ROOT), 7)
        with build.history.History(self.temp_path / "runs.sqlite3", readonly=True) as db:
            row = db.completed("registry:build_fixture:compile")["latest"]
            self.assertEqual((row["result"], row["returncode"]), ("FAIL", 7))
        self.assertFalse((workdir / "dashboard/runs").exists())
        with mock.patch.object(build, "run_plan", side_effect=AssertionError("must not execute")):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(build.main(["--no-record", *argv], REPO_ROOT), 2)
        with mock.patch.object(build.history, "record_action", side_effect=build.history.RecordingError("disk full")):
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(build.main(argv, REPO_ROOT), 75)


if __name__ == "__main__":
    unittest.main()
