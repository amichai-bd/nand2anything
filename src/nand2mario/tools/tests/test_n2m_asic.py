"""Static checks of the nand2mario ASIC chip inputs (wiki/src/nand2mario/chip/HAS.md).

No OpenROAD, Yosys or PDK is required. The core design facts list exactly
the n2m_chip target's product sources with the ASIC RAM backends; every
platform config includes its shared file, sets only allowed keys and
constrains the 25 MHz product clock in the platform unit with the study
override; the IHP chip places every pad instance of n2m_chip exactly once;
and no source list holds both n2m_dual_port_ram backends (Quartus lists
never hold the ASIC one).
"""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[4]
OPENROAD = ROOT / "src/nand2mario/asic/openroad"
PLATFORMS = json.loads((ROOT / "cfg/asic.json").read_text())["platforms"]
TARGETS = json.loads((ROOT / "src/nand2mario/cfg/targets.json").read_text())["targets"]
PRODUCT_PERIOD_NS = 40.0
PORTABLE_RAM = "src/nand2mario/rtl/memory/n2m_dual_port_ram.sv"
ASIC_RAM = "src/nand2mario/rtl/memory/n2m_dual_port_ram_asic.sv"
CORE_KEYS = {"PLATFORM", "SDC_FILE", "CORNER", "CORE_UTILIZATION", "PLACE_DENSITY_LB_ADDON",
             "TNS_END_PERCENT", "SYNTH_MOCK_LARGE_MEMORIES"}


def exports(text):
    return dict(re.findall(r"^export\s+(\w+)\s*[:?]?=\s*(.*?)\s*$", text, re.M))


def mk_sources(text):
    return re.findall(r"\$\(N2A_ROOT\)/(\S+\.sv)", text)


def pad_instances():
    text = (ROOT / "src/nand2mario/rtl/system/n2m_chip.sv").read_text()
    return re.findall(r"^\s*(?:\(\* keep \*\)\s*)?sg13g2_IOPad\w+\s+(sg13g2_IOPad_\w+)", text, re.M)


class CoreDesign(unittest.TestCase):
    def test_core_sources_follow_the_chip_target(self):
        text = (OPENROAD / "n2m_chip_core.mk").read_text()
        self.assertEqual("n2m_chip_core", exports(text)["DESIGN_NAME"])
        self.assertEqual("slang", exports(text)["SYNTH_HDL_FRONTEND"])
        self.assertEqual("-DSYNTHESIS", exports(text)["VERILOG_DEFINES"])
        expected = []
        for source in TARGETS["n2m_chip"]["sources"]:
            if "/dv/" in source or source.endswith("/n2m_chip.sv"):
                continue
            if source == PORTABLE_RAM:
                expected += ["src/common/rtl/n2a_sync_ram_wt.sv", ASIC_RAM]
            else:
                expected.append(source)
        self.assertEqual(expected, mk_sources(text))
        for source in expected:
            self.assertTrue((ROOT / source).is_file(), source)
        self.assertNotIn("`ifdef", text)

    def test_chip_design_adds_only_the_chip_top(self):
        text = (OPENROAD / "n2m_chip.mk").read_text()
        self.assertEqual("n2m_chip", exports(text)["DESIGN_NAME"])
        self.assertIn("include $(_N2A_CHIP_HERE)/n2m_chip_core.mk", text)
        self.assertIn("filter-out %/n2a_sync_ram_wt.sv", text)
        self.assertEqual(["src/common/rtl/n2a_sync_ram_wt_ihp.sv", "src/nand2mario/rtl/system/n2m_chip.sv"],
                         mk_sources(text))
        self.assertEqual(["ihp-sg13g2"], sorted(p.parent.parent.name for p in OPENROAD.glob("*/n2m_chip/config.mk")))

    def test_core_only_configs_on_every_platform(self):
        self.assertEqual({"sky130hd", "ihp-sg13g2", "asap7"}, set(PLATFORMS))
        for platform, facts in PLATFORMS.items():
            with self.subTest(platform=platform):
                here = OPENROAD / platform / "n2m_chip_core"
                config = (here / "config.mk").read_text()
                sdc = (here / "constraint.sdc").read_text()
                self.assertIn("include $(_N2A_HERE)/../../n2m_chip_core.mk", config)
                values = exports(config)
                self.assertLessEqual(set(values), CORE_KEYS)
                self.assertEqual(platform, values["PLATFORM"])
                self.assertEqual("1", values["SYNTH_MOCK_LARGE_MEMORIES"])
                self.assertIn("current_design n2m_chip_core", sdc)
                self.assertIn("set clk_port_name clk_i", sdc)
                period = float(re.search(r"^set clk_period (\S+)$", sdc, re.M).group(1))
                self.assertAlmostEqual(PRODUCT_PERIOD_NS, period * facts["time_unit_ns"])
                self.assertIn("set clk_period $::env(N2A_CLOCK_PERIOD)", sdc)


class IhpChip(unittest.TestCase):
    def setUp(self):
        self.here = OPENROAD / "ihp-sg13g2/n2m_chip"
        self.config = (self.here / "config.mk").read_text()

    def test_every_pad_is_placed_once(self):
        placed = []
        for side in ("SOUTH", "EAST", "NORTH", "WEST"):
            block = re.search(rf"^export IO_{side}_PINS = \\\n((?:\s+sg13g2_IOPad_\w+(?: \\)?\n)+)",
                              self.config + "\n", re.M)
            self.assertIsNotNone(block, side)
            names = re.findall(r"sg13g2_IOPad_\w+", block.group(1))
            self.assertLessEqual(len(names), 17, side)
            placed += names
        instances = pad_instances()
        self.assertEqual(67, len(instances))
        self.assertEqual(8, sum(1 for name in instances if re.match(r"sg13g2_IOPad_(io)?v(dd|ss)_\d$", name)))
        self.assertEqual(sorted(instances), sorted(placed))
        self.assertEqual(len(placed), len(set(placed)))

    def test_footprint_power_and_clock(self):
        values = exports(self.config)
        self.assertEqual("ihp-sg13g2", values["PLATFORM"])
        self.assertEqual("$(FLOW_HOME)/platforms/ihp-sg13g2/pad.tcl", values["FOOTPRINT_TCL"])
        self.assertEqual("$(_N2A_HERE)/pdn.tcl", values["PDN_TCL"])
        self.assertIn("include $(_N2A_HERE)/../../n2m_chip.mk", self.config)
        self.assertIn("$(N2A_IHP_SRAM)/lef/$(_N2M_1P).lef", self.config)
        self.assertIn("sg13g2_IOPadIn", values.get("DONT_USE_CELLS", "") + self.config)
        sdc = (self.here / "constraint.sdc").read_text()
        self.assertIn("current_design n2m_chip", sdc)
        self.assertIn("set clk_period 40.0", sdc)
        self.assertIn("set clk_period $::env(N2A_CLOCK_PERIOD)", sdc)
        self.assertIn("create_clock -name $clk_name -period $clk_period [get_pins sg13g2_IOPad_clk/p2c]", sdc)
        pdn = (self.here / "pdn.tcl").read_text()
        self.assertIn("-connect_to_pads", pdn)
        self.assertIn("RM_IHPSG13_1P_", pdn)


class RamBackendSelection(unittest.TestCase):
    def test_one_backend_per_list(self):
        lists = [(f"target {name}", target["sources"]) for name, target in TARGETS.items()]
        for path in sorted((ROOT / "src/nand2mario/cfg").glob("*quartus*.json")):
            config = json.loads(path.read_text())
            lists.append((path.name, config.get("sources", [])))
            self.assertNotIn(ASIC_RAM, config.get("sources", []), path.name)
        seen_asic = 0
        for name, sources in lists:
            with self.subTest(list=name):
                self.assertFalse({PORTABLE_RAM, ASIC_RAM} <= set(sources), "both backends")
                if ASIC_RAM in sources:
                    seen_asic += 1
                    self.assertTrue(name.endswith("_asic_ram") or name.startswith("target n2m_dual_port_ram_shared"),
                                    name)
        self.assertEqual(5, seen_asic)


if __name__ == "__main__":
    unittest.main()
