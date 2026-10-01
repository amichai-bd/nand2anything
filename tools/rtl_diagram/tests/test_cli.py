from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
import shutil
import unittest
from unittest import mock

from support import REPO_ROOT, TempRepo
import rtl_diagram


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = TempRepo()
        self.root_patch = mock.patch.object(rtl_diagram, "repository_root", return_value=self.repo.root)
        self.root_patch.start()

    def tearDown(self) -> None:
        self.root_patch.stop()
        self.repo.cleanup()

    def _run(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = rtl_diagram.main(list(argv))
        return status, out.getvalue(), err.getvalue()

    def test_list_and_plan_do_not_run_anything(self) -> None:
        status, out, _ = self._run("list")
        self.assertEqual(status, 0)
        self.assertIn("demo", out)
        self.assertIn("top", out)
        status, out, _ = self._run("plan", "demo")
        self.assertEqual(status, 0)
        self.assertIn("$ verilator --json-only --timing --assert -Wno-fatal --top-module top", out)
        self.assertIn("workdir/rtl_diagram/demo/", out)
        self.assertFalse((self.repo.root / "workdir").exists())
        status, out, _ = self._run("plan", "demo", "--workdir", "workdir/regen-final")
        self.assertEqual(status, 0, "a relative --workdir is taken from the repository root")
        self.assertIn("--Mdir workdir/regen-final/rtl_diagram/demo/verilator/top", out)
        self.assertIn("outputs: workdir/regen-final/rtl_diagram/demo/", out)
        status, _, err = self._run("plan", "demo", "--workdir", "../outside")
        self.assertEqual(status, rtl_diagram.EXIT_FAILURE)
        self.assertIn("inside the repository", err)
        self.assertFalse((self.repo.root / "workdir").exists())

    def test_build_publish_check_and_stale_rejection(self) -> None:
        status, out, err = self._run("build", "demo", "--verilator", str(self.repo.fake_verilator))
        self.assertEqual(status, 0, err)
        self.assertIn("16 instances", out)
        json_path = self.repo.root / "workdir" / "rtl_diagram" / "demo" / "demo-rtl-diagram.json"
        html_path = json_path.with_suffix(".html")
        self.assertTrue(json_path.is_file() and html_path.is_file())
        first = json_path.read_text(encoding="utf-8")
        model = json.loads(first)
        self.assertNotIn(str(self.repo.root), first, "no local machine paths in publication data")
        self.assertEqual(model["profiles"][0]["verilator"]["command"][0], "verilator")
        self.assertIn(json.dumps(model, sort_keys=True, separators=(",", ":"), ensure_ascii=False)[:40].split('"')[1], html_path.read_text(encoding="utf-8"))

        status, out, err = self._run("build", "demo", "--verilator", str(self.repo.fake_verilator))
        self.assertEqual(status, 0, err)
        self.assertEqual(json_path.read_text(encoding="utf-8"), first, "deterministic output")

        status, out, err = self._run("publish", "demo")
        self.assertEqual(status, 0, err)
        published = self.repo.root / "wiki" / "src" / "demo" / "rtl-diagram" / "demo-rtl-diagram.json"
        self.assertTrue(published.is_file())
        status, out, _ = self._run("check", "demo")
        self.assertEqual(status, 0, out)
        self.assertIn("fresh", out)

        source = self.repo.root / "rtl" / "hier.sv"
        source.write_text(source.read_text(encoding="utf-8") + "\n// touched\n", encoding="utf-8")
        status, out, _ = self._run("check", "demo")
        self.assertEqual(status, rtl_diagram.EXIT_STALE)
        self.assertIn("changed", out)
        status, _, err = self._run("publish", "demo")
        self.assertEqual(status, rtl_diagram.EXIT_STALE)
        self.assertIn("stale", err)

    def _publish_fresh(self) -> None:
        status, _, err = self._run("build", "demo", "--verilator", str(self.repo.fake_verilator))
        self.assertEqual(status, 0, err)
        self.assertEqual(self._run("publish", "demo")[0], 0)
        self.assertEqual(self._run("check", "demo")[0], 0)

    def test_stale_on_included_header_registry_growth_defines_top_summary_and_viewer(self) -> None:
        self._publish_fresh()
        header = self.repo.root / "rtl" / "macros.vh"
        header.write_text(header.read_text(encoding="utf-8") + "`define FLIP\n", encoding="utf-8")
        status, out, _ = self._run("check", "demo")
        self.assertEqual(status, rtl_diagram.EXIT_STALE)
        self.assertIn("rtl/macros.vh changed", out)

        self._publish_fresh()
        (self.repo.root / "rtl" / "second.sv").write_text("module second; endmodule\n", encoding="utf-8")
        self.repo.registry["targets"]["demo_top"]["sources"].append("rtl/second.sv")
        self.repo.write_json("cfg/targets.json", self.repo.registry)
        status, out, _ = self._run("check", "demo")
        self.assertEqual(status, rtl_diagram.EXIT_STALE)
        self.assertIn("identity", out)

        self._publish_fresh()
        self.repo.config["projects"]["demo"]["profiles"]["top"]["defines"] = ["SYNTHESIS"]
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        status, out, _ = self._run("check", "demo")
        self.assertEqual(status, rtl_diagram.EXIT_STALE)
        self.assertIn("identity", out)
        self.repo.config["projects"]["demo"]["profiles"]["top"]["defines"] = []
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)

        self._publish_fresh()
        self.repo.config["projects"]["demo"]["profiles"]["top"]["top"] = "mid"
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        status, out, _ = self._run("check", "demo")
        self.assertEqual(status, rtl_diagram.EXIT_STALE)
        self.assertIn("identity", out)
        self.repo.config["projects"]["demo"]["profiles"]["top"]["top"] = "top"
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)

        self._publish_fresh()
        wiki = self.repo.root / "wiki" / "src" / "demo" / "rtl-diagram"
        (wiki / "summaries.json").write_text(json.dumps({"leaf": "New reviewed text."}), encoding="utf-8")
        status, out, _ = self._run("check", "demo")
        self.assertEqual(status, rtl_diagram.EXIT_STALE)
        self.assertIn("tool inputs differ", out)

        self._publish_fresh()
        viewer_copy = self.repo.root / "viewer_copy"
        shutil.copytree(rtl_diagram.model_mod.VIEWER_DIR, viewer_copy)
        with mock.patch.object(rtl_diagram.model_mod, "VIEWER_DIR", viewer_copy):
            (viewer_copy / "viewer.css").write_text((viewer_copy / "viewer.css").read_text(encoding="utf-8") + "\n/* probe */\n", encoding="utf-8")
            status, out, _ = self._run("check", "demo")
        self.assertEqual(status, rtl_diagram.EXIT_STALE)
        self.assertIn("viewer.css changed", out)

    def test_publish_refuses_partial_profile_build(self) -> None:
        self.repo.config["projects"]["demo"]["profiles"]["second"] = dict(self.repo.config["projects"]["demo"]["profiles"]["top"])
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        status, out, err = self._run("build", "demo", "--profile", "top", "--verilator", str(self.repo.fake_verilator))
        self.assertEqual(status, 0, err)
        self.assertIn("PARTIAL build", out)
        status, _, err = self._run("publish", "demo")
        self.assertEqual(status, rtl_diagram.EXIT_STALE)
        self.assertIn("profiles differ", err)
        self.assertFalse((self.repo.root / "wiki" / "src" / "demo" / "rtl-diagram" / "demo-rtl-diagram.html").exists())

    def test_check_detects_profile_set_drift_and_missing_publication(self) -> None:
        status, out, _ = self._run("check", "demo")
        self.assertEqual(status, rtl_diagram.EXIT_STALE)
        self.assertIn("no published model", out)
        status, _, err = self._run("build", "demo", "--verilator", str(self.repo.fake_verilator))
        self.assertEqual(status, 0, err)
        self.assertEqual(self._run("publish", "demo")[0], 0)
        self.repo.config["projects"]["demo"]["profiles"]["second"] = dict(self.repo.config["projects"]["demo"]["profiles"]["top"])
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        status, out, _ = self._run("check", "demo")
        self.assertEqual(status, rtl_diagram.EXIT_STALE)
        self.assertIn("profiles differ", out)

    def test_front_end_failure_fails_unless_documented_blocked(self) -> None:
        with mock.patch.dict(os.environ, {"FAKE_VERILATOR_FAIL": "1"}):
            status, _, err = self._run("build", "demo", "--verilator", str(self.repo.fake_verilator))
            self.assertEqual(status, rtl_diagram.EXIT_FAILURE)
            self.assertIn("Deliberate fake front-end failure", err)
            self.repo.config["projects"]["demo"]["profiles"]["top"]["blocked"] = "known tool limitation"
            self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
            status, out, err = self._run("build", "demo", "--verilator", str(self.repo.fake_verilator))
            self.assertEqual(status, 0, err)
            self.assertIn("BLOCKED", out)
        model = json.loads((self.repo.root / "workdir" / "rtl_diagram" / "demo" / "demo-rtl-diagram.json").read_text(encoding="utf-8"))
        self.assertEqual(model["profiles"][0]["blocked"]["reason"], "known tool limitation")
        self.assertIn("Deliberate fake front-end failure", model["profiles"][0]["blocked"]["error_excerpt"])
        self.assertEqual(model["profiles"][0]["instances"], [])
        # A profile that elaborates while marked blocked is a configuration lie.
        status, _, err = self._run("build", "demo", "--verilator", str(self.repo.fake_verilator))
        self.assertEqual(status, rtl_diagram.EXIT_FAILURE)
        self.assertIn("remove the 'blocked' field", err)

    def test_unknown_project_profile_and_missing_verilator(self) -> None:
        status, _, err = self._run("plan", "nope")
        self.assertEqual(status, rtl_diagram.EXIT_USAGE)
        self.assertIn("unknown project", err)
        status, _, err = self._run("plan", "demo", "--profile", "nope")
        self.assertEqual(status, rtl_diagram.EXIT_FAILURE)
        self.assertIn("no profile 'nope'", err)
        status, _, err = self._run("build", "demo", "--verilator", str(self.repo.root / "missing"))
        self.assertEqual(status, rtl_diagram.EXIT_FAILURE)
        self.assertIn("not found", err)

    def test_curated_summaries_file_is_validated(self) -> None:
        wiki = self.repo.root / "wiki" / "src" / "demo" / "rtl-diagram"
        wiki.mkdir(parents=True)
        (wiki / "summaries.json").write_text(json.dumps({"leaf": 1}), encoding="utf-8")
        status, _, err = self._run("build", "demo", "--verilator", str(self.repo.fake_verilator))
        self.assertEqual(status, rtl_diagram.EXIT_FAILURE)
        self.assertIn("summary strings", err)
        (wiki / "summaries.json").write_text(json.dumps({"leaf": "Registers a WIDTH-bit value."}), encoding="utf-8")
        status, _, err = self._run("build", "demo", "--verilator", str(self.repo.fake_verilator))
        self.assertEqual(status, 0, err)
        model = json.loads((self.repo.root / "workdir" / "rtl_diagram" / "demo" / "demo-rtl-diagram.json").read_text(encoding="utf-8"))
        self.assertEqual(model["profiles"][0]["modules"]["leaf"]["tldr_source"], "curated")
        self.assertEqual(model["profiles"][0]["modules"]["leaf__W8"]["tldr_source"], "curated")


class RepositoryConfigCliTests(unittest.TestCase):
    def test_real_configuration_lists_and_plans(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(rtl_diagram.main(["list"]), 0)
            self.assertEqual(rtl_diagram.main(["plan", "nand2doom"]), 0)
        text = out.getvalue()
        for project in ("nand2tetris", "nand2mario", "nand2doom", "nand2linux"):
            self.assertIn(project, text)
        self.assertIn("-DSYNTHESIS", text, "the guarded portable profile keeps the registry define")
        self.assertIn("tools/rtl_diagram/stubs/altpll_opaque.sv", text)
        self.assertIn("tools/rtl_diagram/stubs/altsyncram_opaque.sv", text)
        self.assertIn("sources from: src/nand2doom/cfg/n2d_quartus.json#sources", text)
        self.assertNotIn(str(REPO_ROOT), text)


if __name__ == "__main__":
    unittest.main()
