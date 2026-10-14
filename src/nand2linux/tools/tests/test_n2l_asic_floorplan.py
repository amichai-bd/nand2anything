"""Source-only full Linux geometry checks; no EDA tools, PDK or mapped artifact.

The independent expected membership follows the coarse full-top hierarchy.
Tcl mocks prove commands/guards, not final-state preservation or equivalence.
"""
from collections import Counter
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
FLOW = ROOT / "src/nand2linux/asic/openroad"
DESIGN = FLOW / "ihp-sg13g2/n2l_asic_core__dots_firstmate"
MASTER = "RM_IHPSG13_2P_1024x16_c2_bm_bist"


def expected_macros():
    """Exact independent 328-name oracle with expected 20 x 20 slot locations."""
    slots = {}
    for lane in range(4):
        for writer, reader, dx, dy in (("a", "a", 0, 0), ("b", "a", 1, 0),
                                      ("a", "b", 0, 1), ("b", "b", 1, 1)):
            for bank in range(16):
                name = (f"u_n2l_soc.u_n2l_hostwin.g_lane[{lane}].u_plane."
                        f"u_{writer}_for_{reader}.u_enabled.g_bank[{bank}].g_slice[0].u_sram")
                slots[name] = (12 * (lane % 2) + 2 * (bank % 4) + dx,
                               12 * (lane // 2) + 2 * (bank // 4) + dy)
    cache_index = 0
    for cache, array, banks, slices in (("i", "data", 4, 8), ("i", "tag", 1, 10),
                                       ("d", "data", 1, 8), ("d", "tag", 1, 6)):
        for bank in range(banks):
            for part in range(slices):
                name = (f"u_n2l_soc.u_rv_{cache}cache.u_rv_cache_top.u_rv_cache_pipe_wrap."
                        f"u_rv_cache_array_{array}.u_ram.g_bank[{bank}].g_slice[{part}].u_sram")
                row, col = 8 + cache_index // 14, cache_index % 14
                slots[name] = (13 - col if row % 2 else col, row)
                cache_index += 1
    for bank in range(8):
        name = ("gen_boot_dma_board.u_n2l_boot_dma_board.u_engine.u_rx."
                f"u_payload_ram.u_enabled.g_bank[{bank}].g_slice[0].u_sram")
        slots[name] = (8 + bank % 4, bank // 4)
    for kind, row in (("font", 18), ("text", 19)):
        for lane in range(4):
            name = (f"u_n2l_soc.u_n2l_vga.u_n2l_vga_ram_{kind}.g_lane[{lane}]."
                    "u_bus.u_ram.u_ram.u_enabled.g_bank[0].g_slice[0].u_sram")
            slots[name] = (8 + lane, row)
    return slots


def expected_ports():
    """Full 51-input/172-output bit boundary, including constants and aliases."""
    inputs = {name: 1 for name in (
        "clk clk_mem clk_sdram clk_vga clk_vga_dac clocks_valid async_reset status_key "
        "jtag_tck jtag_tdi jtag_capture jtag_shift jtag_update jtag_update_ir "
        "UART_RX PS2_CLK PS2_DAT").split()}
    inputs.update(jtag_ir=2, DRAM_DQ_i=32)
    outputs = {name: 1 for name in (
        "jtag_tdo UART_TX VGA_HS VGA_VS VGA_CLK VGA_BLANK_N VGA_SYNC_N "
        "DRAM_CAS_N DRAM_CKE DRAM_CLK DRAM_CS_N DRAM_DQ_oe DRAM_RAS_N DRAM_WE_N").split()}
    outputs.update(LEDR=18, LEDG=9, VGA_R=8, VGA_G=8, VGA_B=8,
                   DRAM_ADDR=13, DRAM_BA=2, DRAM_DQ_o=32, DRAM_DQM=4)
    outputs.update({f"HEX{i}": 7 for i in range(8)})
    return [(name if width == 1 else f"{name}[{bit}]", direction)
            for ports, direction in ((inputs, "INPUT"), (outputs, "OUTPUT"))
            for name, width in ports.items() for bit in range(width)]


def escaped(name):
    return name.replace("[", r"\[").replace("]", r"\]")


def quote(value):
    return "{" + str(value) + "}"


def obj(name, **methods):
    values = " ".join(f"{key} {quote(value)}" for key, value in methods.items())
    return f"interp alias {{}} {name} {{}} mock_object [dict create {values}]\n"


def db_mock(names=None, ports=None, width=402610, height=385370,
            site_width=480, site_height=3780, grid=5, master_name=MASTER,
            core=(100320, 102060, 10100160, 10100160),
            die=(0, 0, 10200000, 10200000), top="n2l_asic_core",
            master_found=True, site_found=True):
    names = list(map(escaped, expected_macros())) if names is None else names
    ports = expected_ports() if ports is None else ports
    code = """
proc mock_object {methods method args} { return [dict get $methods $method] }
namespace eval ord { proc get_db {} { return db }; proc get_db_block {} { return block } }
proc place_macro {args} { puts [join [linsert $args 0 macro] |] }
proc place_pin {args} { puts [join [linsert $args 0 pin] |] }
"""
    code += obj("sram", isBlock=1, getName=master_name, getWidth=width, getHeight=height)
    code += obj("std", isBlock=0)
    code += obj("logic", getMaster="std")
    code += obj("site", getWidth=site_width, getHeight=site_height)
    code += obj("lib", findSite="site" if site_found else "NULL")
    code += obj("tech", getManufacturingGrid=grid)
    code += obj("db", findMaster="sram" if master_found else "NULL", getLibs="lib", getTech="tech")
    for name, values in (("core", core), ("die", die)):
        code += obj(name, **dict(zip(("xMin", "yMin", "xMax", "yMax"), values)))
    for i, name in enumerate(names):
        code += obj(f"inst{i}", getMaster="sram", getName=name)
    for i, (name, direction) in enumerate(ports):
        code += obj(f"term{i}", getName=name, getSigType="SIGNAL", getIoType=direction)
    code += obj("power", getSigType="POWER") + obj("ground", getSigType="GROUND")
    code += obj("block", getName=top, getDbUnitsPerMicron=1000,
                getCoreArea="core", getDieArea="die",
                getInsts="logic " + " ".join(f"inst{i}" for i in range(len(names))),
                getBTerms="power ground " + " ".join(f"term{i}" for i in range(len(ports))))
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

    def test_all_macros_exact_facing_grid_aligned_and_nonoverlapping(self):
        expected = expected_macros()
        self.assertEqual(328, len(expected))
        result = self.run_tcl(db_mock(names=list(reversed(list(map(escaped, expected))))), "macros.tcl")
        rectangles, seen = [], set()
        for line in result.stdout.splitlines():
            fields = line.split("|")
            self.assertEqual(["macro", "-macro_name"], fields[:2])
            name = fields[2].replace(r"\[", "[").replace(r"\]", "]")
            self.assertNotIn(name, seen)
            seen.add(name)
            self.assertEqual(escaped(name), fields[2])  # real OpenDB spelling is retained
            col, row = expected[name]
            x, y = map(float, fields[4].split())
            self.assertAlmostEqual(300 + 480 * col, x)
            self.assertAlmostEqual(302.4 + 480.06 * row, y)
            self.assertEqual(["-orientation", "R0" if row % 2 else "MX", "-exact"], fields[5:])
            for value in (x, y, x + 402.61, y + 385.37):
                self.assertAlmostEqual(round(value / .005), value / .005)
            for value, pitch in ((x, .48), (y, 3.78)):
                self.assertAlmostEqual(round(value / pitch), value / pitch)
            self.assertTrue(100.32 <= x - 12 < x + 402.61 + 12 <= 10100.16)
            self.assertTrue(102.06 <= y - 15 < y + 385.37 + 15 <= 10100.16)
            rectangles.append((x - 12, y - 15, x + 402.61 + 12, y + 385.37 + 15))
        self.assertEqual(set(expected), seen)
        for i, a in enumerate(rectangles):
            for b in rectangles[:i]:
                self.assertFalse(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3])

    def test_macro_inventory_and_views_fail_before_any_placement(self):
        names = list(expected_macros())
        cases = (dict(names=names[:-1]), dict(names=names + ["extra.u_sram"]),
                 dict(names=["renamed.u_sram"] + names[1:]),
                 dict(names=names + [escaped(names[0])]), dict(master_name="mock_sram"),
                 dict(width=402600), dict(height=385360), dict(master_found=False),
                 dict(site_found=False), dict(site_width=500), dict(site_height=3800),
                 dict(grid=10), dict(top="n2l_cpu"), dict(core=(100320, 102060, 10000000, 10100160)))
        for args in cases:
            with self.subTest(args=args):
                result = self.run_tcl(db_mock(**args), "macros.tcl", succeeds=False)
                self.assertEqual("", result.stdout)

    def test_malformed_source_geometry_fails_before_any_placement(self):
        name = next(iter(expected_macros()))
        # Inject only after loading the static table; the production script must
        # validate the entire plan, even when the bad entry is visited last.
        for location in ("300 302.4 R90", "300.001 302.4 MX", "300.005 302.4 MX",
                         "0 302.4 MX", "780 302.4 MX", "NaN 302.4 MX", "300 302.4"):
            with self.subTest(location=location):
                injection = f"""
rename source real_source
proc source {{path}} {{
  uplevel 1 [list real_source $path]
  if {{[file tail $path] eq "placements.tcl"}} {{
    dict unset ::n2l_dots_placements {quote(name)}
    dict set ::n2l_dots_placements {quote(name)} {quote(location)}
  }}
}}
"""
                result = self.run_tcl(db_mock() + injection, "macros.tcl", succeeds=False)
                self.assertEqual("", result.stdout)

    def test_all_223_pins_exact_unique_and_on_tracks(self):
        ports = expected_ports()
        self.assertEqual(Counter(INPUT=51, OUTPUT=172), Counter(d for _, d in ports))
        result = self.run_tcl(db_mock(ports=list(reversed(ports))), "io.tcl")
        pins, sides, rectangles = {}, Counter(), []
        for line in result.stdout.splitlines():
            fields = line.split("|")
            self.assertEqual(["pin", "-pin_name"], fields[:2])
            name, layer = fields[2], fields[4]
            x, y = map(float, fields[6].split())
            w, h = map(float, fields[8].split())
            self.assertEqual("-force_to_die_boundary", fields[-1])
            side = ("right" if name.startswith("DRAM_") or name in {"clk_mem", "clk_sdram"} else
                    "top" if name.startswith("VGA_") or name in {"clk_vga", "clk_vga_dac"} else
                    "left" if name.startswith("jtag_") else "bottom")
            sides[side] += 1
            self.assertEqual("Metal3" if side in {"left", "right"} else "Metal2", layer)
            self.assertEqual((1.44, .48) if layer == "Metal3" else (.42, 1.26), (w, h))
            self.assertTrue(0 <= x <= 10200 and 0 <= y <= 10200)
            self.assertEqual({"bottom": 0, "top": 10200, "left": 0, "right": 10200}[side],
                             x if side in {"left", "right"} else y)
            coordinate, pitch = (y, .48) if layer == "Metal3" else (x, .42)
            self.assertAlmostEqual(round(coordinate / pitch), coordinate / pitch)
            self.assertNotIn(name, pins)
            pins[name] = (layer, x, y)
            rectangles.append((x - w / 2, y - h / 2, x + w / 2, y + h / 2))
        self.assertEqual({name for name, _ in ports}, set(pins))
        self.assertEqual(dict(bottom=91, left=9, right=92, top=31), dict(sides))
        for i, a in enumerate(rectangles):
            for b in rectangles[:i]:
                self.assertFalse(a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3])

    def test_port_inventory_direction_top_and_die_fail_before_any_placement(self):
        ports = expected_ports()
        cases = (dict(ports=ports[:-1]), dict(ports=ports + [("extra", "INPUT")]),
                 dict(ports=[("renamed", ports[0][1])] + ports[1:]),
                 dict(ports=[(ports[0][0], "OUTPUT")] + ports[1:]),
                 dict(ports=ports + [ports[0]]), dict(top="n2l_cpu"), dict(grid=10),
                 dict(die=(0, 0, 9200000, 9200000)))
        for args in cases:
            with self.subTest(args=args):
                result = self.run_tcl(db_mock(**args), "io.tcl", succeeds=False)
                self.assertEqual("", result.stdout)

    @staticmethod
    def admission_prefix():
        return db_mock() + """
set ::env(N2A_SOC_ROOT) /neutral/root
set ::env(N2A_SOC_INPUTS) /neutral/prepared/n2l
set ::env(SDC_FILE) /neutral/prepared/n2l/reference.sdc
set ::env(N2A_CLOCK_PERIOD) 40
set ::env(N2L_PLACE_DENSITY) 0.2
set ::env(PLACE_DENSITY) 0.2
rename exec real_exec
proc exec {args} { puts [join $args |] }
"""

    def test_admission_rechecks_bundle_and_propagates_failure(self):
        prefix = self.admission_prefix()
        result = self.run_tcl(prefix, "admit.tcl")
        self.assertEqual("python3|-B|/neutral/root/tools/asic/soc_baseline/prepare.py|"
                         "--verify|/neutral/prepared/n2l|>@|stdout|2>@|stderr\n", result.stdout)
        for override in ("set ::env(SDC_FILE) /entrant.sdc", "set ::env(N2A_CLOCK_PERIOD) 20",
                         "unset ::env(N2A_SOC_ROOT)", "unset ::env(N2A_SOC_INPUTS)",
                         "unset ::env(SDC_FILE)", "proc exec {args} {error {changed source/views}}"):
            with self.subTest(override=override):
                result = self.run_tcl(prefix + override + "\n", "admit.tcl", succeeds=False)
                self.assertEqual("", result.stdout)
        wrong_top = prefix + obj("block", getName="n2l_cpu")
        self.run_tcl(wrong_top, "admit.tcl", succeeds=False)

    def test_density_requires_explicit_finite_supported_positive_fraction(self):
        prefix = self.admission_prefix()
        for value in ("0.01", ".2", "2e-1", "1", "1.0"):
            self.run_tcl(prefix + f"set ::env(N2L_PLACE_DENSITY) {value}\n"
                         f"set ::env(PLACE_DENSITY) {value}\n", "admit.tcl")
        for key in ("N2L_PLACE_DENSITY", "PLACE_DENSITY"):
            for value in ("", "0", "-0.2", "1.01", "NaN", "Inf", "-Inf", "1e999",
                          "1e-999", "auto", "0.2junk", "0.2;puts bad", "0x1"):
                with self.subTest(key=key, value=value):
                    result = self.run_tcl(prefix + f"set ::env({key}) {quote(value)}\n",
                                          "admit.tcl", succeeds=False)
                    self.assertEqual("", result.stdout)
            result = self.run_tcl(prefix + f"unset ::env({key})\n", "admit.tcl", succeeds=False)
            self.assertEqual("", result.stdout)
        self.run_tcl(prefix + "set ::env(PLACE_DENSITY) 0.3\n", "admit.tcl", succeeds=False)

    def test_power_grid_and_rows_preserve_full_macro_supply_contract(self):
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
    def make_config(self, top="n2l_asic_core", platform="ihp-sg13g2", prepared=True,
                    density="0.2", inputs=True, include_bundle=True):
        with tempfile.TemporaryDirectory() as tmp:
            bundle = Path(tmp)
            if prepared:
                (bundle / "prepared.json").write_text("{}")
            if inputs:
                (bundle / "inputs.mk").write_text(
                    f"export DESIGN_NAME = {top}\nexport PLATFORM = {platform}\n"
                    "export VERILOG_FILES = neutral.sv\nexport SDC_FILE = neutral.sdc\n")
            text = f"N2A_SOC_INPUTS := {bundle if include_bundle else ''}\n"
            text += f"N2L_PLACE_DENSITY := {density}\ninclude {DESIGN / 'config.mk'}\n"
            text += ("all:\n\t@echo $(DESIGN_NAME) $(DESIGN_NICKNAME) $(VERILOG_FILES) $(SDC_FILE)\n"
                     "\t@echo $(DIE_AREA) / $(CORE_AREA) / $(PLACE_DENSITY)\n"
                     "\t@test -f $(PRE_FLOORPLAN_TCL) -a -f $(FOOTPRINT_TCL) "
                     "-a -f $(PDN_TCL) -a -f $(MACRO_PLACEMENT_TCL) -a -f $(TAPCELL_TCL)\n")
            return subprocess.run(["make", "--no-print-directory", "-f", "-"], input=text,
                                  text=True, capture_output=True, timeout=10)

    def test_config_uses_neutral_sources_reference_and_own_resolved_hooks(self):
        result = self.make_config()
        self.assertEqual(0, result.returncode, result.stderr)
        self.assertIn("n2l_asic_core n2l_asic_core__dots_firstmate neutral.sv neutral.sdc", result.stdout)
        self.assertIn("0 0 10200 10200 / 100.32 102.06 10100.16 10100.16 / 0.2", result.stdout)
        text = (DESIGN / "config.mk").read_text() + (FLOW / "n2l_asic_core__dots_firstmate.mk").read_text()
        for name in ("VERILOG_FILES", "VERILOG_DEFINES", "SDC_FILE", "SYNTH_SCRIPT",
                     "SYNTH_NETLIST_FILES", "ADDITIONAL_LIBS", "ADDITIONAL_LEFS"):
            self.assertNotRegex(text, rf"(?m)^\s*(?:export\s+)?{name}\s*[:+?]?=")
        physical = "\n".join(p.read_text() for p in DESIGN.iterdir())
        for forbidden in ("workdir/", "guard.py", "verify-final-inventory.py", "N2L_PHYSICAL_ADMISSION_TCL",
                          "SKIP_REPAIR", "REMOVE_ABC_BUFFERS", "create_clock", "set_false_path"):
            self.assertNotIn(forbidden, physical)
        self.assertEqual({".mk", ".tcl"}, {p.suffix for p in DESIGN.iterdir() if p.is_file()})
        self.assertEqual(".mk", (FLOW / "n2l_asic_core__dots_firstmate.mk").suffix)

    def test_missing_wrong_subset_bundle_or_default_density_rejected(self):
        for kwargs in (dict(prepared=False), dict(inputs=False), dict(include_bundle=False),
                       dict(top="n2l_cpu"), dict(platform="sky130hd"), dict(density="")):
            with self.subTest(kwargs=kwargs):
                self.assertNotEqual(0, self.make_config(**kwargs).returncode)


if __name__ == "__main__":
    unittest.main()
