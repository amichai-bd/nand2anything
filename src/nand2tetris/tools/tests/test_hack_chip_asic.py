"""Static checks of the Hack full-chip and logic-only OpenROAD-flow-scripts
inputs (wiki/src/nand2tetris/system/HAS.md#asic-chip, wiki/tools/asic/SPEC.md).

No OpenROAD, Yosys or PDK is required.
- hack_computer_core (logic only) has a config on every platform in
  cfg/asic.json, each a 25 MHz SDC with the study-period hook, and lists no
  memory backend.
- hack_chip is IHP-only: its include selects the IHP SRAM backends; its pad
  lists name every pad instance of hack_chip.sv exactly once, twelve per side;
  macros.tcl places every SRAM bank the composition generates exactly once,
  inside CORE_AREA; the clock is the clock pad's core pin at 40 ns; the macro
  and supply views come from N2A_IHP_SRAM, whose files cfg/asic.json pins.
"""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[4]
OPENROAD = ROOT / "src/nand2tetris/asic/openroad"
ASIC = json.loads((ROOT / "cfg/asic.json").read_text())
PLATFORMS = ASIC["platforms"]
CHIP = OPENROAD / "ihp-sg13g2/hack_chip"
CHIP_RTL = ROOT / "src/nand2tetris/rtl/system/hack_chip.sv"
PRODUCT_PERIOD_NS = 40.0
PLATFORM_KEYS = {"PLATFORM", "SDC_FILE", "CORNER", "CORE_UTILIZATION",
                 "PLACE_DENSITY_LB_ADDON", "TNS_END_PERCENT"}


def exports(text):
    """`export NAME = value` assignments, continuation lines joined."""
    joined = re.sub(r"\\\n\s*", " ", text)
    return dict(re.findall(r"^export\s+(\w+)\s*\+?\??=\s*(.*?)\s*$", joined, re.M))


def sources(include):
    return re.findall(r"\$\(N2A_ROOT\)/(\S+\.sv)", include.read_text())


class LogicOnlyCore(unittest.TestCase):
    def test_include_lists_logic_only(self):
        listed = sources(OPENROAD / "hack_computer_core.mk")
        self.assertEqual("hack_computer_core", exports((OPENROAD / "hack_computer_core.mk").read_text())["DESIGN_NAME"])
        self.assertIn("src/nand2tetris/rtl/system/hack_computer_core.sv", listed)
        for name in listed:
            self.assertTrue((ROOT / name).is_file(), name)
            self.assertNotRegex(name, r"n2a_(rom|sync_ram|sdp_ram|tdp_ram)|/dv/|hack_chip")

    def test_every_platform_config(self):
        for platform, facts in PLATFORMS.items():
            with self.subTest(platform=platform):
                here = OPENROAD / platform / "hack_computer_core"
                config = (here / "config.mk").read_text()
                sdc = (here / "constraint.sdc").read_text()
                self.assertIn("include $(_N2A_HERE)/../../hack_computer_core.mk", config)
                values = exports(config)
                self.assertEqual(platform, values["PLATFORM"])
                self.assertLessEqual(set(values), PLATFORM_KEYS)
                self.assertIn("current_design hack_computer_core", sdc)
                period = float(re.search(r"^set clk_period (\S+)$", sdc, re.M).group(1))
                self.assertAlmostEqual(PRODUCT_PERIOD_NS, period * facts["time_unit_ns"])
                self.assertIn("set clk_period $::env(N2A_CLOCK_PERIOD)", sdc)


class FullChip(unittest.TestCase):
    def setUp(self):
        self.config = exports((CHIP / "config.mk").read_text())
        self.rtl = CHIP_RTL.read_text()

    def test_ihp_only_with_ihp_backends(self):
        self.assertEqual(["ihp-sg13g2"],
                         sorted(p.parent.parent.name for p in OPENROAD.glob("*/hack_chip/config.mk")))
        listed = sources(OPENROAD / "hack_chip.mk")
        for name in ("src/common/rtl/n2a_sync_ram_wt_ihp.sv", "src/common/rtl/n2a_sdp_ram_ihp.sv",
                     "src/nand2tetris/rtl/system/hack_chip.sv"):
            self.assertIn(name, listed)
        for name in listed:
            self.assertTrue((ROOT / name).is_file(), name)
            self.assertNotIn("/dv/", name)
        self.assertEqual("ihp-sg13g2", self.config["PLATFORM"])
        self.assertEqual("$(PLATFORM_DIR)/pad.tcl", self.config["FOOTPRINT_TCL"])

    def test_pad_lists_cover_every_pad_once(self):
        instances = re.findall(r"^\s*(?:\(\* keep \*\)\s*)?sg13g2_IOPad\w+\s+(sg13g2_IOPad_\w+)\s*\(",
                               self.rtl, re.M)
        self.assertEqual(48, len(instances))
        placed = []
        for side in ("NORTH", "EAST", "SOUTH", "WEST"):
            row = self.config[f"IO_{side}_PINS"].split()
            self.assertEqual(12, len(row), side)
            placed += row
        self.assertEqual(sorted(instances), sorted(placed))
        for supply in ("vdd", "vss", "iovdd", "iovss"):
            self.assertEqual(2, sum(name.startswith(f"sg13g2_IOPad_{supply}_") for name in placed))

    def test_clock_pad_and_product_period(self):
        sdc = (CHIP / "constraint.sdc").read_text()
        self.assertIn("current_design hack_chip", sdc)
        self.assertIn("set clk_pin_name sg13g2_IOPad_clk/p2c", sdc)
        self.assertIn("sg13g2_IOPadIn     sg13g2_IOPad_clk (.pad(clk_pad), .p2c(clk));", self.rtl)
        self.assertEqual(PRODUCT_PERIOD_NS,
                         float(re.search(r"^set clk_period (\S+)$", sdc, re.M).group(1)))
        self.assertIn("set clk_period $::env(N2A_CLOCK_PERIOD)", sdc)
        self.assertIn("create_clock -name $clk_name -period $clk_period [get_pins $clk_pin_name]", sdc)

    def test_macros_placed_once_inside_core(self):
        placements = re.findall(
            r"place_macro -macro_name \{(\S+)\} -location \{(\S+) (\S+)\} -orientation (R0|MX)",
            (CHIP / "macros.tcl").read_text())
        names = [name.replace("\\", "") for name, *_ in placements]
        expected = ([f"u_computer.u_ram.g_bank[{i}].u_sram" for i in range(4)]
                    + [f"u_computer.u_screen.g_bank[{i}].u_sram" for i in range(2)]
                    + [f"u_computer.u_scan.u_enabled.g_bank[{i}].u_sram" for i in range(8)])
        self.assertEqual(sorted(expected), sorted(names))
        x0, y0, x1, y1 = map(float, self.config["CORE_AREA"].split())
        sizes = {"u_scan": (402.61, 385.37)}
        for name, x, y, orientation in placements:
            width, height = sizes.get(name.split(".")[1], (416.64, 618.3))
            with self.subTest(macro=name):
                self.assertTrue(x0 <= float(x) and float(x) + width <= x1)
                self.assertTrue(y0 <= float(y) and float(y) + height <= y1)

    def test_sram_views_are_pinned(self):
        pinned = set(ASIC["ihp_sram"]["files"])
        text = (CHIP / "config.mk").read_text()
        macros = dict(re.findall(r"^(_N2A_[12]P) = (\S+)$", text, re.M))
        self.assertEqual({"_N2A_1P", "_N2A_2P"}, set(macros))
        used = 0
        for kind, cell in macros.items():
            for view in re.findall(rf"\$\(N2A_IHP_SRAM\)/(\w+/)\$\({kind}\)(\S*)", text):
                self.assertIn(view[0] + cell + view[1], pinned)
                used += 1
        self.assertEqual(12, used)  # per macro: LEF, GDS, three corner libs, synthesis lib
        self.assertEqual(ASIC["ihp_sram"]["env"], "N2A_IHP_SRAM")
        for name, digest in ASIC["ihp_sram"]["files"].items():
            self.assertRegex(digest, r"^[0-9a-f]{64}$", name)


if __name__ == "__main__":
    unittest.main()
