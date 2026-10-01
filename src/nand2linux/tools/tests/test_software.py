"""Canonical recipe selection (#102): one config loader, no profile selector; compiler/network gateways stay mocked."""
import hashlib
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from src.nand2linux.tools import linux_software as sw

PIN = "51153b3fedb5da03ce9d74f95d742221b4774d0df4d45cf44d89e49c1b6da8b7"  # n2l-hostd adds its xxHash32 and Inbox check sources
FORMER_RECIPE_PIN = "313dca05673021f6dddbc4b6dd8e2547b603145e3f09663f62e884f0f8557b37"
# sha256 of json.dumps(sort_keys=True) of the former `profile_config('cached')` composition at 283fefa.
FORMER_CACHED_COMPOSITION = "d6ca131929ff3acf8ced530bbd762fea97e4ef07565d8f35b3c6f421179c5325"


class CanonicalSoftwareTests(unittest.TestCase):
    def test_config_equals_the_former_cached_composition_exactly(self):
        cfg = sw.config()
        platform = json.loads(sw.CONFIG.read_text())
        recipe = json.loads(sw.RECIPE_CONFIG.read_text())
        # Single owners: platform.json facts (clocks, pins, tools, map); software.json recipe digest and downloads.
        for key in ("tools", "ram_base", "ram_bytes", "firmware", "kernel", "dtb", "clock_hz", "uart_clock_hz"):
            self.assertEqual(cfg[key], platform[key])
        self.assertNotIn("inputs_sha256", platform["buildroot"], "the flat recipe digest retired with its tree")
        self.assertEqual(set(recipe), {"buildroot", "opensbi", "downloads"})
        self.assertEqual(cfg["buildroot"], platform["buildroot"] | recipe["buildroot"])
        self.assertEqual(cfg["downloads"], recipe["downloads"])
        self.assertEqual((cfg["clock_hz"], cfg["uart_clock_hz"]), (12500000, 200000000))
        self.assertEqual(cfg["opensbi"], platform["opensbi"] | recipe["opensbi"])
        former = dict(cfg, display_downloads=cfg["downloads"], profile="cached")
        # The intentional #74 driver update changes only the current recipe.
        # Keep the historical whole-composition proof tied to its original pin.
        former["buildroot"] = dict(cfg["buildroot"], inputs_sha256=FORMER_RECIPE_PIN)
        former["opensbi"] = platform["opensbi"]
        del former["downloads"]
        self.assertEqual(hashlib.sha256(json.dumps(former, sort_keys=True).encode()).hexdigest(), FORMER_CACHED_COMPOSITION)
        self.assertNotIn("profile", cfg)
        self.assertNotIn("inputs", cfg["buildroot"])
        self.assertEqual(cfg["buildroot"]["inputs_sha256"], PIN)
        self.assertEqual(len(cfg["downloads"]), 20)

    def test_canonical_recipe_tree_is_pinned_and_fully_tracked(self):
        cfg = sw.config()
        self.assertEqual(cfg["buildroot"]["inputs_sha256"], PIN)
        self.assertEqual(sw.tree_hash(sw.RECIPE), PIN)
        tracked = subprocess.check_output(["git", "ls-files", "-z", "."], cwd=sw.RECIPE).split(b"\0")
        tracked = sorted(p.decode() for p in tracked if p)
        walked = sorted(p.relative_to(sw.RECIPE).as_posix() for p in sw.RECIPE.rglob("*") if p.is_file())
        self.assertEqual(walked, tracked, "the generic tree digest covers exactly the tracked recipe")
        self.assertEqual(len(tracked), 43)
        # The digest ignores file modes; overlay executables must be tracked executable.
        modes = subprocess.check_output(["git", "ls-files", "-s", "rootfs_overlay/usr/bin"], cwd=sw.RECIPE).decode().split("\n")
        self.assertEqual(sorted(line.split("\t")[1].rsplit("/", 1)[1] for line in modes if line.startswith("100755 ")),
                         ["n2l-files-preflight", "n2l-run-check", "vga-dump"])

    def test_generic_tree_digest_is_the_only_recipe_identity(self):
        # The canonical pin is the generic walk digest; there is no inventory closure or profile API.
        for name in ("profile_config", "external_tree", "recipe_identity", "has_inventory", "assemble", "check_map", "EXTERNAL"):
            self.assertFalse(hasattr(sw, name), name)
        with tempfile.TemporaryDirectory(dir=sw.ROOT / "workdir") as tmp:
            root = Path(tmp) / "recipe"
            (root / "package").mkdir(parents=True)
            (root / "linux.config").write_text("CONFIG_VT=y\n")
            (root / "package/p.mk").write_text("all:\n")
            digest = sw.tree_hash(root)
            (root / "package/p.mk").write_text("all: x\n")
            self.assertNotEqual(sw.tree_hash(root), digest)

    def test_bad_recipe_fails_before_artifact_read(self):
        cfg = sw.config()
        with tempfile.TemporaryDirectory(dir=sw.ROOT / "workdir") as tmp:
            path = Path(tmp)
            (path / "manifest.json").write_text('{"commit":"' + cfg["buildroot"]["commit"] + '"}')
            with self.assertRaisesRegex(ValueError, "identity"):
                sw.validate_cache("buildroot", path, cfg)

    def test_output_and_jobs_reject_before_build(self):
        cfg = sw.config()
        with patch.object(sw, "run", side_effect=AssertionError("no tool")):
            for jobs in (0, 3):
                with self.assertRaises(ValueError):
                    sw.build("buildroot", sw.ROOT / "workdir/canonical-unused", cfg, jobs, 7200, "unused", offline=True)
            with self.assertRaises(ValueError):
                sw.preflight_output(Path("/tmp/outside-canonical"), "build", "buildroot", cfg)
            with tempfile.TemporaryDirectory(dir=sw.ROOT / "workdir") as tmp:
                with self.assertRaisesRegex(ValueError, "prepared pinned source"):
                    sw.build("buildroot", Path(tmp) / "fresh", cfg, 2, 7200, "unused", offline=True)

    OWNED = {
        ("import-cache", "opensbi"): ["opensbi/fw_jump.bin", "opensbi/fw_jump.elf", "opensbi/build.json"],
        ("import-cache", "buildroot"): ["buildroot/Image", "buildroot/vmlinux", "buildroot/rootfs.cpio", "buildroot/linux.config",
                                        "buildroot/buildroot.config", "buildroot/manifest.json", "buildroot/font_8x16.c",
                                        "buildroot/font-reference.bin", "buildroot/busybox.config"],
        ("build", "opensbi"): ["opensbi/build.json", "opensbi-fetch.log", "opensbi-build.log",
                               "opensbi-build/platform/generic/firmware/fw_jump.bin"],
        ("build", "buildroot"): ["buildroot/manifest.json", "buildroot-fetch.log", "buildroot-build.log", "buildroot-configure.log",
                                 "buildroot-build/.config", "buildroot-build/images/Image", "buildroot-external"],
    }

    def assert_no_mutation(self, action):
        from contextlib import ExitStack
        with ExitStack() as stack:
            guards = [stack.enter_context(patch.object(obj, name, side_effect=AssertionError("mutation reached before rejection")))
                      for obj, name in ((Path, "mkdir"), (Path, "write_text"), (Path, "write_bytes"),
                                        (sw.shutil, "copyfile"), (sw.shutil, "copytree"), (sw, "run"), (sw.subprocess, "Popen"))]
            with self.assertRaisesRegex(ValueError, "never reused or deleted"):
                action()
            for guard in guards:
                guard.assert_not_called()

    def test_existing_action_owned_artifacts_logs_and_manifests_are_refused_before_any_write(self):
        cfg = sw.config()
        actions = {"import-cache": lambda kind, out: sw.import_cache(kind, self.opensbi_source, out, cfg) if kind == "opensbi"
                   else sw.import_cache(kind, out / "absent-source", out, cfg),
                   "build": lambda kind, out: sw.build(kind, out, cfg, 2, 1, "unused", offline=True)}
        with tempfile.TemporaryDirectory(dir=sw.ROOT / "workdir") as tmp:
            self.opensbi_source = Path(tmp) / "cache"
            self.opensbi_source.mkdir()
            for (action, kind), relatives in self.OWNED.items():
                for relative in relatives:
                    with self.subTest(action=action, kind=kind, path=relative), tempfile.TemporaryDirectory(dir=tmp) as temp:
                        out = Path(temp) / "out"
                        node = out / relative
                        node.parent.mkdir(parents=True)
                        if relative == "buildroot-external":
                            node.mkdir(); sentinel = node / "Config.in"
                        else:
                            sentinel = node
                        sentinel.write_bytes(b"sentinel")
                        before = sorted(p.relative_to(out).as_posix() for p in out.rglob("*"))
                        self.assert_no_mutation(lambda: actions[action](kind, out))
                        self.assertEqual(sentinel.read_bytes(), b"sentinel")
                        self.assertEqual(sorted(p.relative_to(out).as_posix() for p in out.rglob("*")), before)

    def test_prepared_inputs_may_pre_exist_but_logs_are_created_exclusively(self):
        with tempfile.TemporaryDirectory(dir=sw.ROOT / "workdir") as tmp:
            out = Path(tmp) / "out"
            for name in ("downloads", "opensbi-build", "buildroot-build"):
                (out / name).mkdir(parents=True)
            self.assertEqual(sw.preflight_output(out, "build", "opensbi"), out)
            self.assertEqual(sw.preflight_output(out, "build", "buildroot", sw.config()), out)
            self.assertEqual(sw.preflight_output(out, "import-cache", "buildroot", sw.config()), out)
            log = out / "existing.log"
            log.write_bytes(b"sentinel")
            with patch.object(sw.subprocess, "Popen", side_effect=AssertionError("command must not start")):
                with self.assertRaises(OSError):
                    sw.run(["true"], log=log)
            self.assertEqual(log.read_bytes(), b"sentinel")

    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with patch("sys.argv", ["linux_software.py", *args]), redirect_stdout(out), redirect_stderr(err), \
                patch.object(Path, "mkdir", side_effect=AssertionError("plan must not create output")), \
                patch.object(sw, "run", side_effect=AssertionError("plan must not run tools")):
            rc = sw.main()
        return rc, out.getvalue(), err.getvalue()

    def test_cli_plans_the_canonical_recipe_by_default_without_creating_output(self):
        rc, out, err = self.run_cli("plan")
        self.assertEqual((rc, err), (0, ""))
        result = json.loads(out)
        self.assertEqual(result["output"], str(sw.DEFAULT_OUTPUT))
        self.assertTrue(Path(result["output"]).is_relative_to(sw.ROOT / "workdir"))
        self.assertEqual(result["external_inputs_sha256"], PIN)
        self.assertEqual(result["pins"], sw.config())
        self.assertNotIn("profile", result["pins"])

    def test_cli_refuses_every_retired_selector_and_assembly(self):
        for value in ("cached", "flat", "display", "retained"):
            rc, out, err = self.run_cli("plan", "--profile", value)
            self.assertEqual((rc, out), (1, ""))
            self.assertIn("retired by issue #102", err)
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            self.run_cli("assemble")   # flat image assembly is not an action of the canonical tool


if __name__ == "__main__":
    unittest.main()
