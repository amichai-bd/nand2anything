import json
import os
from pathlib import Path
import unittest
from unittest import mock

from support import FIXTURE_DIR, TempRepo
import diagram_elaborate as elaborate
import diagram_model as model_mod


class ParseElaborationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.modules, self.packages, self.instances, self.files = elaborate.parse_elaboration(
            FIXTURE_DIR / "top.tree.json", FIXTURE_DIR / "top.meta.json", "top"
        )
        self.by_path = {inst.path: inst for inst in self.instances}

    def test_repeated_instances_are_separate(self) -> None:
        self.assertIn("top.u_mid0", self.by_path)
        self.assertIn("top.u_mid1", self.by_path)
        self.assertIn("top.u_mid0.u_a", self.by_path)
        self.assertIn("top.u_mid1.u_a", self.by_path)
        self.assertEqual(self.by_path["top.u_mid0.u_a"].module, "leaf")

    def test_generate_for_and_conditional_scopes_preserved(self) -> None:
        for index in range(3):
            self.assertIn(f"top.g_rep[{index}].u_l", self.by_path)
            self.assertEqual(self.by_path[f"top.g_rep[{index}].u_l"].gen_scope, f"g_rep[{index}]")
        self.assertIn("top.g_std.u_std", self.by_path)
        self.assertNotIn("top.g_alt.u_alt", self.by_path, "the false generate branch must not exist")

    def test_parameter_specialization_and_instance_array(self) -> None:
        self.assertEqual(self.by_path["top.u_wide"].module, "leaf__W8")
        self.assertEqual(self.modules["leaf__W8"].orig_name, "leaf")
        self.assertIn("top.u_arr[1]", self.by_path)
        self.assertIn("top.u_arr[0]", self.by_path)
        self.assertEqual(self.by_path["top.u_arr[0]"].module, "opaque_vendor")

    def test_unreached_module_absent_and_packages_separate(self) -> None:
        self.assertNotIn("unreached", self.modules)
        self.assertEqual(set(self.packages), {"hp_pkg"})
        self.assertNotIn("hp_pkg", self.modules)

    def test_parent_child_links_and_nets(self) -> None:
        top = self.by_path["top"]
        self.assertIsNone(top.parent)
        children = {self.instances[i].path for i in top.children}
        self.assertIn("top.u_mid0", children)
        mid = self.by_path["top.u_mid0"]
        self.assertEqual({self.instances[i].path for i in mid.children}, {"top.u_mid0.u_a", "top.u_mid0.u_b"})
        self.assertIn("t", self.by_path["top.u_mid0.u_a"].nets)
        self.assertIn("t", self.by_path["top.u_mid0.u_b"].nets)
        self.assertEqual(len(self.instances), 16)

    def test_wrong_top_and_bad_root_rejected(self) -> None:
        with self.assertRaisesRegex(elaborate.ElaborationError, "top module 'nope'"):
            elaborate.parse_elaboration(FIXTURE_DIR / "top.tree.json", FIXTURE_DIR / "top.meta.json", "nope")
        repo = TempRepo()
        try:
            bad = repo.root / "bad.json"
            bad.write_text(json.dumps({"type": "MODULE"}), encoding="utf-8")
            with self.assertRaisesRegex(elaborate.ElaborationError, "not a Verilator NETLIST"):
                elaborate.parse_elaboration(bad, FIXTURE_DIR / "top.meta.json", "top")
        finally:
            repo.cleanup()

    def test_command_shape(self) -> None:
        repo = TempRepo()
        try:
            profile = repo.load_config().project("demo").profiles[0]
            command = elaborate.verilator_command(profile, "verilator", repo.root / "workdir" / "x", repo.root)
            self.assertEqual(command[:4], ("verilator", "--json-only", "--timing", "--assert"))
            self.assertIn("--top-module", command)
            self.assertEqual(command[-1], "rtl/hier.sv")
            self.assertTrue(all(not part.startswith("/") for part in command[1:]))
        finally:
            repo.cleanup()


class ModelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = TempRepo()
        self.cfg = self.repo.load_config()
        self.project = self.cfg.project("demo")
        self.profile = self.project.profiles[0]

    def tearDown(self) -> None:
        self.repo.cleanup()

    def _elaborate(self) -> elaborate.Elaboration:
        return elaborate.elaborate(self.profile, str(self.repo.fake_verilator), self.repo.root / "workdir" / "v", self.repo.root)

    def test_profile_model_records_loc_source_children_and_inventory(self) -> None:
        model = model_mod.build_profile_model(self.cfg, self.project, self.profile, self._elaborate(), self.repo.root, {"mid": "Curated mid."})
        leaf = model["modules"]["leaf"]
        self.assertEqual((leaf["source"], leaf["line"], leaf["end_line"], leaf["loc"]), ("rtl/hier.sv", 5, 7, 3))
        self.assertEqual(model["modules"]["leaf__W8"]["loc"], 3, "specializations share the definition LOC")
        self.assertEqual(model["modules"]["leaf__W8"]["specialization"], "W8")
        self.assertEqual(model["modules"]["mid"]["tldr"], "Curated mid.")
        self.assertEqual(model["modules"]["mid"]["tldr_source"], "curated")
        self.assertEqual(model["modules"]["leaf"]["instance_count"], 9)
        unreached = {(entry["name"], entry["source"]) for entry in model["unreached_modules"]}
        self.assertEqual(unreached, {("unreached", "rtl/hier.sv"), ("extra_unreached", "rtl/extra_unreached.sv")})
        self.assertEqual([p["name"] for p in model["packages"]], ["hp_pkg"])
        self.assertEqual(model["stats"]["instances"], 16)
        self.assertEqual(model["stats"]["max_depth"], 2, "depth follows parent edges, not dotted generate scopes")
        self.assertEqual(model["sources"][0]["path"], "rtl/hier.sv")
        self.assertEqual(len(model["sources"][0]["sha256"]), 64)
        self.assertEqual(model["verilator"]["warnings"], 0)
        recorded = {entry["path"]: entry["role"] for entry in model["sources"]}
        self.assertEqual(recorded, {"rtl/hier.sv": "design", "rtl/macros.vh": "include"}, "included headers join the closure")
        self.assertEqual(model["identity"]["top"], "top")
        self.assertEqual(len(model["identity_sha256"]), 64)
        by_path = {inst["path"]: inst for inst in model["instances"]}
        self.assertEqual(by_path["top.g_rep[1].u_l"]["depth"], 1, "generate scope adds no depth level")
        self.assertEqual(by_path["top.g_std.u_std.u_a"]["depth"], 2)
        self.assertIn("leaf", model["stats"]["modules_without_curated_summary"])
        self.assertNotIn("mid", model["stats"]["modules_without_curated_summary"])

    def test_warnings_are_retained_verbatim_not_hidden(self) -> None:
        with mock.patch.dict(os.environ, {"FAKE_VERILATOR_WARN": "1"}):
            elaboration = self._elaborate()
        self.assertEqual(elaboration.warnings, 1)
        self.assertEqual(elaboration.warning_lines, ("%Warning-FAKE: fixture.sv:1:1: a fake warning",))
        self.assertEqual(elaboration.diagnostics, ())
        model = model_mod.build_profile_model(self.cfg, self.project, self.profile, elaboration, self.repo.root, {})
        self.assertEqual(model["verilator"]["warning_lines"], ["%Warning-FAKE: fixture.sv:1:1: a fake warning"])
        self.assertIn("not lint", model["verilator"]["policy"])

    def test_classify_output_keeps_continuations_and_flags_unknown(self) -> None:
        text = (
            "%Warning-WIDTHEXPAND: a.sv:1:2: Operator ASSIGN expects 32 bits\n"
            "                    : ... note: In instance 'x'\n"
            "%Error: a.sv:5:1: Illegal assignment\n"
            "%Something-odd: unexpected line\n"
            "- V e r i l a t i o n   R e p o r t: Verilator 5.052\n"
        )
        warnings, errors, other = elaborate.classify_output(text)
        self.assertEqual(len(warnings), 2, "continuation stays with its warning")
        self.assertEqual(errors, ("%Error: a.sv:5:1: Illegal assignment",))
        self.assertEqual(other, ("%Something-odd: unexpected line",))

    def test_header_name_normalization_and_verification(self) -> None:
        elaboration = self._elaborate()  # fake reports "./rtl/macros.vh"
        self.assertIn("rtl/macros.vh", elaboration.input_files)
        self.assertNotIn("./rtl/macros.vh", elaboration.input_files)
        absolute = str((self.repo.root / "rtl" / "macros.vh").resolve())
        with mock.patch.dict(os.environ, {"FAKE_VERILATOR_HEADER_NAME": absolute}):
            self.assertIn("rtl/macros.vh", self._elaborate().input_files)
        with mock.patch.dict(os.environ, {"FAKE_VERILATOR_HEADER_NAME": "rtl/missing.vh"}):
            with self.assertRaisesRegex(elaborate.ElaborationError, "does not exist"):
                self._elaborate()
        with mock.patch.dict(os.environ, {"FAKE_VERILATOR_HEADER_NAME": "/etc/hostname"}):
            with self.assertRaisesRegex(elaborate.ElaborationError, "outside the repository"):
                self._elaborate()
        self.assertIsNone(elaborate.normalize_input_name("<built-in>", self.repo.root))

    def test_blocked_profile_closure_is_lexical_and_not_claimed_complete(self) -> None:
        (self.repo.root / "rtl" / "inner.vh").write_text("`define INNER\n", encoding="utf-8")
        (self.repo.root / "rtl" / "outer.vh").write_text("`include \"rtl/inner.vh\"\n`include \"nowhere.vh\"\n", encoding="utf-8")
        blocked_src = self.repo.root / "rtl" / "blocked.sv"
        blocked_src.write_text("`include \"rtl/outer.vh\"\nmodule blocked_top;\nendmodule\n", encoding="utf-8")
        self.repo.registry["targets"]["blocked_t"] = dict(self.repo.registry["targets"]["demo_top"], sources=["rtl/blocked.sv"], top="blocked_top")
        self.repo.write_json("cfg/targets.json", self.repo.registry)
        self.repo.config["projects"]["demo"]["profiles"]["blocked"] = {
            "kind": "simulation", "summary": "blocked", "top": "blocked_top", "blocked": "tool limitation",
            "sources": {"registry": "cfg/targets.json", "target": "blocked_t"},
        }
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        cfg = self.repo.load_config()
        profile = [p for p in cfg.project("demo").profiles if p.name == "blocked"][0]
        model = model_mod.build_blocked_profile_model(cfg.project("demo"), profile, self.repo.root, "fake", ("verilator",), "x")
        recorded = [entry["path"] for entry in model["sources"]]
        self.assertEqual(recorded, ["rtl/blocked.sv", "rtl/outer.vh", "rtl/inner.vh"])
        self.assertFalse(model["closure"]["complete"])
        self.assertEqual(model["closure"]["origin"], "lexical-include-scan")
        self.assertEqual(model["closure"]["unresolved_includes"], ["nowhere.vh"])
        ok = model_mod.build_profile_model(cfg, cfg.project("demo"), cfg.project("demo").profiles[0], self._elaborate(), self.repo.root, {})
        self.assertTrue(ok["closure"]["complete"])
        project_model = model_mod.build_project_model(cfg, cfg.project("demo"), [ok, model], "head", self.repo.root)
        self.assertEqual(model_mod.staleness(project_model, cfg, cfg.project("demo"), self.repo.root), [])
        (self.repo.root / "rtl" / "inner.vh").write_text("`define INNER 2\n", encoding="utf-8")
        reasons = model_mod.staleness(project_model, cfg, cfg.project("demo"), self.repo.root)
        self.assertTrue(any("rtl/inner.vh changed" in r for r in reasons), reasons)

    def test_same_name_backend_in_another_file_is_a_separate_definition(self) -> None:
        """Adverse fixture: a second file declares `leaf` (an alternate backend).
        Only the elaborated file counts as reached; the other is listed, and a
        profile that elaborates the other file removes exactly that entry."""
        alternate = self.repo.root / "rtl" / "leaf_alternate.sv"
        alternate.write_text("// Alternate backend of leaf.\nmodule leaf #(parameter int WIDTH = 4) (input logic clk, input logic [WIDTH-1:0] d, output logic [WIDTH-1:0] q);\n  assign q = d;\nendmodule\n", encoding="utf-8")
        cfg = self.repo.load_config()
        project = cfg.project("demo")
        first = model_mod.build_profile_model(cfg, project, project.profiles[0], self._elaborate(), self.repo.root, {})
        unreached = {(e["name"], e["source"]) for e in first["unreached_modules"]}
        self.assertIn(("leaf", "rtl/leaf_alternate.sv"), unreached, "the unselected same-name backend file is listed")
        self.assertNotIn(("leaf", "rtl/hier.sv"), unreached, "the elaborated definition is not listed")
        self.assertEqual(first["modules"]["leaf"]["source"], "rtl/hier.sv")
        only_first = model_mod.build_project_model(cfg, project, [first], "head", self.repo.root)
        never = {(e["name"], e["source"]) for e in only_first["cross_profile"]["unreached_in_every_profile"]}
        self.assertIn(("leaf", "rtl/leaf_alternate.sv"), never, "a same-name elaboration elsewhere does not cover this file")
        # A second profile whose elaboration reached leaf in the alternate file.
        import copy

        second = copy.deepcopy(first)
        second["name"] = "alternate"
        for module in second["modules"].values():
            if module["orig_name"] == "leaf":
                module["source"] = "rtl/leaf_alternate.sv"
        second["unreached_modules"] = [e for e in first["unreached_modules"] if (e["name"], e["source"]) != ("leaf", "rtl/leaf_alternate.sv")] + [
            {"name": "leaf", "source": "rtl/hier.sv", "line": 5, "end_line": 7, "loc": 3}
        ]
        both = model_mod.build_project_model(cfg, project, [first, second], "head", self.repo.root)
        never = {(e["name"], e["source"]) for e in both["cross_profile"]["unreached_in_every_profile"]}
        self.assertNotIn(("leaf", "rtl/leaf_alternate.sv"), never)
        self.assertNotIn(("leaf", "rtl/hier.sv"), never)
        self.assertEqual(never, {("unreached", "rtl/hier.sv"), ("extra_unreached", "rtl/extra_unreached.sv")})
        reached = {(e["name"], e["source"]) for e in both["cross_profile"]["reached_in_some_profile"]}
        self.assertTrue({("leaf", "rtl/hier.sv"), ("leaf", "rtl/leaf_alternate.sv")} <= reached)

    def test_declared_opaque_module_without_instance_is_rejected(self) -> None:
        self.repo.config["projects"]["demo"]["profiles"]["top"]["opaque_modules"] = ["altpll"]
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        cfg = self.repo.load_config()
        profile = cfg.project("demo").profiles[0]
        self.assertIn("tools/rtl_diagram/stubs/altpll_opaque.sv", profile.all_sources)
        elaboration = elaborate.elaborate(profile, str(self.repo.fake_verilator), self.repo.root / "workdir" / "v", self.repo.root)
        with self.assertRaisesRegex(model_mod.sources.SourceError, "declares opaque module 'altpll' but no instance"):
            model_mod.build_profile_model(cfg, cfg.project("demo"), profile, elaboration, self.repo.root, {})
        plain = model_mod.build_profile_model(self.cfg, self.project, self.profile, self._elaborate(), self.repo.root, {})
        self.assertEqual(plain["opaque_boundaries"], {})

    def test_failure_carries_warnings_into_blocked_model(self) -> None:
        with mock.patch.dict(os.environ, {"FAKE_VERILATOR_FAIL": "1"}):
            with self.assertRaises(elaborate.ElaborationError) as caught:
                self._elaborate()
        error = caught.exception
        self.assertEqual(len(error.warning_lines), 2)
        self.assertTrue(error.warning_lines[0].startswith("%Warning-TIMESCALEMOD"))
        self.assertTrue(any(line.startswith("%Error: fixture.sv:1:1") for line in error.diagnostics))
        blocked = model_mod.build_blocked_profile_model(
            self.project, self.profile, self.repo.root, "fake", ("verilator",), "x", error.warning_lines, error.diagnostics
        )
        self.assertEqual(blocked["verilator"]["warnings"], 1)
        self.assertEqual(blocked["verilator"]["warning_lines"], list(error.warning_lines))
        self.assertEqual(blocked["verilator"]["diagnostics"], list(error.diagnostics))

    def test_front_end_failure_raises_with_error_text(self) -> None:
        with mock.patch.dict(os.environ, {"FAKE_VERILATOR_FAIL": "1"}):
            with self.assertRaisesRegex(elaborate.ElaborationError, "Deliberate fake front-end failure"):
                self._elaborate()

    def test_timeout_is_enforced(self) -> None:
        profile = self.profile.__class__(**{**self.profile.__dict__, "timeout_seconds": 1})
        with mock.patch.dict(os.environ, {"FAKE_VERILATOR_HANG": "1"}):
            with self.assertRaisesRegex(elaborate.ElaborationError, "exceeded 1s"):
                elaborate.elaborate(profile, str(self.repo.fake_verilator), self.repo.root / "workdir" / "v", self.repo.root)

    def test_project_model_cross_profile_accounting_and_blocked(self) -> None:
        ok = model_mod.build_profile_model(self.cfg, self.project, self.profile, self._elaborate(), self.repo.root, {})
        blocked_profile = self.profile.__class__(**{**self.profile.__dict__, "name": "blocked", "blocked": "reason"})
        blocked = model_mod.build_blocked_profile_model(self.project, blocked_profile, self.repo.root, "Verilator fake", ("verilator",), "%Error: x")
        project_model = model_mod.build_project_model(self.cfg, self.project, [ok, blocked], "deadbeef", self.repo.root)
        never = {entry["name"] for entry in project_model["cross_profile"]["unreached_in_every_profile"]}
        self.assertEqual(never, {"unreached", "extra_unreached"})
        self.assertIn({"name": "leaf", "source": "rtl/hier.sv"}, project_model["cross_profile"]["reached_in_some_profile"])
        self.assertEqual(blocked["blocked"]["reason"], "reason")
        self.assertEqual(blocked["instances"], [])
        self.assertEqual(len(blocked["unreached_modules"]), 6, "a blocked profile accounts for every declared module")
        self.assertEqual(project_model["loc_metric"]["name"], "definition-span")
        self.assertFalse(project_model["complete"], "a profile not in the configuration makes the model incomplete")
        tool_paths = {entry["path"] for entry in project_model["tool_inputs"]}
        self.assertTrue({"tools/rtl_diagram/viewer/viewer.js", "tools/rtl_diagram/viewer/viewer.css", "tools/rtl_diagram/viewer/viewer.html"} <= tool_paths)

    def test_staleness_covers_closure_identity_and_tool_inputs(self) -> None:
        ok = model_mod.build_profile_model(self.cfg, self.project, self.profile, self._elaborate(), self.repo.root, {})
        model = model_mod.build_project_model(self.cfg, self.project, [ok], "head", self.repo.root)
        self.assertEqual(model_mod.staleness(model, self.cfg, self.project, self.repo.root), [])
        header = self.repo.root / "rtl" / "macros.vh"
        header.write_text(header.read_text(encoding="utf-8") + "`define OTHER 2\n", encoding="utf-8")
        reasons = model_mod.staleness(model, self.cfg, self.project, self.repo.root)
        self.assertTrue(any("rtl/macros.vh changed" in r for r in reasons), reasons)
        # Identity: a define change in configuration without any source edit.
        self.repo.config["projects"]["demo"]["profiles"]["top"]["defines"] = ["SYNTHESIS"]
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        cfg = self.repo.load_config()
        reasons = model_mod.staleness(model, cfg, cfg.project("demo"), self.repo.root)
        self.assertTrue(any("identity" in r for r in reasons), reasons)
        # Global render configuration and the scanned inventory are bound too.
        self.repo.config["projects"]["demo"]["profiles"]["top"]["defines"] = []
        self.repo.config["area_scaling"]["loc_scale"] = 601
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        cfg = self.repo.load_config()
        reasons = model_mod.staleness(model, cfg, cfg.project("demo"), self.repo.root)
        self.assertTrue(any("render identity" in r for r in reasons), reasons)
        self.repo.config["area_scaling"]["loc_scale"] = 600
        self.repo.config["sibling_link_max_fanout"] = 5
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        cfg = self.repo.load_config()
        self.assertTrue(any("render identity" in r for r in model_mod.staleness(model, cfg, cfg.project("demo"), self.repo.root)))
        self.repo.config["sibling_link_max_fanout"] = 4
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        (self.repo.root / "rtl" / "newcomer.sv").write_text("module newcomer;\nendmodule\n", encoding="utf-8")
        reasons = model_mod.staleness(model, self.cfg, self.project, self.repo.root)
        self.assertTrue(any("inventory" in r and "newcomer" in r for r in reasons), reasons)
        (self.repo.root / "rtl" / "newcomer.sv").unlink()
        # Schema drift is reported first and alone (any published schema older than the tool's).
        model["schema_version"] = model_mod.MODEL_SCHEMA - 1
        self.assertEqual(len(model_mod.staleness(model, self.cfg, self.project, self.repo.root)), 1)


if __name__ == "__main__":
    unittest.main()
