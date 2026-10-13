"""Static checks of the hack_cpu OpenROAD-flow-scripts configs on every
platform in cfg/asic.json (wiki/tools/asic/SPEC.md).

No OpenROAD, Yosys, or PDK is required. The shared design include names
hack_cpu and hack_alu only (no RAM backend or smoke composition); each
platform config includes it and sets only PLATFORM, the SDC, the corner and
placement knobs; each SDC defaults to the 25 MHz product clock in the
platform's time unit and honours the N2A_CLOCK_PERIOD study override.
"""
import json
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[4]
OPENROAD = ROOT / "src/nand2tetris/asic/openroad"
PLATFORMS = json.loads((ROOT / "cfg/asic.json").read_text())["platforms"]
PRODUCT_PERIOD_NS = 40.0
PLATFORM_KEYS = {"PLATFORM", "SDC_FILE", "CORNER", "CORE_UTILIZATION",
                 "PLACE_DENSITY_LB_ADDON", "TNS_END_PERCENT"}


def exports(text):
    return dict(re.findall(r"^export\s+(\w+)\s*\??=\s*(.*?)\s*$", text, re.M))


class HackCpuAsicConfigs(unittest.TestCase):
    def test_shared_design_include(self):
        text = (OPENROAD / "hack_cpu.mk").read_text()
        values = exports(text)
        self.assertEqual("hack_cpu", values["DESIGN_NAME"])
        self.assertEqual("slang", values["SYNTH_HDL_FRONTEND"])
        self.assertEqual("-DSYNTHESIS", values["VERILOG_DEFINES"])
        self.assertNotIn("PLATFORM", values)
        self.assertIn("$(_N2A_DESIGN_HERE)/../../../../", text)
        files = re.findall(r"\$\(N2A_ROOT\)/(\S+\.sv)", text)
        self.assertEqual(["src/nand2tetris/rtl/core/hack_alu.sv",
                          "src/nand2tetris/rtl/core/hack_cpu.sv"], files)
        self.assertEqual((OPENROAD / "../../../..").resolve(), ROOT)
        for name in files:
            self.assertTrue((ROOT / name).is_file(), name)
        self.assertNotIn("`ifdef", text)

    def test_every_platform_config(self):
        self.assertEqual({"sky130hd", "ihp-sg13g2", "asap7"}, set(PLATFORMS))
        for platform, facts in PLATFORMS.items():
            with self.subTest(platform=platform):
                here = OPENROAD / platform / "hack_cpu"
                config = (here / "config.mk").read_text()
                sdc = (here / "constraint.sdc").read_text()
                self.assertIn("include $(_N2A_HERE)/../../hack_cpu.mk", config)
                values = exports(config)
                self.assertEqual(platform, values["PLATFORM"])
                self.assertEqual("$(_N2A_HERE)/constraint.sdc", values["SDC_FILE"])
                self.assertLessEqual(set(values), PLATFORM_KEYS)
                self.assertIn("current_design hack_cpu", sdc)
                self.assertIn("set clk_port_name clk_i", sdc)
                period = float(re.search(r"^set clk_period (\S+)$", sdc, re.M).group(1))
                self.assertAlmostEqual(PRODUCT_PERIOD_NS, period * facts["time_unit_ns"])
                self.assertIn("set clk_period $::env(N2A_CLOCK_PERIOD)", sdc)
                self.assertIn("create_clock -name $clk_name -period $clk_period $clk_port", sdc)
                self.assertNotIn("`ifdef", config + sdc)


if __name__ == "__main__":
    unittest.main()
