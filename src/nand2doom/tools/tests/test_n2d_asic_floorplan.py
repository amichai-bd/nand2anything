"""Cheap full-SoC physical-input checks; no EDA tools, PDK or mapped design.

Tcl mocks exercise every placement command and reject changed inventories.
The generated readiness experiment is separately evidenced in the entrant README.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
FLOW = ROOT / "src/nand2doom/asic/openroad"
DESIGN = FLOW / "ihp-sg13g2/n2d_asic_soc__dots_firstmate"
MASTER = "RM_IHPSG13_2P_1024x16_c2_bm_bist"
GROUPS = (("core", 3), ("icache", 18), ("dcache", 36), ("debug", 6),
          ("palette_a", 4), ("framebuffer", 256))


def quote(value):
    return "{" + str(value) + "}"


def obj(name, **methods):
    values = " ".join(f"{key} {quote(value)}" for key, value in methods.items())
    return f"interp alias {{}} {name} {{}} mock_object [dict create {values}]\n"


def ports():
    names = ("clk_i clock_ready_i halt_ack_o initialized_o ps2_clk_i ps2_data_i "
             "reset_active_o reset_ni uart_rx_i uart_tx_o scan_capture_i "
             "scan_ir_i[0] scan_ir_i[1] scan_shift_i scan_tck_i scan_tdi_i "
             "scan_tdo_o scan_update_i scan_update_ir_i sdram_cas_n_o sdram_cke_o "
             "sdram_clk_o sdram_cs_n_o sdram_dq_oe_o sdram_ras_n_o sdram_we_n_o "
             "vga_clk_o vga_hsync_o vga_vsync_o").split()
    for bus, width in (("sdram_address_o", 13), ("sdram_bank_o", 2),
                       ("sdram_dq_i", 16), ("sdram_dq_o", 16), ("sdram_dqm_o", 2),
                       ("vga_red_o", 4), ("vga_green_o", 4), ("vga_blue_o", 4)):
        names.extend(f"{bus}[{bit}]" for bit in range(width))
    return names


def db_mock(names=(), port_names=(), width=402610, site_width=480, grid=5,
            master_name=MASTER, wrong_direction=False):
    code = """
proc mock_object {methods method args} { return [dict get $methods $method] }
namespace eval ord { proc get_db {} { return db }; proc get_db_block {} { return block } }
proc place_macro {args} { puts [join [linsert $args 0 macro] |] }
proc place_pin {args} { puts [join [linsert $args 0 pin] |] }
"""
    code += obj("sram", isBlock=1, getName=master_name, getWidth=width, getHeight=385370)
    code += obj("std", isBlock=0)
    code += obj("site", getWidth=site_width, getHeight=3780)
    code += obj("lib", findSite="site")
    code += obj("tech", getManufacturingGrid=grid)
    code += obj("db", findMaster="sram", getLibs="lib", getTech="tech")
    code += obj("core", xMin=100320, yMin=102060, xMax=9099840, yMax=9102240)
    code += obj("die", xMin=0, yMin=0, xMax=9200000, yMax=9200000)
    code += obj("logic", getMaster="std")
    for i, name in enumerate(names):
        code += obj(f"inst{i}", getMaster="sram", getName=name)
    for i, name in enumerate(port_names):
        direction = "INPUT" if re.search(r"_i(?:\[\d+\])?$", name) else "OUTPUT"
        code += obj(f"term{i}", getName=name, getSigType="SIGNAL",
                    getIoType="INOUT" if wrong_direction else direction)
    code += obj("supply", getSigType="POWER")
    code += obj("block", getName="n2d_asic_soc", getDbUnitsPerMicron=1000,
                getCoreArea="core", getDieArea="die",
                getInsts="logic " + " ".join(f"inst{i}" for i in range(len(names))),
                getBTerms="supply " + " ".join(f"term{i}" for i in range(len(port_names))))
    return code


@unittest.skipUnless(shutil.which("tclsh"), "tclsh is required for physical Tcl mocks")
class PhysicalTcl(unittest.TestCase):
    def run_tcl(self, prefix, filename, succeeds=True):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "check.tcl"
            script.write_text(prefix + f"\nsource {quote(DESIGN / filename)}\n")
            result = subprocess.run(["tclsh", str(script)], text=True,
                                    capture_output=True, timeout=10)
        if succeeds:
            self.assertEqual(0, result.returncode, result.stderr)
        else:
            self.assertNotEqual(0, result.returncode, result.stdout)
        return result

    @staticmethod
    def names():
        return [rf"u_system.u_{group}.g_bank\[{i}\].u_sram"
                for group, count in GROUPS for i in range(count)]

    def test_all_macros_deterministic_facing_inside_core(self):
        names = self.names()
        result = self.run_tcl(db_mock(names=list(reversed(names))), "macros.tcl")
        lines = result.stdout.splitlines()
        self.assertEqual(323, len(lines))
        rectangles = []
        for index, (name, line) in enumerate(zip(names, lines)):
            fields = line.split("|")
            self.assertEqual(["macro", "-macro_name", name, "-location"], fields[:4])
            row, col = divmod(index, 18)
            if row % 2:
                col = 17 - col
            x, y = map(float, fields[4].split())
            self.assertAlmostEqual(300 + 480 * col, x)
            self.assertAlmostEqual(302.4 + 480.06 * row, y)
            self.assertEqual(["-orientation", "R0" if row % 2 else "MX", "-exact"], fields[5:])
            self.assertTrue(100.32 <= x < x + 402.61 <= 9099.84)
            self.assertTrue(102.06 <= y < y + 385.37 <= 9102.24)
            for coordinate in (x, y):
                self.assertAlmostEqual(round(coordinate / .005), coordinate / .005)
            rectangles.append((x, y, x + 402.61, y + 385.37))
        for i, a in enumerate(rectangles):
            for b in rectangles[:i]:
                self.assertFalse(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3])

    def test_macro_inventory_and_views_fail_closed(self):
        names = self.names()
        cases = [dict(names=names[:-1]), dict(names=names + [names[-1]]),
                 dict(names=["unknown.u_sram"] + names[1:]),
                 dict(names=names, master_name="mock_sram"),
                 dict(names=names, width=402600), dict(names=names, site_width=500),
                 dict(names=names, grid=10)]
        for args in cases:
            with self.subTest(args=list(args)):
                result = self.run_tcl(db_mock(**args), "macros.tcl", succeeds=False)
                self.assertEqual("", result.stdout)  # no partial placement

    def test_all_pins_are_explicit_unique_and_on_grid(self):
        result = self.run_tcl(db_mock(port_names=list(reversed(ports()))), "io.tcl")
        pins, sides = {}, {"bottom": 0, "left": 0, "right": 0, "top": 0}
        for line in result.stdout.splitlines():
            fields = line.split("|")
            self.assertEqual("pin", fields[0])
            name, layer = fields[2], fields[4]
            x, y = map(float, fields[6].split())
            self.assertEqual("-force_to_die_boundary", fields[-1])
            side = ("right" if name.startswith("sdram_") else
                    "top" if name.startswith("vga_") else
                    "left" if name.startswith("scan_") else "bottom")
            sides[side] += 1
            self.assertEqual("Metal3" if side in {"left", "right"} else "Metal2", layer)
            self.assertTrue(0 <= x <= 9200 and 0 <= y <= 9200)
            self.assertEqual({"bottom": 0, "top": 9200, "left": 0, "right": 9200}[side],
                             x if side in {"left", "right"} else y)
            coordinate, pitch = (y, .48) if layer == "Metal3" else (x, .42)
            self.assertAlmostEqual(round(coordinate / pitch), coordinate / pitch)
            self.assertNotIn((layer, x, y), pins.values())
            pins[name] = (layer, x, y)
        self.assertEqual(set(ports()), set(pins))
        self.assertEqual(dict(bottom=10, left=9, right=56, top=15), sides)
        self.assertEqual(("Metal2", 729.960, 0), pins["clk_i"])
        self.assertEqual(("Metal3", 9200, 837.600), pins["sdram_address_o[12]"])

    def test_changed_ports_or_directions_fail_before_placement(self):
        for args in (dict(port_names=ports()[:-1]), dict(port_names=ports() + ["extra_i"]),
                     dict(port_names=ports(), wrong_direction=True)):
            result = self.run_tcl(db_mock(**args), "io.tcl", succeeds=False)
            self.assertEqual("", result.stdout)

    def test_admission_rechecks_neutral_bundle_and_rejects_timing_override(self):
        prefix = db_mock() + """
set ::env(N2A_SOC_ROOT) /neutral/root
set ::env(N2A_SOC_INPUTS) /neutral/prepared/n2d
set ::env(SDC_FILE) /neutral/prepared/n2d/reference.sdc
set ::env(N2A_CLOCK_PERIOD) 40
rename exec real_exec
proc exec {args} { puts [join $args |] }
"""
        result = self.run_tcl(prefix, "admit.tcl")
        self.assertIn("python3|-B|/neutral/root/tools/asic/soc_baseline/prepare.py|"
                      "--verify|/neutral/prepared/n2d", result.stdout)
        for override in ("set ::env(SDC_FILE) /entrant.sdc", "set ::env(N2A_CLOCK_PERIOD) 20",
                         "unset ::env(N2A_SOC_ROOT)"):
            result = self.run_tcl(prefix + override + "\n", "admit.tcl", succeeds=False)
            self.assertEqual("", result.stdout)

    def test_power_grid_and_rows_use_supported_commands(self):
        commands = ("add_global_connection global_connect set_voltage_domain define_pdn_grid "
                    "add_pdn_ring add_pdn_stripe add_pdn_connect cut_rows").split()
        mock = "\n".join(f"proc {c} {{args}} {{ puts [list {c} {{*}}$args] }}" for c in commands)
        lines = self.run_tcl(mock, "pdn.tcl").stdout.splitlines()
        for pin, net in (("VDD!", "VDD"), ("VDDARRAY!", "VDD"), ("VSS!", "VSS")):
            self.assertIn(f"add_global_connection -net {net} -pin_pattern {{^{pin}$}} "
                          + ("-ground" if net == "VSS" else "-power"), lines)
        self.assertIn("add_pdn_stripe -grid core_grid -layer TopMetal2 -width 4.0 "
                      "-pitch 151.2 -offset 19.6 -extend_to_core_ring", lines)
        for layers in ("Metal4 Metal5", "Metal5 TopMetal1"):
            self.assertIn(f"add_pdn_connect -grid sram_grid -layers {{{layers}}}", lines)
        self.assertEqual("cut_rows -halo_width_x 12 -halo_width_y 15 -row_min_width 20\n",
                         self.run_tcl(mock, "rows.tcl").stdout)


@unittest.skipUnless(shutil.which("make"), "GNU Make required for config checks")
class Config(unittest.TestCase):
    def make_config(self, design="n2d_asic_soc", platform="ihp-sg13g2", prepared=True):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp)
            if prepared:
                (bundle / "prepared.json").write_text("{}")
            (bundle / "inputs.mk").write_text(
                f"export DESIGN_NAME = {design}\nexport PLATFORM = {platform}\n"
                "export VERILOG_FILES = neutral.sv\nexport SDC_FILE = neutral.sdc\n")
            text = (f"N2A_SOC_INPUTS := {bundle}\ninclude {DESIGN / 'config.mk'}\n"
                    "all:\n\t@echo $(DESIGN_NAME) $(DESIGN_NICKNAME) $(VERILOG_FILES) $(SDC_FILE)\n"
                    "\t@test -f $(FOOTPRINT_TCL) -a -f $(PDN_TCL) -a -f $(MACRO_PLACEMENT_TCL)\n")
            return subprocess.run(["make", "--no-print-directory", "-f", "-"], input=text,
                                  text=True, capture_output=True, timeout=10)

    def test_config_consumes_neutral_inputs_and_resolves_hooks(self):
        result = self.make_config()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("n2d_asic_soc n2d_asic_soc__dots_firstmate neutral.sv neutral.sdc", result.stdout)
        text = (DESIGN / "config.mk").read_text() + (FLOW / "n2d_asic_soc__dots_firstmate.mk").read_text()
        for name in ("VERILOG_FILES", "VERILOG_DEFINES", "SDC_FILE", "SYNTH_SCRIPT",
                     "SYNTH_NETLIST_FILES", "ADDITIONAL_LIBS", "ADDITIONAL_LEFS"):
            self.assertNotRegex(text, rf"(?m)^\s*(?:export\s+)?{name}\s*[:+?]?=")
        self.assertFalse(list(DESIGN.rglob("*.sdc")))
        self.assertNotIn("SKIP_REPAIR", text)
        self.assertNotIn("REMOVE_ABC_BUFFERS", text)

    def test_missing_wrong_or_subset_bundle_rejected(self):
        for kwargs in (dict(prepared=False), dict(design="n2d_cpu"), dict(platform="sky130hd")):
            self.assertNotEqual(0, self.make_config(**kwargs).returncode)


if __name__ == "__main__":
    unittest.main()
