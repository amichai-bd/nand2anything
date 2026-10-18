from pathlib import Path
import unittest

if __package__:
    from .support import REPO_ROOT, TempRepo, diagram_config
else:
    from support import REPO_ROOT, TempRepo, diagram_config


class ConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = TempRepo()

    def tearDown(self) -> None:
        self.repo.cleanup()

    def test_registry_sources_resolve_from_target(self) -> None:
        cfg = self.repo.load_config()
        profile = cfg.project("demo").profiles[0]
        self.assertEqual(profile.sources, ("rtl/hier.sv",))
        self.assertEqual(profile.source_origin, "cfg/targets.json#targets.demo_top")
        self.assertEqual(profile.top, "top")
        self.assertEqual(profile.all_sources, ("rtl/hier.sv",))

    def test_unknown_target_fails_before_running(self) -> None:
        self.repo.config["projects"]["demo"]["profiles"]["top"]["sources"]["target"] = "missing"
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        with self.assertRaisesRegex(diagram_config.DiagramConfigError, "target 'missing'"):
            self.repo.load_config()

    def test_unknown_field_and_bad_kind_rejected(self) -> None:
        self.repo.config["projects"]["demo"]["profiles"]["top"]["bogus"] = 1
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        with self.assertRaisesRegex(diagram_config.DiagramConfigError, "unknown fields"):
            self.repo.load_config()
        del self.repo.config["projects"]["demo"]["profiles"]["top"]["bogus"]
        self.repo.config["projects"]["demo"]["profiles"]["top"]["kind"] = "fpga"
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        with self.assertRaisesRegex(diagram_config.DiagramConfigError, "kind must be"):
            self.repo.load_config()

    def test_opaque_module_requires_reviewed_stub(self) -> None:
        self.repo.config["projects"]["demo"]["profiles"]["top"]["opaque_modules"] = ["altddio_out"]
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        with self.assertRaisesRegex(diagram_config.DiagramConfigError, "no reviewed stub"):
            self.repo.load_config()

    def test_escaping_or_absolute_source_rejected(self) -> None:
        self.repo.registry["targets"]["demo_top"]["sources"] = ["../rtl/hier.sv"]
        self.repo.write_json("cfg/targets.json", self.repo.registry)
        with self.assertRaisesRegex(diagram_config.DiagramConfigError, "repository-relative"):
            self.repo.load_config()

    def test_json_list_and_qsf_sources(self) -> None:
        self.repo.write_json("cfg/board.json", {"sources": ["rtl/hier.sv"]})
        (self.repo.root / "cfg" / "board.qsf").write_text(
            "set_global_assignment -name FAMILY \"MAX 10\"\n"
            "set_global_assignment -name VERILOG_MACRO N2A_DISABLE_ASSERTIONS\n"
            "set_global_assignment -name VERILOG_MACRO \"DEPTH=8\"\n"
            "set_global_assignment -name SYSTEMVERILOG_FILE ../rtl/hier.sv\n",
            encoding="utf-8",
        )
        profiles = self.repo.config["projects"]["demo"]["profiles"]
        profiles["board"] = {"kind": "synthesis", "summary": "json", "sources": {"json": "cfg/board.json", "key": "sources"}, "top": "top"}
        profiles["qsf"] = {"kind": "synthesis", "summary": "qsf", "sources": {"qsf": "cfg/board.qsf"}, "top": "top", "defines": ["EXTRA"]}
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        cfg = self.repo.load_config()
        by_name = {profile.name: profile for profile in cfg.project("demo").profiles}
        self.assertEqual(by_name["board"].sources, ("rtl/hier.sv",))
        self.assertEqual(by_name["board"].defines, (), "a JSON list without Quartus settings imports no macros")
        self.assertEqual(by_name["qsf"].sources, ("rtl/hier.sv",))
        self.assertEqual(by_name["qsf"].defines, ("N2A_DISABLE_ASSERTIONS", "DEPTH=8", "EXTRA"), "Quartus VERILOG_MACRO defines are imported in order, then profile extras")
        self.assertEqual(by_name["qsf"].source_origin, "cfg/board.qsf#*_FILE")
        # A JSON owner that names Quartus settings imports that file's macros too.
        self.repo.write_json("cfg/board.json", {"sources": ["rtl/hier.sv"], "settings": "cfg/board.qsf"})
        cfg = self.repo.load_config()
        board = {profile.name: profile for profile in cfg.project("demo").profiles}["board"]
        self.assertEqual(board.defines, ("N2A_DISABLE_ASSERTIONS", "DEPTH=8"))

    def test_blocked_reason_must_be_string(self) -> None:
        self.repo.config["projects"]["demo"]["profiles"]["top"]["blocked"] = True
        self.repo.write_json("cfg/rtl_diagram.json", self.repo.config)
        with self.assertRaisesRegex(diagram_config.DiagramConfigError, "blocked must be a string"):
            self.repo.load_config()

    def test_repository_configuration_is_valid(self) -> None:
        cfg = diagram_config.load_config(REPO_ROOT / "cfg" / "rtl_diagram.json", REPO_ROOT)
        names = {project.name for project in cfg.projects}
        self.assertEqual(names, {"nand2tetris", "nand2mario", "nand2doom", "nand2linux"})
        for project in cfg.projects:
            for profile in project.profiles:
                self.assertTrue(profile.sources, f"{project.name}/{profile.name} has sources")
                for module in profile.opaque_modules:
                    self.assertIn(diagram_config.STUB_FILES[module], profile.all_sources)
                if profile.kind == "synthesis":
                    self.assertNotIn("registry", profile.source_origin, f"{project.name}/{profile.name}: a synthesis profile must take the Quartus-owned source list, not a simulation registry target")
                    self.assertIn("altpll", profile.opaque_modules)
        linux = {profile.name: profile for profile in cfg.project("nand2linux").profiles}
        # No retained-* cacheless profile exists; the single implementation has one synthesis
        # view and one asserted simulation view.
        self.assertFalse([n for n in linux if n.startswith("retained-")], sorted(linux))
        self.assertEqual(set(linux), {"loader-simulation", "de2-115-synthesis"})
        # The Linux synthesis closure (the DE2-115, the only board) selects Intel memory backends,
        # so the vendor RAM is an opaque boundary that must be instantiated.
        for name in ("de2-115-synthesis",):
            self.assertEqual(set(linux[name].opaque_modules), {"altpll", "altsyncram", "sld_virtual_jtag"}, name)
            intel = [s for s in linux[name].sources if s.startswith("src/common/rtl/n2a_") and s.endswith("_intel.sv")]
            self.assertTrue(intel, f"{name}: no Intel memory backend in the synthesis closure")
            self.assertFalse(any(s.endswith(("_portable.sv", "/n2a_sync_ram.sv")) for s in linux[name].sources), name)
        # The DE10-Lite fit acceptance contract was retired with the DE10-Lite target
        self.assertFalse((REPO_ROOT / "src/nand2linux/cfg/fit_acceptance.json").exists())
        doom = {profile.name: profile for profile in cfg.project("nand2doom").profiles}
        self.assertIn("SYNTHESIS=1", doom["de10-lite-synthesis"].defines)
        self.assertEqual(doom["de10-lite-synthesis"].source_origin, "src/nand2doom/cfg/n2d_quartus.json#sources")
        self.assertEqual(set(doom["de10-lite-synthesis"].opaque_modules), {"altpll", "altsyncram", "sld_virtual_jtag"})
        self.assertEqual(doom["system-synthesis-guards"].kind, "simulation")


class OpaqueStubBindingTests(unittest.TestCase):
    """The opaque altsyncram stub must declare every parameter and port an Intel
    memory backend binds by name, and nothing behavioral."""

    def test_stub_declares_every_bound_parameter_and_port(self) -> None:
        import re
        stub = (REPO_ROOT / diagram_config.STUB_FILES["altsyncram"]).read_text()
        body = re.sub(r"//[^\n]*", "", stub)
        declared_params = set(re.findall(r"parameter\s+\w+\s+(\w+)\s*=", body))
        declared_ports = set(re.findall(r"^\s*(?:input|output)\s+logic\s*(?:\[[^\]]*\])?\s*(\w+)", body, re.M))
        backends = sorted((REPO_ROOT / "src/common/rtl").glob("n2a_*_intel.sv"))
        self.assertGreaterEqual(len(backends), 4)
        for backend in backends:
            text = re.sub(r"//[^\n]*", "", backend.read_text())
            block = text[text.index("altsyncram #("):]
            params_text, ports_text = block.split(") u_ram (", 1)
            bound_params = set(re.findall(r"\.(\w+)\s*\(", params_text))
            bound_ports = set(re.findall(r"\.(\w+)\s*\(", ports_text.split(");", 1)[0]))
            with self.subTest(backend=backend.name):
                self.assertEqual(bound_params - declared_params, set(), f"{backend.name} binds undeclared parameters")
                self.assertEqual(bound_ports - declared_ports, set(), f"{backend.name} binds undeclared ports")
        self.assertIn("init_file_layout", declared_params)
        self.assertFalse(re.search(r"\b(always|initial|assign|\$readmemh)\b", body), "opaque stub must not model behavior")
        self.assertFalse(re.search(r"\blogic\s*\[[^\]]*\]\s*\w+\s*\[[^\]]*\]\s*;", body), "opaque stub must not declare storage")

    def test_pll_stub_declares_all_selected_wrapper_bindings(self) -> None:
        import re

        stub = re.sub(r"//[^\n]*", "", (REPO_ROOT / diagram_config.STUB_FILES["altpll"]).read_text())
        params = set(re.findall(r"parameter\s+\w+\s+(\w+)\s*=", stub))
        ports = set(re.findall(r"^\s*(?:input|output)\s+logic\s*(?:\[[^\]]*\])?\s*(\w+)", stub, re.M))
        cfg = diagram_config.load_config(REPO_ROOT / "cfg/rtl_diagram.json", REPO_ROOT)
        wrappers = set()
        for project in cfg.projects:
            for profile in project.profiles:
                if "altpll" not in profile.opaque_modules:
                    continue
                for source in profile.sources:
                    text = re.sub(r"//[^\n]*", "", (REPO_ROOT / source).read_text())
                    for match in re.finditer(r"\baltpll\s*#\((.*?)\)\s+\w+\s*\((.*?)\);", text, re.S):
                        wrappers.add(source)
                        with self.subTest(source=source):
                            self.assertFalse(set(re.findall(r"\.(\w+)\s*\(", match[1])) - params)
                            self.assertFalse(set(re.findall(r"\.(\w+)\s*\(", match[2])) - ports)
        self.assertIn("src/nand2linux/rtl/other/n2l_de2_115_pll.sv", wrappers)
        self.assertIn("src/nand2doom/rtl/other/n2d_de10_lite_clock_intel.sv", wrappers)
        self.assertFalse(re.search(r"\b(always\w*|initial|assign)\b", stub), "opaque stub must not model clocks")

    def test_virtual_jtag_stub_declares_exactly_the_wrapper_bindings(self) -> None:
        import re
        stub = re.sub(r"//[^\n]*", "", (REPO_ROOT / diagram_config.STUB_FILES["sld_virtual_jtag"]).read_text())
        declared_params = set(re.findall(r"parameter\s+\w+\s+(\w+)\s*=", stub))
        declared_ports = set(re.findall(r"^\s*(?:input|output)\s+logic\s*(?:\[[^\]]*\])?\s*(\w+)", stub, re.M))
        wrapper = re.sub(r"//[^\n]*", "", (REPO_ROOT / "src/common/rtl/n2a_jtag_virtual.sv").read_text())
        block = wrapper[wrapper.index("sld_virtual_jtag #("):]
        params_text, ports_text = block.split(") u_vjtag (", 1)
        self.assertEqual(set(re.findall(r"\.(\w+)\s*\(", params_text)), declared_params)
        self.assertEqual(set(re.findall(r"\.(\w+)\s*\(", ports_text.split(");", 1)[0])), declared_ports)
        module_body = stub[stub.index("module sld_virtual_jtag"):stub.index("endmodule")]
        self.assertFalse(re.search(r"\b(always\w*|initial|assign)\b", module_body), "opaque stub must not model behavior")


class CuratedSummaryTests(unittest.TestCase):
    """Every curated summary must name a module or package declared under the
    project's RTL roots or under common RTL, so summaries for deleted modules
    cannot linger and drift silently."""

    def test_linux_selected_common_modules_have_curated_summaries(self) -> None:
        import json
        import diagram_sources as sources

        cfg = diagram_config.load_config(REPO_ROOT / "cfg/rtl_diagram.json", REPO_ROOT)
        summaries = json.loads((REPO_ROOT / "wiki/src/common/rtl-diagram/summaries.json").read_text())
        needed = {"n2a_cdc_bit_sync", "n2a_ps2_rx", "n2a_rom", "n2a_sdp_ram",
                  "n2a_sdp_ram_dc", "n2a_sync_ram", "n2a_sync_ram_held", "n2a_tdp_ram",
                  "n2a_sdp_ram_enabled", "n2a_reset_sync", "n2a_jtag_keyboard",
                  "n2a_types_pkg", "n2a_uart_mem_pkg", "n2a_uart_mem"}
        expected = {"loader-simulation": needed,
                    "de2-115-synthesis": needed | {"n2a_jtag_virtual"}}
        for profile in cfg.project("nand2linux").profiles:
            names = {definition.name for source in profile.sources
                     if source.startswith("src/common/rtl/")
                     for definition in sources.scan_definitions(REPO_ROOT / source, source)}
            self.assertEqual(names, expected[profile.name], profile.name)
            self.assertFalse(names - summaries.keys(), profile.name)
            for name in names:
                self.assertTrue(summaries[name].strip())
        for profile_names in expected.values():
            for missing in profile_names:
                bad = dict(summaries)
                del bad[missing]
                self.assertEqual(profile_names - bad.keys(), {missing})

    def test_summaries_name_declared_definitions(self) -> None:
        import json
        import sys

        sys.path.insert(0, str(REPO_ROOT / "tools" / "rtl_diagram"))
        import diagram_sources as sources  # noqa: E402

        cfg = diagram_config.load_config(REPO_ROOT / "cfg" / "rtl_diagram.json", REPO_ROOT)

        def declared(roots: tuple[str, ...]) -> set[str]:
            names: set[str] = set()
            for root in roots:
                for path in sorted((REPO_ROOT / root).rglob("*")):
                    if path.suffix in (".sv", ".v") and path.is_file():
                        names |= {d.name for d in sources.scan_definitions(path, path.relative_to(REPO_ROOT).as_posix())}
            return names

        common = declared(("src/common/rtl",))
        common_file = REPO_ROOT / "wiki" / "src" / "common" / "rtl-diagram" / "summaries.json"
        unknown = sorted(set(json.loads(common_file.read_text(encoding="utf-8"))) - common)
        self.assertEqual(unknown, [], f"common summaries name undeclared modules: {unknown}")
        for project in cfg.projects:
            summaries = REPO_ROOT / project.wiki_dir / "summaries.json"
            if not summaries.is_file():
                continue
            names = declared(project.rtl_roots) | common
            for profile in project.profiles:
                for source in profile.sources:
                    names |= {d.name for d in sources.scan_definitions(REPO_ROOT / source, source)}
            unknown = sorted(set(json.loads(summaries.read_text(encoding="utf-8"))) - names)
            self.assertEqual(unknown, [], f"{project.name} summaries name undeclared modules: {unknown}")

    def test_linux_selected_design_definitions_are_curated(self) -> None:
        import json
        import diagram_sources as sources

        cfg = diagram_config.load_config(REPO_ROOT / "cfg/rtl_diagram.json", REPO_ROOT)
        common = json.loads((REPO_ROOT / "wiki/src/common/rtl-diagram/summaries.json").read_text())
        local = json.loads((REPO_ROOT / "wiki/src/nand2linux/rtl-diagram/summaries.json").read_text())
        curated = common | local
        for profile in cfg.project("nand2linux").profiles:
            names = {definition.name for source in profile.sources
                     for definition in sources.scan_definitions(REPO_ROOT / source, source)}
            self.assertFalse(names - curated.keys(), profile.name)
            for name in names:
                self.assertTrue(curated[name].strip())
        for name in ("n2l_loader_fixture", "n2l_sdram_model"):
            self.assertTrue(local[name].startswith("Simulation-only"))
            bad = dict(curated)
            del bad[name]
            loader = next(p for p in cfg.project("nand2linux").profiles if p.name == 'loader-simulation')
            declared = {d.name for f in loader.sources for d in sources.scan_definitions(REPO_ROOT/f, f)}
            self.assertEqual(declared - bad.keys(), {name})

    def test_doom_selected_design_definitions_are_curated(self) -> None:
        import json
        import diagram_sources as sources

        cfg = diagram_config.load_config(REPO_ROOT / "cfg/rtl_diagram.json", REPO_ROOT)
        common = json.loads((REPO_ROOT / "wiki/src/common/rtl-diagram/summaries.json").read_text())
        local = json.loads((REPO_ROOT / "wiki/src/nand2doom/rtl-diagram/summaries.json").read_text())
        curated = common | local
        for profile in cfg.project("nand2doom").profiles:
            names = {definition.name for source in profile.sources
                     for definition in sources.scan_definitions(REPO_ROOT / source, source)}
            self.assertFalse(names - curated.keys(), profile.name)
            for name in names:
                self.assertTrue(curated[name].strip(), name)

    def test_linux_current_profile_contract_and_adversaries(self) -> None:
        import copy
        import json

        raw = json.loads((REPO_ROOT / "cfg/rtl_diagram.json").read_text())
        profiles = raw["projects"]["nand2linux"]["profiles"]

        def check(value):
            self.assertEqual(set(value), {"loader-simulation", "de2-115-synthesis"})
            sim, board = value["loader-simulation"], value["de2-115-synthesis"]
            for profile in value.values():
                self.assertNotIn("blocked", profile)
                self.assertEqual(profile["timeout_seconds"], 30)
                self.assertNotIn("defines", profile, "macros come only from each real source owner")
            self.assertEqual(sim["sources"], {"registry": "src/nand2linux/cfg/targets.json", "target": "n2l_loader_smoke"})
            self.assertEqual(sim["top"], "n2l_loader_fixture")
            self.assertEqual(board["sources"], {"qsf": "src/nand2linux/fpga/n2l_de2_115.qsf"})
            self.assertEqual(board["top"], "n2l_de2_115")
            self.assertEqual(board["opaque_modules"], ["altpll", "altsyncram", "sld_virtual_jtag"])

        check(profiles)
        for profile, field, replacement in (
            ("loader-simulation", "blocked", "old failure"),
            ("loader-simulation", "defines", ["N2A_DISABLE_ASSERTIONS"]),
            ("loader-simulation", "timeout_seconds", 300),
            ("loader-simulation", "top", "n2l_soc"),
            ("de2-115-synthesis", "opaque_modules", ["altpll"]),
            ("de2-115-synthesis", "sources", profiles["loader-simulation"]["sources"]),
        ):
            bad = copy.deepcopy(profiles)
            bad[profile][field] = replacement
            with self.subTest(profile=profile, field=field), self.assertRaises(AssertionError):
                check(bad)
        cfg = diagram_config.load_config(REPO_ROOT / "cfg/rtl_diagram.json", REPO_ROOT)
        resolved = {p.name: p for p in cfg.project("nand2linux").profiles}
        self.assertEqual(resolved["loader-simulation"].defines, ())
        self.assertEqual(resolved["de2-115-synthesis"].defines, ("N2A_DISABLE_ASSERTIONS",))
        summaries = json.loads((REPO_ROOT / "wiki/src/nand2linux/rtl-diagram/summaries.json").read_text())
        for name in ("n2l_ps2", "n2l_warm_reset", "n2l_reset_sync"):
            self.assertTrue(summaries[name])
        self.assertNotIn("Cached-profile", " ".join(summaries.values()))


class GeneratedQuartusDefineTests(unittest.TestCase):
    """The diagram's synthesis defines must equal what the real Quartus
    generators write into the QSF, not just what the settings fragment says."""

    @staticmethod
    def _macros(qsf_text: str) -> set[str]:
        return {line.split("VERILOG_MACRO", 1)[1].strip().strip('"') for line in qsf_text.splitlines() if "VERILOG_MACRO" in line}

    def test_doom_defines_match_actual_generated_qsf(self) -> None:
        import sys
        import tempfile

        sys.path.insert(0, str(REPO_ROOT / "src" / "nand2doom" / "tools"))
        import quartus  # noqa: E402

        cfg = diagram_config.load_config(REPO_ROOT / "cfg" / "rtl_diagram.json", REPO_ROOT)
        profile = {p.name: p for p in cfg.project("nand2doom").profiles}["de10-lite-synthesis"]
        config = quartus.load_config(REPO_ROOT, "src/nand2doom/cfg/n2d_quartus.json")
        parent = REPO_ROOT / "workdir" / "unit-tests" / "rtl_diagram"
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as tmp:
            quartus.stage(REPO_ROOT, Path(tmp) / "stage", config)
            qsf = (Path(tmp) / "stage" / f"{config['project']}.qsf").read_text(encoding="utf-8")
        fragment = (REPO_ROOT / config["settings"]).read_text(encoding="utf-8")
        generated = self._macros(qsf) | self._macros(fragment)
        self.assertEqual(generated, set(profile.defines), "diagram defines must equal the macros the real Quartus stage writes")
        self.assertEqual(sorted(config["sources"]), sorted(profile.sources), "diagram synthesis sources are the Quartus sources")

    def test_linux_defines_match_generator_source(self) -> None:
        import inspect
        import sys

        sys.path.insert(0, str(REPO_ROOT / "src" / "nand2linux" / "tools"))
        import n2l_quartus  # noqa: E402

        cfg = diagram_config.load_config(REPO_ROOT / "cfg" / "rtl_diagram.json", REPO_ROOT)
        profile = {p.name: p for p in cfg.project("nand2linux").profiles}["de2-115-synthesis"]
        # The single implementation's QSF is checked in and copied verbatim by n2l_quartus.stage_cached
        # (only a ROM parameter trailer is appended), so its VERILOG_MACRO lines are the profile defines.
        self.assertFalse([line for line in inspect.getsource(n2l_quartus.stage_cached).splitlines() if "VERILOG_MACRO" in line],
                         "stage_cached must not inject macros the QSF does not carry")
        fragment = self._macros((REPO_ROOT / "src/nand2linux/fpga/n2l_de2_115.qsf").read_text(encoding="utf-8"))
        self.assertEqual(fragment, set(profile.defines))
        self.assertIn("N2A_DISABLE_ASSERTIONS", fragment)


if __name__ == "__main__":
    unittest.main()
