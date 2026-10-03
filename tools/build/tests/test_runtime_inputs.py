"""Builder tests for the cocotb-only `runtime_inputs` field.

The field names repository-relative regular files that the test action
copies byte-for-byte into the target's private test directory (the
simulator's working directory) under their basenames before launch, and
records source and staged SHA-256 in runtime_inputs.json. These tests pin
the load-time guards, the read-only plan, the exact staging and the
symlink rejections without a simulator.
"""
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / "tools" / "build"))
import build  # noqa: E402

IMAGE = "src/common/dv/memory/rom_images/rom_16x8.hex"
IMAGE_4096 = "src/common/dv/memory/rom_images/rom_4096x32.hex"


class RuntimeInputsTests(unittest.TestCase):
    def setUp(self) -> None:
        (REPO_ROOT / "workdir").mkdir(exist_ok=True)
        self.temp_directory = tempfile.TemporaryDirectory(dir=REPO_ROOT / "workdir")
        self.temp_path = Path(self.temp_directory.name)
        self.raw = json.loads((REPO_ROOT / "cfg/targets.json").read_text())["targets"]["cocotb_fixture"]

    def tearDown(self) -> None:
        self.temp_directory.cleanup()

    def _load(self, target: dict) -> build.Target:
        registry = self.temp_path / "targets.json"
        registry.write_text(json.dumps({"schema_version": 2, "targets": {"unit": target}}))
        return build.load_targets(registry, REPO_ROOT)["unit"]

    def _plan(self, target: build.Target, output: Path, action: str = "test") -> build.CocotbPlan:
        return build.make_cocotb_plan(target, action, sys.executable, "/usr/bin/verilator",
                                      output, REPO_ROOT, None, False)

    def test_default_targets_have_no_runtime_inputs_except_rom_images(self):
        targets = build.load_targets(REPO_ROOT / "cfg/targets.json", REPO_ROOT)
        with_inputs = {name: target.runtime_inputs for name, target in targets.items() if target.runtime_inputs}
        # The common ROM contracts bind their exact checked-in images.
        self.assertEqual({name: with_inputs.get(name) for name in
                          ("common_rom_16x8", "common_rom_intel_stub", "common_rom_4096x32")}, {
            "common_rom_16x8": (IMAGE,),
            "common_rom_intel_stub": (IMAGE,),
            "common_rom_4096x32": (IMAGE_4096,),
        })
        # Project ROM consumers may add their own images, but a runtime input is
        # only ever a checked-in ROM image, never another kind of file.
        for name, inputs in with_inputs.items():
            for path in inputs:
                with self.subTest(target=name, path=path):
                    self.assertEqual((Path(path).parent.name, Path(path).suffix), ("rom_images", ".hex"))
                    self.assertTrue((REPO_ROOT / path).is_file())
        for name, target in targets.items():
            if not target.runtime_inputs:
                plan = self._plan(target, self.temp_path / name) if target.kind == "cocotb" else None
                if plan is not None:
                    self.assertEqual(plan.runtime_inputs, ())
                    self.assertIsNone(plan.runtime_manifest)

    def test_native_rejects_field(self):
        native = {k: v for k, v in self.raw.items() if k in build.BASE_TARGET_FIELDS}
        native["kind"] = "native"
        with self.assertRaisesRegex(build.BuildError, "cocotb-only"):
            self._load(native | {"runtime_inputs": [IMAGE]})
        with self.assertRaisesRegex(build.BuildError, "cocotb-only"):
            self._load(native | {"runtime_inputs": []})

    def test_invalid_inputs_are_rejected_at_load(self):
        link_dir = self.temp_path / "link-dir"
        link_dir.symlink_to(REPO_ROOT / "src/common/dv/memory/rom_images", target_is_directory=True)
        link_file = self.temp_path / "link.hex"
        link_file.symlink_to(REPO_ROOT / IMAGE)
        rel = lambda p: p.relative_to(REPO_ROOT).as_posix()
        cases = {
            "not a list": ("must be a list", IMAGE),
            "non-string": ("non-string", [7]),
            "missing": ("not a regular repository file", ["src/common/dv/memory/rom_images/none.hex"]),
            "directory": ("not a regular repository file", ["src/common/dv/memory/rom_images"]),
            "escape": ("repository-relative", ["../etc/passwd"]),
            "absolute": ("repository-relative", [str(REPO_ROOT / IMAGE)]),
            "symlink dir component": ("symbolic-link component", [rel(link_dir) + "/rom_16x8.hex"]),
            "symlink file": ("symbolic-link component", [rel(link_file)]),
            "duplicate": ("listed twice", [IMAGE, IMAGE]),
            "basename collision": ("collide on basename", [IMAGE, rel(self.temp_path / "rom_16x8.hex")]),
            "reserved results": ("reserved basename", [rel(self.temp_path / "results.xml")]),
            "reserved wave": ("reserved basename", [rel(self.temp_path / "dump.vcd")]),
            "reserved manifest": ("reserved basename", [rel(self.temp_path / "runtime_inputs.json")]),
        }
        for name in ("rom_16x8.hex", "results.xml", "dump.vcd", "runtime_inputs.json"):
            (self.temp_path / name).write_bytes(b"x\n")
        for name, (message, value) in cases.items():
            with self.subTest(case=name):
                with self.assertRaisesRegex(build.BuildError, message):
                    self._load(self.raw | {"runtime_inputs": value})

    def test_plan_is_read_only_and_names_destination(self):
        target = self._load(self.raw | {"runtime_inputs": [IMAGE]})
        output = self.temp_path / "plan-only"
        plan = self._plan(target, output)
        self.assertEqual(plan.runtime_inputs, ((IMAGE, plan.test_dir / "rom_16x8.hex"),))
        self.assertEqual(plan.runtime_manifest, plan.test_dir / "runtime_inputs.json")
        rendered = build.render_cocotb_plan(plan, REPO_ROOT)
        self.assertIn(f"runtime_input: {IMAGE} -> ", rendered)
        self.assertFalse(output.exists())
        compile_plan = self._plan(target, output, "compile")
        self.assertNotIn("runtime_input:", build.render_cocotb_plan(compile_plan, REPO_ROOT))
        self.assertFalse(output.exists())

    def _run_with_fake_success(self, plan: build.CocotbPlan) -> int:
        script = (
            "import pathlib; "
            f"b=pathlib.Path({str(plan.binary_path)!r}); b.parent.mkdir(parents=True,exist_ok=True); "
            "b.write_text('fresh'); b.chmod(0o700); "
            f"r=pathlib.Path({str(plan.results_path)!r}); r.parent.mkdir(parents=True,exist_ok=True); "
            "r.write_text('<testsuite tests=\"1\" failures=\"0\"/>')"
        )
        plan = replace(plan, command=(sys.executable, "-c", script))
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return build.run_cocotb_plan(plan, REPO_ROOT, "/usr/bin/verilator")

    def test_test_action_stages_exact_bytes_and_hashes(self):
        target = self._load(self.raw | {"runtime_inputs": [IMAGE, IMAGE_4096]})
        plan = self._plan(target, self.temp_path / "stage")
        # A stale regular file at a destination is replaced, never trusted.
        plan.test_dir.mkdir(parents=True)
        (plan.test_dir / "rom_16x8.hex").write_bytes(b"stale\n")
        self.assertEqual(0, self._run_with_fake_success(plan))
        for source, destination in plan.runtime_inputs:
            data = (REPO_ROOT / source).read_bytes()
            self.assertEqual(destination.read_bytes(), data)
            self.assertFalse(destination.is_symlink())
        manifest = json.loads(plan.runtime_manifest.read_text())
        self.assertEqual(manifest["target"], "unit")
        self.assertEqual(
            manifest["runtime_inputs"],
            [
                {
                    "source": source,
                    "basename": destination.name,
                    "source_sha256": hashlib.sha256((REPO_ROOT / source).read_bytes()).hexdigest(),
                    "staged_sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
                    "bytes": len((REPO_ROOT / source).read_bytes()),
                }
                for source, destination in plan.runtime_inputs
            ],
        )

    def test_compile_action_does_not_stage(self):
        target = self._load(self.raw | {"runtime_inputs": [IMAGE]})
        plan = self._plan(target, self.temp_path / "compile-only", "compile")
        script = (
            "import pathlib; "
            f"b=pathlib.Path({str(plan.binary_path)!r}); b.parent.mkdir(parents=True,exist_ok=True); "
            "b.write_text('fresh'); b.chmod(0o700)"
        )
        plan = replace(plan, command=(sys.executable, "-c", script))
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(0, build.run_cocotb_plan(plan, REPO_ROOT, "/usr/bin/verilator"))
        self.assertFalse((plan.test_dir / "rom_16x8.hex").exists())
        self.assertFalse((plan.test_dir / "runtime_inputs.json").exists())

    def test_symlink_destination_is_rejected_before_copy(self):
        target = self._load(self.raw | {"runtime_inputs": [IMAGE]})
        plan = self._plan(target, self.temp_path / "symlink-dest")
        plan.test_dir.mkdir(parents=True)
        with tempfile.TemporaryDirectory() as external:
            sentinel = Path(external) / "sentinel.hex"
            sentinel.write_bytes(b"outside\n")
            (plan.test_dir / "rom_16x8.hex").symlink_to(sentinel)
            with self.assertRaisesRegex(build.BuildError, "escapes the repository workdir|symbolic-link component"):
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    build.run_cocotb_plan(plan, REPO_ROOT, "/usr/bin/verilator")
            self.assertEqual(sentinel.read_bytes(), b"outside\n")

    def test_nested_symlink_test_directory_is_rejected(self):
        target = self._load(self.raw | {"runtime_inputs": [IMAGE]})
        output = self.temp_path / "nested"
        (output / "cocotb" / "unit").mkdir(parents=True)
        with tempfile.TemporaryDirectory() as external:
            (output / "cocotb" / "unit" / "test").symlink_to(external, target_is_directory=True)
            with self.assertRaisesRegex(build.BuildError, "escapes the repository workdir|symbolic-link component"):
                self._plan(target, output)
            self.assertEqual([], os.listdir(external))

    def test_source_under_target_output_is_refused_at_plan_time(self):
        output = self.temp_path / "aliased"
        test_dir = output / "cocotb" / "unit" / "test"
        test_dir.mkdir(parents=True)
        aliased = test_dir / "image.hex"
        aliased.write_bytes(b"precious\n")
        target = self._load(self.raw | {"runtime_inputs": [aliased.relative_to(REPO_ROOT).as_posix()]})
        with self.assertRaisesRegex(build.BuildError, "lies under the target output directory"):
            self._plan(target, output)
        # Another target's output may stage from anywhere else below workdir.
        self._plan(target, self.temp_path / "other")
        self.assertEqual(aliased.read_bytes(), b"precious\n")
        self.assertFalse((test_dir / "runtime_inputs.json").exists())

    def test_source_changed_after_plan_is_refused_with_no_partial_staging(self):
        editable = self.temp_path / "late.hex"
        editable.write_bytes(b"late\n")
        target = self._load(self.raw | {"runtime_inputs": [IMAGE, editable.relative_to(REPO_ROOT).as_posix()]})
        plan = self._plan(target, self.temp_path / "late-change")
        editable.unlink()
        with tempfile.TemporaryDirectory() as external:
            outside = Path(external) / "outside.hex"
            outside.write_bytes(b"outside\n")
            editable.symlink_to(outside)
            process = mock.Mock()
            process.wait.return_value = 0
            with mock.patch.object(build.subprocess, "Popen", return_value=process) as popen:
                with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                    self.assertEqual(1, build.run_cocotb_plan(plan, REPO_ROOT, "/usr/bin/verilator"))
                popen.assert_not_called()
        # The valid first input was not copied either: preflight covers all inputs.
        self.assertFalse((plan.test_dir / "rom_16x8.hex").exists())
        self.assertFalse(plan.runtime_manifest.exists())

    def test_missing_source_at_run_time_fails_closed(self):
        target = self._load(self.raw | {"runtime_inputs": [IMAGE]})
        plan = self._plan(target, self.temp_path / "vanished")
        plan = replace(plan, runtime_inputs=(("workdir/does-not-exist.hex", plan.runtime_inputs[0][1]),))
        process = mock.Mock()
        process.wait.return_value = 0
        with mock.patch.object(build.subprocess, "Popen", return_value=process) as popen:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(1, build.run_cocotb_plan(plan, REPO_ROOT, "/usr/bin/verilator"))
            popen.assert_not_called()
        self.assertFalse(plan.runtime_manifest.exists())


if __name__ == "__main__":
    unittest.main()
