"""Source checks for the first hack_cpu sky130hd OpenROAD-flow-scripts config.

No OpenROAD, Yosys, or PDK is required. The config must name hack_cpu and
hack_alu only, at the 25 MHz Hack integration clock, and must not pull a
RAM backend or the smoke composition into the floorplan.
"""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[4]
HERE = ROOT / "src/nand2tetris/asic/openroad/sky130hd/hack_cpu"


class HackCpuSky130Floorplan(unittest.TestCase):
    def test_config_is_hack_cpu_on_sky130hd_at_25_mhz(self):
        config = (HERE / "config.mk").read_text()
        sdc = (HERE / "constraint.sdc").read_text()
        self.assertEqual((HERE / "../../../../../..").resolve(), ROOT)
        self.assertIn("export DESIGN_NAME = hack_cpu", config)
        self.assertIn("export PLATFORM = sky130hd", config)
        self.assertIn("export SYNTH_HDL_FRONTEND = slang", config)
        self.assertIn("export VERILOG_DEFINES = -DSYNTHESIS", config)
        self.assertIn("../../../../../../", config)
        files = re.findall(r"\$\(N2A_ROOT\)/(\S+)", config)
        self.assertEqual(files, [
            "src/nand2tetris/rtl/core/hack_alu.sv",
            "src/nand2tetris/rtl/core/hack_cpu.sv",
        ])
        self.assertNotIn("`ifdef", config)
        self.assertNotIn("`ifdef", sdc)
        self.assertIn("current_design hack_cpu", sdc)
        self.assertIn("set clk_port_name clk_i", sdc)
        self.assertIn("set clk_period 40.0", sdc)
        self.assertIn("create_clock -name $clk_name -period $clk_period $clk_port", sdc)
        for name in ("hack_alu.sv", "hack_cpu.sv"):
            self.assertTrue((ROOT / "src/nand2tetris/rtl/core" / name).is_file())


if __name__ == "__main__":
    unittest.main()
