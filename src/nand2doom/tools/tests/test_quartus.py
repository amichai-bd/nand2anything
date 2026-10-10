"""Hardware planner failures and board manifest coverage, without Quartus."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[4]
spec = importlib.util.spec_from_file_location("quartus", ROOT / "src/nand2doom/tools/quartus.py")
quartus = importlib.util.module_from_spec(spec)
spec.loader.exec_module(quartus)
SYSTEM_CLOCK = "u_clock|u_pll|auto_generated|pll1|clk[0]"

# Sanitized Quartus 25.1 Clocks table, retaining its actual field ordering.
CLOCKS = """; Clock Name ; Type ; Period ; Frequency ; Rise ; Fall ; Duty Cycle ; Divide by ; Multiply by ; Phase ; Offset ; Edge List ; Edge Shift ; Inverted ; Master ; Source ; Targets ;
; reference ; Base ; 20.000 ; 50.0 MHz ; 0.000 ; 10.000 ; ; ; ; ; ; ; ; ; ; ; { MAX10_CLK1_50 } ;
; jtag_tck ; Base ; 100.000 ; 10.0 MHz ; 0.000 ; 50.000 ; ; ; ; ; ; ; ; ; ; ; { altera_reserved_tck } ;
; sdram_clock ; Generated ; 40.000 ; 25.0 MHz ; 20.000 ; 40.000 ; ; 1 ; 1 ; ; ; ; ; true ; SYSTEM ; SYSTEM ; { DRAM_CLK } ;
; SYSTEM ; Generated ; 40.000 ; 25.0 MHz ; 0.000 ; 20.000 ; 50.00 ; 2 ; 1 ; ; ; ; ; false ; reference ; u_clock|u_pll|auto_generated|pll1|inclk[0] ; { SYSTEM } ;
""".replace("SYSTEM", SYSTEM_CLOCK)


# Sanitized observed Quartus connectivity schema and complete unused-port set.
JTAG_HIERARCHY = "n2d_system:u_system|n2d_jtag_tap:u_jtag_tap|n2a_jtag_virtual:u_virtual|sld_virtual_jtag:u_vjtag"
UNUSED_JTAG_PORTS = """virtual_state_e1dr virtual_state_pdr virtual_state_e2dr virtual_state_cir tms
jtag_state_tlr jtag_state_rti jtag_state_sdrs jtag_state_cdr jtag_state_sdr
jtag_state_e1dr jtag_state_pdr jtag_state_e2dr jtag_state_udr jtag_state_sirs
jtag_state_cir jtag_state_sir jtag_state_e1ir jtag_state_pir jtag_state_e2ir jtag_state_uir""".split()
CONNECTIVITY_DETAIL = "Declared by entity but not connected by instance. Logic that only feeds a dangling port will be removed."
CONNECTIVITY_BORDER = "+-----+------+----------+--------+\n"
CONNECTIVITY = (f'; Port Connectivity Checks: "{JTAG_HIERARCHY}" ;\n' + CONNECTIVITY_BORDER +
                '; Port ; Type ; Severity ; Details ;\n' + CONNECTIVITY_BORDER +
                '; ir_out ; Input ; Info ; Stuck at GND ;\n' +
                "".join(f'; {port} ; Output ; Warning ; {CONNECTIVITY_DETAIL} ;\n'
                        for port in UNUSED_JTAG_PORTS) + CONNECTIVITY_BORDER)
AGGREGATE = "Warning (12241): 1 hierarchies have connectivity warnings - see the Connectivity Checks report folder"


def clocks_table(config):
    """The sanitized Clocks table for a board: one inverted row per forwarded pin."""
    if config["board"] == "de10_lite":
        return CLOCKS
    row = next(line for line in CLOCKS.splitlines() if line.startswith("; sdram_clock ;"))
    extra = [row.replace("sdram_clock", name).replace("DRAM_CLK", port)
             for name, port in config["forwarded_clocks"].items() if name != "sdram_clock"]
    return CLOCKS.replace("MAX10_CLK1_50", config["reference_port"]) + "\n".join(extra) + "\n"


def top_ports(path):
    """Every bit of a board top's port list, as the pin map names them."""
    source = re.sub(r"//[^\n]*", "", path.read_text())
    ports = source.split("(", 1)[1].split(");", 1)[0]
    expected, bus = set(), None
    for declaration in ports.split(","):
        declaration = declaration.strip()
        if re.match(r"(?:input|output|inout)\b", declaration):
            match = re.search(r"\[(\d+):0\]", declaration)
            bus = int(match[1]) + 1 if match else None
        name = declaration.split()[-1]
        expected.update([name] if bus is None else [f"{name}[{i}]" for i in range(bus)])
    return expected


class QuartusTests(unittest.TestCase):
    def setUp(self):
        (ROOT / "workdir").mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(dir=ROOT / "workdir")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.output = self.root / "workdir" / "quartus" / "test"
        self.config = quartus.load_config(ROOT, "src/nand2doom/cfg/n2d_quartus.json")

    def test_board_timeout_reaches_compile_and_audit(self):
        for board, seconds in (("de10_lite", 1800), ("de2_115", 5400)):
            with self.subTest(board=board):
                config = quartus.load_config(ROOT, "src/nand2doom/cfg/n2d_quartus.json", board)
                self.assertEqual(config["timeout_seconds"], seconds)
                with patch.object(quartus, "ROOT", self.root), \
                        patch.object(quartus, "load_config", return_value=config), \
                        patch.object(quartus, "stage"), patch.object(quartus, "run") as run, \
                        patch.object(quartus, "verify_reports", return_value={"minimum_slack_ns": 1}), \
                        patch.object(quartus.shutil, "which", return_value="/tools/quartus_sh"), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(quartus.main(["--board", board]), 0)
                self.assertEqual([call.args[2:] for call in run.call_args_list],
                                 [("compile.log", seconds), ("audit.log", seconds)])

    def test_timeout_requires_positive_integer_on_each_board(self):
        raw = json.loads((ROOT / "src/nand2doom/cfg/n2d_quartus.json").read_text())
        for board in quartus.BOARDS:
            for invalid in (0, -1, True, False, None, "5400", 1.5):
                with self.subTest(board=board, invalid=invalid):
                    config = json.loads(json.dumps(raw))
                    selected = config if board == "de10_lite" else config["boards"][board]
                    selected["timeout_seconds"] = invalid
                    path = self.root / "timeout.json"
                    path.write_text(json.dumps(config))
                    with self.assertRaisesRegex(ValueError, "timeout_seconds"):
                        quartus.load_config(ROOT, str(path), board)
        # Removing the override intentionally inherits the base bound.
        raw["boards"]["de2_115"].pop("timeout_seconds")
        path.write_text(json.dumps(raw))
        self.assertEqual(quartus.load_config(ROOT, str(path), "de2_115")["timeout_seconds"], 1800)

    def test_connectivity_accepts_exact_observed_port_contract_on_both_boards(self):
        for board in quartus.BOARDS:
            config = quartus.load_config(ROOT, "src/nand2doom/cfg/n2d_quartus.json", board)
            rows = quartus.connectivity_warnings(
                '115. Port Connectivity Checks: "TOC prose"\n' + CONNECTIVITY, config)
            self.assertEqual(len(rows), 21)
            self.assertEqual({row["port"] for row in rows}, set(UNUSED_JTAG_PORTS))
            self.assertEqual({row["hierarchy"] for row in rows}, {JTAG_HIERARCHY})

    def test_connectivity_rejects_same_count_changed_contract_and_extra_rows(self):
        changes = [CONNECTIVITY.replace(JTAG_HIERARCHY, JTAG_HIERARCHY + "_other"),
                   CONNECTIVITY + '; Port Connectivity Checks: unquoted_other ;\n'
                   '; Port ; Type ; Severity ; Details ;\n'
                   f'; tms ; Output ; Warning ; {CONNECTIVITY_DETAIL} ;\n',
                   CONNECTIVITY.replace("; tms ;", "; tdo ;"),
                   CONNECTIVITY.replace("; tms ; Output", "; tms ; Input"),
                   CONNECTIVITY.replace("; tms ; Output ; Warning", "; tms ; Output ; Critical Warning"),
                   CONNECTIVITY.replace("; tms ; Output ; Warning", "; tms ; Output ; Info"),
                   CONNECTIVITY.replace(CONNECTIVITY_DETAIL, "Connected to dangling logic.", 1),
                   CONNECTIVITY.replace("; tms ; Output ; Warning", "; tms ; Output ; Warning ; extra"),
                   CONNECTIVITY.replace("; tms ; Output ; Warning ; " + CONNECTIVITY_DETAIL + " ;\n", ""),
                   CONNECTIVITY[:-len(CONNECTIVITY_BORDER)] + f'; tms ; Output ; Warning ; {CONNECTIVITY_DETAIL} ;\n' + CONNECTIVITY_BORDER,
                   CONNECTIVITY[:-len(CONNECTIVITY_BORDER)] + f'; unknown ; Output ; Warning ; {CONNECTIVITY_DETAIL} ;\n' + CONNECTIVITY_BORDER,
                   CONNECTIVITY + '; Port Connectivity Checks: "other:instance" ;\n'
                   '; Port ; Type ; Severity ; Details ;\n'
                   f'; tms ; Output ; Warning ; {CONNECTIVITY_DETAIL} ;\n']
        for report in changes:
            with self.subTest(report=report), self.assertRaisesRegex(RuntimeError, "connectivity"):
                quartus.connectivity_warnings(report, self.config)

    def test_aggregate_requires_complete_matching_report_and_exact_diagnostic(self):
        reports = self.reports()
        path = reports / f'{self.config["project"]}.map.rpt'
        path.write_text(CONNECTIVITY)
        log = self.output / "compile.log"
        log.write_text(AGGREGATE + "\n")
        self.assertEqual(len(quartus.verify_reports(self.output, self.config)["connectivity_warnings"]), 21)
        for report, diagnostic in (("", AGGREGATE), (CONNECTIVITY, ""),
                                   (CONNECTIVITY, AGGREGATE + "\n" + AGGREGATE),
                                   (CONNECTIVITY, AGGREGATE.replace("1 hierarchies", "2 hierarchies")),
                                   (CONNECTIVITY, AGGREGATE.replace("Warning", "Critical Warning", 1))):
            path.write_text(report)
            log.write_text(diagnostic)
            with self.subTest(report=report, diagnostic=diagnostic), self.assertRaises(RuntimeError):
                quartus.verify_reports(self.output, self.config)

    def test_full_gate_rejects_malformed_rows_without_losing_table_ownership(self):
        reports = self.reports()
        path = reports / f'{self.config["project"]}.map.rpt'
        (self.output / "compile.log").write_text(AGGREGATE + "\n")
        path.write_text(CONNECTIVITY)
        self.assertEqual(len(quartus.verify_reports(self.output, self.config)["connectivity_warnings"]), 21)
        needle = next(line for line in CONNECTIVITY.splitlines() if line.startswith("; jtag_state_uir "))
        malformed = [needle + "\n; unexpected ;",
                     needle + "\n; unexpected ;\n; unknown ; Output ; Warning ; new unowned diagnostic ;",
                     needle + "\n unknown ; Output ; Warning ; new unowned diagnostic ;",
                     needle + " unparsed trailing diagnostic"]
        for row in malformed:
            path.write_text(CONNECTIVITY.replace(needle, row))
            with self.subTest(row=row), self.assertRaisesRegex(RuntimeError, "connectivity"):
                quartus.verify_reports(self.output, self.config)
        path.write_text(CONNECTIVITY)
        self.assertEqual(len(quartus.verify_reports(self.output, self.config)["connectivity_warnings"]), 21)

    def test_btb_tag_ram_inference_matches_only_the_exact_node(self):
        warning = ('Warning (276020): Inferred RAM node "n2d_system:u_system|n2d_rv32im_core:u_core|'
                   'n2d_if:u_if|g_btb.tag_q_rtl_0" from synchronous design logic.  Pass-through '
                   'logic has been added to match the read-during-write behavior of the original design.')
        for board in quartus.BOARDS:
            config = quartus.load_config(ROOT, "src/nand2doom/cfg/n2d_quartus.json", board)
            matches = lambda line: any(re.fullmatch(pattern, line) for pattern in config["reviewed_warnings"])
            self.assertTrue(matches(warning))
            for changed in (warning.replace("tag_q_rtl_0", "target_q_rtl_0"),
                            warning.replace("tag_q_rtl_0", "tag_q_rtl_1"),
                            warning.replace("u_if|g_btb", "u_if|g_ras"),
                            warning.replace("Warning", "Critical Warning", 1)):
                self.assertFalse(matches(changed), changed)

    def test_unused_reduction_warning_matches_only_exact_object_and_file(self):
        for board in quartus.BOARDS:
            config = quartus.load_config(ROOT, "src/nand2doom/cfg/n2d_quartus.json", board)
            for module, obj in (("exe", "unused_base"), ("wb", "unused_wb"),
                                ("if", "unused_update_bits"), ("muldiv", "unused_mul_full")):
                warning = (f'Warning (10036): Verilog HDL or VHDL warning at n2d_{module}.sv(65): '
                           f'object "{obj}" assigned a value but never read File: '
                           f'/staged/src/nand2doom/rtl/core/n2d_{module}.sv Line: 65')
                matches = lambda line: any(re.fullmatch(pattern, line) for pattern in config["reviewed_warnings"])
                self.assertTrue(matches(warning))
                for changed in (warning.replace(obj, obj + "_other"),
                                warning.replace("/core/", "/other/"),
                                warning.replace("Warning", "Critical Warning", 1),
                                warning.replace("never read", "read by multiple drivers")):
                    self.assertFalse(matches(changed), changed)

    def test_board_pins_cover_every_bit_once(self):
        expected = top_ports(ROOT / "src/nand2doom/rtl/other/n2d_de10_lite.sv")
        self.assertEqual(set(self.config["pins"]), expected)
        self.assertEqual(len(set(self.config["pins"].values())), len(expected))
        self.assertEqual(self.config["device"], "10M50DAF484C7G")
        self.assertFalse(any("fast" in s or "preload" in s or "/dv/" in s for s in self.config["sources"]))
        simulation = json.loads((ROOT / "src/nand2doom/cfg/targets.json").read_text())["targets"]["n2d_de10_lite"]["sources"]
        # The hardware list equals the board simulation list minus its fixture,
        # with each common memory contract's Intel backend in place of the
        # portable backend (never both files of a pair). The Intel JTAG TAP
        # additionally needs the common sld_virtual_jtag board wrapper.
        intel_for = {"src/common/rtl/n2a_sync_ram.sv": "src/common/rtl/n2a_sync_ram_intel.sv",
                     "src/common/rtl/n2a_sdp_ram_portable.sv": "src/common/rtl/n2a_sdp_ram_intel.sv",
                     "src/common/rtl/n2a_tdp_ram_portable.sv": "src/common/rtl/n2a_tdp_ram_intel.sv",
                     "src/nand2doom/rtl/other/n2d_de10_lite_clock_portable.sv":
                         "src/nand2doom/rtl/other/n2d_de10_lite_clock_intel.sv",
                     "src/nand2doom/rtl/other/n2d_jtag_tap_portable.sv":
                         "src/nand2doom/rtl/other/n2d_jtag_tap_intel.sv"}
        # Verilator lint-waiver companions under dv/ are simulation-only.
        hardware_only = {"src/common/rtl/n2a_jtag_virtual.sv"}
        expected_sources = {intel_for.get(source, source) for source in simulation[:-1]
                            if "/dv/" not in source} | hardware_only
        self.assertEqual(set(self.config["sources"]), expected_sources)
        for portable, intel in intel_for.items():
            self.assertIn(intel, self.config["sources"])
            self.assertNotIn(portable, self.config["sources"])
            self.assertIn(portable, simulation)
            self.assertNotIn(intel, simulation)
        for requirement in self.config["ram_requirements"]:
            self.assertIn(requirement["single_port"], (True, False))

    def test_de10_lite_resolution_is_the_unchanged_top_level(self):
        raw = json.loads((ROOT / "src/nand2doom/cfg/n2d_quartus.json").read_text())
        raw.pop("boards")
        resolved = {key: value for key, value in self.config.items()
                    if key != "board" and key not in quartus.BOARD_DEFAULTS}
        self.assertEqual(resolved, raw)
        self.assertEqual(self.config["board"], "de10_lite")
        output = self.root / "workdir" / "de10"
        quartus.stage(ROOT, output, self.config)
        qsf = (output / "n2d_de10_lite.qsf").read_text()
        # Every pin except KEY0 (owned by the settings fragment) is 3.3-V LVTTL.
        standards = re.findall(r'IO_STANDARD "([^"]+)" -to (\S+)', qsf)
        self.assertEqual({port for _, port in standards}, set(self.config["pins"]) - {"RESET_N"})
        self.assertEqual({standard for standard, _ in standards}, {"3.3-V LVTTL"})

    def test_de2_115_pins_cover_every_bit_and_match_the_nand2linux_board(self):
        config = quartus.load_config(ROOT, "src/nand2doom/cfg/n2d_quartus.json", "de2_115")
        self.assertEqual(set(config["pins"]), top_ports(ROOT / "src/nand2doom/rtl/other/n2d_de2_115.sv"))
        self.assertEqual((config["family"], config["device"]), ("Cyclone IV E", "EP4CE115F29C7"))
        # The nand2linux DE2-115 QSF is the cross-checked board pin authority
        # (DE2-115 manual tables); every shared name must agree on pin and standard.
        n2l = (ROOT / "src/nand2linux/fpga/n2l_de2_115.qsf").read_text()
        locations = {port: pin for pin, port in re.findall(r"set_location_assignment PIN_(\w+) -to (\S+)", n2l)}
        standards = {port: value for value, port in
                     re.findall(r'set_instance_assignment -name IO_STANDARD "([^"]+)" -to (\S+)', n2l)}
        for port, pin in config["pins"].items():
            with self.subTest(port=port):
                self.assertEqual(locations[port], pin)
                expected = standards.get(port, standards.get(port.split("[")[0] + "[*]"))
                self.assertEqual(quartus.io_standard(config, port), expected)
        # JP5 UART (GPIO[0] RX, GPIO[1] TX) and the on-board PS/2 connector.
        self.assertEqual([config["pins"][p] for p in ("UART_RX", "UART_TX", "PS2_CLK", "PS2_DAT")],
                         ["AB22", "AC15", "G6", "H5"])

    def test_de2_115_closure_swaps_only_the_board_files(self):
        config = quartus.load_config(ROOT, "src/nand2doom/cfg/n2d_quartus.json", "de2_115")
        other = "src/nand2doom/rtl/other"
        swapped = {f"{other}/n2d_de10_lite_clock_intel.sv": f"{other}/n2d_de2_115_clock_intel.sv",
                   f"{other}/n2d_de10_lite.sv": f"{other}/n2d_de2_115.sv"}
        self.assertEqual(config["sources"], [swapped.get(name, name) for name in self.config["sources"]])
        # Two full-width framebuffer banks (eight CPU and eight scan lane
        # copies) and a four-way D-cache (four data arrays and a 63-bit
        # per-set metadata word in four M9Ks).
        def de2_115_ram(r):
            prefix = r.get("prefix", "")
            if "u_set_ram" in r.get("name", ""):
                return dict(r, width=63, m9ks_each=4)
            return dict(r, count=8 if "g_framebuffer" in prefix else
                        4 if "u_dcache" in prefix else r["count"])
        expected = [de2_115_ram(r) for r in self.config["ram_requirements"]]
        self.assertEqual(config["ram_requirements"], expected)
        self.assertEqual(sum(r["count"] * r["m9ks_each"] for r in expected), 314)
        simulation = json.loads((ROOT / "src/nand2doom/cfg/targets.json").read_text())["targets"]["n2d_de2_115"]["sources"]
        intel_for = {"src/common/rtl/n2a_sync_ram.sv": "src/common/rtl/n2a_sync_ram_intel.sv",
                     "src/common/rtl/n2a_sdp_ram_portable.sv": "src/common/rtl/n2a_sdp_ram_intel.sv",
                     "src/common/rtl/n2a_tdp_ram_portable.sv": "src/common/rtl/n2a_tdp_ram_intel.sv",
                     f"{other}/n2d_de2_115_clock_portable.sv": f"{other}/n2d_de2_115_clock_intel.sv",
                     f"{other}/n2d_jtag_tap_portable.sv": f"{other}/n2d_jtag_tap_intel.sv"}
        hardware_only = {"src/common/rtl/n2a_jtag_virtual.sv"}
        self.assertEqual(set(config["sources"]), {intel_for.get(name, name) for name in simulation[:-1]
                                                  if "/dv/" not in name} | hardware_only)

    def test_de2_115_plan_and_generated_project(self):
        with patch.object(quartus, "stage") as stage, patch.object(quartus.shutil, "which") as which:
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(quartus.main(["--plan", "--board", "de2_115"]), 0)
            stage.assert_not_called()
            which.assert_not_called()
        self.assertIn("de2_115 n2d_de2_115: EP4CE115F29C7, 25000000 Hz", stdout.getvalue())
        self.assertIn("workdir/quartus/n2d_de2_115", stdout.getvalue())
        self.assertIn("timeout 5400 s per invocation", stdout.getvalue())
        config = quartus.load_config(ROOT, "src/nand2doom/cfg/n2d_quartus.json", "de2_115")
        output = self.root / "workdir" / "de2_115"
        quartus.stage(ROOT, output, config)
        qsf = (output / "n2d_de2_115.qsf").read_text()
        for line in ('set_global_assignment -name FAMILY "Cyclone IV E"',
                     "set_global_assignment -name DEVICE EP4CE115F29C7",
                     "set_global_assignment -name TOP_LEVEL_ENTITY n2d_de2_115",
                     'set_global_assignment -name VERILOG_MACRO "SYNTHESIS=1"',
                     'set_global_assignment -name VERILOG_MACRO "N2A_DISABLE_ASSERTIONS=1"',
                     'source "src/nand2doom/fpga/n2d_de2_115.qsf"',
                     'set_global_assignment -name SDC_FILE "src/nand2doom/fpga/n2d_de2_115.sdc"',
                     "set_location_assignment PIN_Y2 -to CLOCK_50",
                     'set_instance_assignment -name IO_STANDARD "2.5 V" -to KEY[0]',
                     'set_instance_assignment -name IO_STANDARD "2.5 V" -to HEX3[1]',
                     'set_instance_assignment -name IO_STANDARD "3.3-V LVTTL" -to HEX3[2]',
                     'set_instance_assignment -name IO_STANDARD "3.3-V LVTTL" -to UART_RX'):
            self.assertIn(line, qsf)
        self.assertEqual(len(re.findall("IO_STANDARD", qsf)), len(config["pins"]))
        self.assertEqual((output / "n2d_de2_115.qpf").read_text(), 'PROJECT_REVISION = "n2d_de2_115"\n')
        hardware = (output / "src/nand2doom/rtl/other/n2d_de2_115_clock_intel.sv").read_text()
        self.assertIn('.intended_device_family("Cyclone IV E")', hardware)
        self.assertNotIn("de10_lite", "\n".join(path.name for path in output.rglob("*.sv")))
        self.assertFalse((output / "src/nand2doom/rtl/other/n2d_de2_115_clock_portable.sv").exists())
        settings = (output / config["settings"]).read_text()
        for port in ("UART_RX", "PS2_CLK", "PS2_DAT"):
            self.assertIn(f"WEAK_PULL_UP_RESISTOR ON -to {port}", settings)
        for pattern, strength in (("DRAM*", "8MA"), ("VGA_*", "8MA"), ("LEDR*", "4MA"),
                                  ("LEDG*", "4MA"), ("HEX*", "4MA"), ("UART_TX", "4MA")):
            self.assertIn(f'CURRENT_STRENGTH_NEW "{strength}" -to {pattern}', settings)
        sdc = (output / config["constraints"]).read_text()
        self.assertIn("create_generated_clock -name vga_dac_clock -source $pll_target -invert $vga_clock_port", sdc)
        self.assertIn("[get_ports CLOCK_50]", sdc)

    def test_board_selection_rejects_unknown_boards_and_overrides(self):
        raw = json.loads((ROOT / "src/nand2doom/cfg/n2d_quartus.json").read_text())
        with self.assertRaises(ValueError):
            quartus.select_board(dict(raw), "de0_nano")
        for change in ({"clock_hz": 50_000_000}, {"source_replacements": {"missing.sv": "x.sv"}},
                       {"io_standards": {"NOT_A_PIN": "2.5 V"}},
                       {"forwarded_clocks": {"vga_dac_clock": "VGA_CLK"}}):
            config = json.loads(json.dumps(raw))
            config["boards"]["de2_115"].update(change)
            path = self.root / "board.json"
            path.write_text(json.dumps(config))
            with self.subTest(change=change), self.assertRaises((ValueError, KeyError)):
                quartus.load_config(ROOT, str(path), "de2_115")

    def test_de2_115_report_gate_requires_the_forwarded_vga_clock(self):
        config = quartus.load_config(ROOT, "src/nand2doom/cfg/n2d_quartus.json", "de2_115")
        reports = self.reports(config)
        result = quartus.verify_reports(self.output, config)
        self.assertEqual(set(result["clock_relationships"]),
                         {"reference", SYSTEM_CLOCK, "jtag_tck", "sdram_clock", "vga_dac_clock"})
        self.assertEqual(result["clock_relationships"]["vga_dac_clock"]["Targets"], "{ VGA_CLK }")
        table = reports / "n2d_de2_115.sta.rpt"
        check = reports / "check_timing.rpt"
        summary = reports / "n2d_de2_115.sta.summary"
        originals = {path: path.read_text() for path in (table, check, summary)}
        vga_row = next(line for line in originals[table].splitlines() if line.startswith("; vga_dac_clock ;"))
        for path, bad in ((table, originals[table].replace(vga_row + "\n", "")),
                          (table, originals[table].replace("{ VGA_CLK }", "{ VGA_HS }")),
                          (table, originals[table].replace("CLOCK_50", "MAX10_CLK1_50")),
                          (check, originals[check].replace("; VGA_CLK ;", "; VGA_HS ;")),
                          (check, originals[check].replace("n2d_de2_115_clock:", "n2d_de10_lite_clock:")),
                          (summary, originals[summary].replace("Setup 'vga_dac_clock'", "Setup 'other'"))):
            path.write_text(bad)
            with self.subTest(path=path.name), self.assertRaises(RuntimeError):
                quartus.verify_reports(self.output, config)
            path.write_text(originals[path])

    def elaboration(self, config, log="", status="Successful - Wed Oct  7 07:54:33 2026"):
        """A sanitized analysis-and-elaboration output tree for one board."""
        reports = self.output / "output_files"
        reports.mkdir(parents=True, exist_ok=True)
        (reports / f'{config["project"]}.map.summary').write_text(
            f"Analysis & Elaboration Status : {status}\nTop-level Entity Name : {config['top']}\n")
        (reports / f'{config["project"]}.map.rpt').write_text(CONNECTIVITY)
        (self.output / "elaborate.log").write_text(log)

    def test_elaborate_only_runs_only_analysis_and_elaboration_per_board(self):
        for board, seconds in (("de10_lite", 1800), ("de2_115", 5400)):
            with self.subTest(board=board):
                config = quartus.load_config(ROOT, "src/nand2doom/cfg/n2d_quartus.json", board)
                with patch.object(quartus, "ROOT", self.root), \
                        patch.object(quartus, "load_config", return_value=config), \
                        patch.object(quartus, "stage") as stage, patch.object(quartus, "run") as run, \
                        patch.object(quartus, "verify_elaboration",
                                     return_value={"reviewed_warnings": []}) as verify, \
                        patch.object(quartus, "verify_reports") as full, \
                        patch.object(quartus.shutil, "which", return_value="/tools/quartus_sh"), \
                        contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(quartus.main(["--board", board, "--elaborate-only"]), 0)
                output = self.root / "workdir" / "quartus" / f'{config["project"]}-elaborate'
                self.assertEqual(stage.call_args.args[1], output)
                self.assertEqual([call.args for call in run.call_args_list],
                                 [(["/tools/quartus_map", config["project"], "--analysis_and_elaboration"],
                                   output, "elaborate.log", seconds)])
                verify.assert_called_once_with(output, config)
                full.assert_not_called()

    def test_elaborate_only_skips_explicitly_without_quartus(self):
        stderr = io.StringIO()
        with patch.object(quartus, "ROOT", self.root), patch.object(quartus, "stage") as stage, \
                patch.object(quartus, "load_config", return_value=self.config), \
                patch.object(quartus.shutil, "which", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
            self.assertEqual(quartus.main(["--elaborate-only"]), 77)
            # The full gate never skips: a missing tool is a failure there.
            self.assertEqual(quartus.main([]), 1)
        stage.assert_not_called()
        self.assertIn("SKIPPED: Quartus not found", stderr.getvalue())
        self.assertFalse((self.root / "workdir").exists())

    def test_elaborate_only_output_stays_below_workdir(self):
        with patch.object(quartus, "ROOT", self.root), patch.object(quartus, "stage") as stage, \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(quartus.main(["--elaborate-only", "--output", str(self.root / "elsewhere")]), 1)
        stage.assert_not_called()

    def test_elaboration_gate_accepts_success_and_reviewed_warnings_on_both_boards(self):
        reviewed = ('Warning (10036): Verilog HDL or VHDL warning at n2d_wb.sv(40): object "unused_wb" '
                    'assigned a value but never read File: /x/src/nand2doom/rtl/core/n2d_wb.sv Line: 40')
        for board in quartus.BOARDS:
            config = quartus.load_config(ROOT, "src/nand2doom/cfg/n2d_quartus.json", board)
            self.elaboration(config, f"Info (1): ok\n{reviewed}\n{AGGREGATE}\n")
            with self.subTest(board=board):
                result = quartus.verify_elaboration(self.output, config)
                self.assertEqual(result["reviewed_warnings"], sorted([reviewed, AGGREGATE]))
                self.assertEqual(len(result["connectivity_warnings"]), 21)
                self.assertTrue((self.output / "evidence.json").is_file())

    def test_elaboration_gate_rejects_errors_failure_and_unreviewed_warnings(self):
        config = self.config
        # The two Quartus Std rejections that reached main at eecd1a6 (#271).
        cases = (("Error (10170): Verilog HDL syntax error at n2d_if.sv(260) near text: \"if\";  "
                  "expecting \"endmodule\".\n", "Successful", "elaboration errors"),
                 ("Error (10170): Verilog HDL syntax error at n2d_dcache.sv(84) near text: \"$error\";  "
                  "expecting \"end\".\n", "Successful", "elaboration errors"),
                 ("", "Failed - Wed Oct  7 07:54:33 2026", "did not succeed"),
                 ("Warning (10230): Verilog HDL assignment warning at n2d_dcache.sv(90): truncated value\n" + AGGREGATE,
                  "Successful", "unreviewed Quartus warnings"),
                 ("Critical Warning (12345): something\n" + AGGREGATE, "Successful", "unreviewed Quartus warnings"),
                 (AGGREGATE + "\n" + AGGREGATE + "\n", "Successful", "connectivity"))
        for log, status, message in cases:
            self.elaboration(config, log, status)
            with self.subTest(log=log, status=status), self.assertRaisesRegex(RuntimeError, message):
                quartus.verify_elaboration(self.output, config)
        for name in ("map.summary", "map.rpt"):
            self.elaboration(config)
            (self.output / "output_files" / f'{config["project"]}.{name}').unlink()
            with self.subTest(missing=name), self.assertRaisesRegex(RuntimeError, "missing analysis"):
                quartus.verify_elaboration(self.output, config)

    def test_elaboration_failure_reports_the_quartus_error_lines(self):
        def failing(command, output, log, timeout):
            (output / log).write_text("Info (1): start\n  Error (10170): syntax error at n2d_if.sv(260)\n")
            raise RuntimeError(f"Quartus exited 3; see {output / log}")
        stderr = io.StringIO()
        with patch.object(quartus, "ROOT", self.root), patch.object(quartus, "load_config", return_value=self.config), \
                patch.object(quartus, "stage", side_effect=lambda root, output, config: output.mkdir(parents=True)), \
                patch.object(quartus, "run", side_effect=failing), \
                patch.object(quartus.shutil, "which", return_value="/tools/quartus_sh"), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(stderr):
            self.assertEqual(quartus.main(["--elaborate-only"]), 1)
        self.assertIn("Quartus exited 3", stderr.getvalue())
        self.assertIn("Error (10170): syntax error at n2d_if.sv(260)", stderr.getvalue())

    def test_plan_writes_nothing_and_needs_no_tool(self):
        with patch.object(quartus, "stage") as stage, patch.object(quartus.shutil, "which") as which:
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(quartus.main(["--plan"]), 0)
            stage.assert_not_called()
            which.assert_not_called()

    def test_generated_project_selects_hardware_clock(self):
        output = ROOT / "workdir" / Path(self.temporary.name).name / "workdir" / "project"
        quartus.stage(ROOT, output, self.config)
        qsf = (output / f'{self.config["project"]}.qsf').read_text()
        self.assertIn('set_global_assignment -name VERILOG_MACRO "SYNTHESIS=1"', qsf)
        self.assertIn('set_global_assignment -name VERILOG_MACRO "N2A_DISABLE_ASSERTIONS=1"', qsf)
        registry = json.loads((ROOT / "src/nand2doom/cfg/targets.json").read_text())
        for target in registry["targets"].values():
            self.assertNotIn("N2A_DISABLE_ASSERTIONS", target.get("defines", []))
        # The PLL backend is selected by the source list, not a conditional.
        hardware = (output / "src/nand2doom/rtl/other/n2d_de10_lite_clock_intel.sv").read_text()
        self.assertIn("altpll #(", hardware)
        self.assertIn(") u_pll (", hardware)
        self.assertNotIn("clock_q", hardware)
        self.assertNotIn("SYNTHESIS", hardware)
        self.assertFalse((output / "src/nand2doom/rtl/other/n2d_de10_lite_clock_portable.sv").exists())
        settings = (output / self.config["settings"]).read_text()
        for pattern, strength in (("DRAM*", "8MA"), ("VGA_*", "8MA"),
                                  ("LEDR*", "4MA"), ("UART_TXD", "4MA")):
            self.assertIn(f'CURRENT_STRENGTH_NEW "{strength}" -to {pattern}', settings)
        self.assertFalse(any("model" in name or "preload" in name for name in self.config["sources"]))

    def test_output_escape_and_symlink_rejected(self):
        with self.assertRaises(ValueError):
            quartus.confined(self.root, self.root / "outside")
        self.output.parent.mkdir(parents=True)
        outside = self.root / "outside"
        outside.mkdir()
        self.output.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            quartus.confined(self.root, self.output)

    def test_missing_source_and_duplicate_pin_rejected(self):
        for change in ("missing", "pins"):
            config = dict(self.config)
            if change == "missing":
                config["sources"] = ["missing.sv"]
            else:
                config["pins"] = {"a": "P11", "b": "P11"}
            path = self.root / "config.json"
            # Use absolute config only as an input; sources stay ROOT-relative.
            path.write_text(json.dumps(config))
            with self.assertRaises(ValueError):
                quartus.load_config(ROOT, str(path))

    def test_nonzero_tool_status_fails(self):
        self.output.mkdir(parents=True)
        with self.assertRaises(RuntimeError):
            quartus.run(["/bin/false"], self.output, "failure.log", 2)

    def test_concurrent_build_rejected_before_touching_output(self):
        with quartus.build_lock(self.root, self.output):
            with self.assertRaises(FileExistsError):
                with quartus.build_lock(self.root, self.output):
                    self.fail("concurrent entry")
        self.assertFalse(self.output.with_suffix(".lock").exists())

    def test_native_tool_timeout_fails(self):
        self.output.mkdir(parents=True)
        with self.assertRaises(subprocess.TimeoutExpired):
            quartus.run([sys.executable, "-c", "import time; time.sleep(10)"],
                        self.output, "timeout.log", 1)

    def test_run_records_launcher_child_identity_in_sidecar(self):
        self.output.mkdir(parents=True)
        # The child writes immediately and heavily, so any launcher write to
        # the same stream could interleave; identity must live in its own file
        # and the log must hold tool output only.
        quartus.run([sys.executable, "-c",
                     "import sys; sys.stdout.write('tool output\\n' * 2000); sys.stdout.flush()"],
                    self.output, "normal.log", 10)
        log = (self.output / "normal.log").read_text()
        self.assertEqual(log, "tool output\n" * 2000)
        record = json.loads((self.output / "normal.log.owner.json").read_text())["launcher_child"]
        self.assertGreater(record["pid"], 0)
        self.assertEqual(record["pgid"], record["pid"])  # own session group
        self.assertEqual(record["timeout_seconds"], 10)
        self.assertRegex(record["started_utc"], r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+00:00$")

    def test_run_failed_identity_record_still_waits_and_reports_status(self):
        self.output.mkdir(parents=True)
        with patch.object(quartus, "record_launcher_child", side_effect=OSError("sidecar denied")):
            with contextlib.redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaisesRegex(RuntimeError, "exited 3"):
                    quartus.run([sys.executable, "-c", "print('ran'); raise SystemExit(3)"],
                                self.output, "guarded.log", 10)
        self.assertIn("could not record launcher child identity", stderr.getvalue())
        self.assertIn("ran", (self.output / "guarded.log").read_text())
        self.assertFalse((self.output / "guarded.log.owner.json").exists())

    def test_run_timeout_after_identity_record_still_kills_child(self):
        self.output.mkdir(parents=True)
        with self.assertRaises(subprocess.TimeoutExpired):
            quartus.run([sys.executable, "-c", "import time; time.sleep(10)"],
                        self.output, "timeout-sidecar.log", 1)
        record = json.loads((self.output / "timeout-sidecar.log.owner.json").read_text())["launcher_child"]
        with self.assertRaises(ProcessLookupError):
            import os
            os.killpg(record["pgid"], 0)

    def reports(self, config=None):
        config = config or self.config
        reports = self.output / "output_files"
        reports.mkdir(parents=True)
        for name in ("map.rpt", "fit.rpt", "sta.rpt", "sta.summary", "asm.rpt", "sof"):
            (reports / f'{config["project"]}.{name}').write_text("fixture\n")
        timing = []
        for corner in config["timing_corners"]:
            for clock, kinds in (("u_clock|u_pll|auto_generated|pll1|clk[0]",
                                   ("Setup", "Hold", "Recovery", "Removal", "Minimum Pulse Width")),
                                  *((name, ("Setup", "Hold")) for name in config["forwarded_clocks"]),
                                  ("reference", ("Minimum Pulse Width",))):
                for kind in kinds:
                    timing.append(f"Type : {corner} Model {kind} '{clock}'\nSlack : 0.125\nTNS : 0.000\n")
        (reports / f'{config["project"]}.sta.summary').write_text("\n".join(timing))
        (reports / f'{config["project"]}.sta.rpt').write_text(clocks_table(config))
        for corner, label in (("Slow 1200mV 85C", "slow_85"),
                              ("Slow 1200mV 0C", "slow_0"), ("Fast 1200mV 0C", "fast_0")):
            for direction in ("read", "write"):
                for kind in ("setup", "hold"):
                    controller = "n2d_memory_controller:u_memory|n2d_sdram_controller:u_sdram|"
                    source, target, launch, latch = (
                        ("DRAM_DQ[14]", controller + "regs_q.read_data[78]", "sdram_clock", SYSTEM_CLOCK)
                        if direction == "read" else
                        (controller + "beat_q[2]", "DRAM_LDQM" if "DRAM_LDQM" in config["pins"]
                         else "DRAM_DQM[0]", SYSTEM_CLOCK, "sdram_clock"))
                    # Actual report sections/rows with irrelevant path-delay rows omitted.
                    (reports / f"sdram_{direction}_{label}_{kind}.rpt").write_text(
                        f"Report Timing: Found 1 {kind} paths (0 violated). Worst case slack is 3.870\n"
                        f"Delay Model:\n {corner} Model\n"
                        f"Path #1: {kind.title()} slack is 3.870\n"
                        f"; Path Summary ;\n; Property ; Value ;\n"
                        f"; From Node ; {source} ;\n; To Node ; {target} ;\n"
                        f"; Launch Clock ; {launch} ;\n; Latch Clock ; {latch} ;\n"
                        "; Slack ; 3.870 ;\n")
        m9ks = sum(r["count"] * r["m9ks_each"] for r in config["ram_requirements"])
        blocks = 432 if config["board"] == "de2_115" else 182
        fit = ["; Total logic elements ; 12345 / 49,760 ;", f"; M9Ks ; {m9ks} / {blocks} ;",
               "; Total PLLs ; 1 / 4 ;",
               "; Name ; Type ; Mode ; Clock Mode ; Port A Depth ; Port A Width ; Port B Depth ; Port B Width ; M9Ks ; Mixed Width RDW Mode ; Port A RDW Mode ; Port B RDW Mode ;"]
        for requirement in config["ram_requirements"]:
            for index in range(requirement["count"]):
                name = (requirement["name"] if "name" in requirement else
                        f'{requirement["prefix"]}[{index}].{requirement["array"]}')
                single = requirement["single_port"]
                mode = "Single Port" if single else "Simple Dual Port"
                port_b = "-- ; --" if single else f'{requirement["depth"]} ; {requirement["width"]}'
                rdw = "Don't care ; Old data" if single else "Old data ; New data with NBE Read"
                fit.append(f'; {name} ; AUTO ; {mode} ; Single Clock ; '
                           f'{requirement["depth"]} ; {requirement["width"]} ; {port_b} ; '
                           f'{requirement["m9ks_each"]} ; {rdw} ; New data with NBE Read ;')
        (reports / f'{config["project"]}.fit.rpt').write_text("\n".join(fit))
        categories = ("Illegal Clocks", "Unconstrained Clocks", "Unconstrained Input Ports",
                      "Unconstrained Input Port Paths", "Unconstrained Output Ports",
                      "Unconstrained Output Port Paths")
        (reports / "unconstrained.rpt").write_text("\n".join(f"; {c} ; 0 ; 0 ;" for c in categories))
        (reports / "clocks.tsv").write_text(f"reference\t20\njtag_tck\t100\n{SYSTEM_CLOCK}\t40\n" + "".join(
            f"{name}\t40\n" for name in config["forwarded_clocks"]))
        for name in ("setup.rpt", "hold.rpt"):
            (reports / name).write_text("fixture\n")
        checks = """no_clock multiple_clock pos_neg_clock_domain generated_clock virtual_clock
            no_input_delay no_output_delay partial_input_delay partial_output_delay
            io_min_max_delay_consistency reference_pin generated_io_delay latency_override
            partial_multicycle multicycle_consistency loops latches pll_cross_check uncertainty
            partial_min_max_delay clock_assignments_on_output_ports input_delay_assigned_to_clock""".split()
        forwarded = list(config["forwarded_clocks"].values())
        counts = {"no_clock": 1, "virtual_clock": 1, "no_output_delay": len(forwarded)}
        (reports / "check_timing.rpt").write_text("\n".join(
            f'; {name} ; {counts.get(name, 0)} ;' for name in checks) + "\n" + "".join(
            f'; {port} ; No output delay was set on output port. This port has clock assignments. ;\n'
            for port in forwarded) +
            f"; {config['clock_module']}:u_clock|altpll:u_pll|altpll_example:auto_generated|pll_lock_sync ; No clock feeds this register's clock port. ;\n"
            '; ; No virtual clock was found. ;\n')
        (reports / "ignored.rpt").write_text("-------------------\n; SDC Assignments ;\n"
                                             "-------------------\nNo constraints were ignored.\n")
        (self.output / "compile.log").write_text("")
        (self.output / "audit.log").write_text("")
        return reports

    def test_fitter_gate_requires_every_bank_and_real_pll(self):
        reports = self.reports()
        report = (reports / f'{self.config["project"]}.fit.rpt').read_text()
        result = quartus.fitted_resources(report, self.config)
        self.assertEqual(result["M9Ks"]["remaining"], 14)
        self.assertEqual(len(result["ram_summary"]), 15)
        for bad in (report.replace("g_framebuffer[3].u_scan_ram", "missing_bank"),
                    report.replace("Total PLLs ; 1 / 4", "Total PLLs ; 0 / 4"),
                    report.replace("168 / 182", "183 / 182"),
                    report.replace("; 16384 ; 8 ;", "; 8192 ; 8 ;")):
            with self.assertRaises(RuntimeError):
                quartus.fitted_resources(bad, self.config)

    def test_fitter_auto_type_real_row_shape(self):
        # Sanitized Quartus 25.1 fitted row schema/data, not a generated artifact.
        # Type=AUTO is the inference request; the positive M9Ks is the result.
        report = """; Total logic elements ; 34960 / 49760 ;
; M9Ks ; 8 / 182 ;
; Total PLLs ; 1 / 4 ;
; Name ; Type ; Mode ; Clock Mode ; Port A Depth ; Port A Width ; Port B Depth ; Port B Width ; Port A Input Registers ; Port A Output Registers ; Port B Input Registers ; Port B Output Registers ; Size ; Implementation Port A Depth ; Implementation Port A Width ; Implementation Port B Depth ; Implementation Port B Width ; Implementation Bits ; M9Ks ; MIF ; Location ; Mixed Width RDW Mode ; Port A RDW Mode ; Port B RDW Mode ; ECC Mode ; ECC Pipeline Registers ; Fits in MLABs ;
; n2d_system:u_system|n2d_dcache:u_dcache|altsyncram:g_way[0].data_ram[0][127]__3|altsyncram_example:auto_generated|ALTSYNCRAM ; AUTO ; Simple Dual Port ; Single Clock ; 512 ; 128 ; 512 ; 128 ; yes ; no ; yes ; no ; 65536 ; 512 ; 128 ; 512 ; 128 ; 65536 ; 8 ; None ; M9K_X53_Y17_N0 ; Old data ; New data with NBE Read ; New data with NBE Read ; Off ; No ; No - Unknown ;
"""
        # The sanitized row uses an inferred RAM name rather than an explicit
        # shared RAM instance; match it by that name so the schema check stays honest.
        config = {"ram_requirements": [{"name": "u_dcache|altsyncram:g_way[0].data_ram",
                                        "single_port": False, "count": 1, "depth": 512,
                                        "width": 128, "m9ks_each": 8}]}
        result = quartus.fitted_resources(report, config)
        self.assertEqual(result["M9Ks"]["used"], 8)
        self.assertEqual(result["ram_summary"][0]["Type"], "AUTO")
        for bad in (report.replace('; 8 ; None ;', '; 0 ; None ;'),
                    report.replace('; 512 ; 128 ;', '; 256 ; 128 ;'),
                    report.replace('g_way[0]', 'g_way[1]')):
            with self.assertRaises(RuntimeError):
                quartus.fitted_resources(bad, config)

    def test_every_ram_role_requires_its_used_old_data_port_and_single_clock(self):
        reports = self.reports()
        original = (reports / f'{self.config["project"]}.fit.rpt').read_text()
        for requirement in self.config["ram_requirements"]:
            name = (requirement["name"] if "name" in requirement else
                    f'{requirement["prefix"]}[0].{requirement["array"]}')
            row = next(line for line in original.splitlines() if name in line)
            for bad_row in (row.replace("Old data", "New data"),
                            row.replace("Old data", "Don't care"),
                            row.replace("Single Clock", "Dual Clock"),
                            row.replace("Single Port", "ROM").replace("Simple Dual Port", "True Dual Port")):
                with self.subTest(name=name, row=bad_row), self.assertRaisesRegex(RuntimeError, "RAM timing/mode"):
                    quartus.fitted_resources(original.replace(row, bad_row), self.config)
            cells = row.split(";")
            cells[7] = " 256 "  # Port B depth, including an otherwise unused single-port B.
            with self.subTest(name=name), self.assertRaisesRegex(RuntimeError, "RAM geometry"):
                quartus.fitted_resources(original.replace(row, ";".join(cells)), self.config)

    def test_all_twelve_sdram_reports_are_required_and_have_valid_paths(self):
        reports = self.reports()
        result = quartus.verify_reports(self.output, self.config)
        self.assertEqual(len(result["sdram_timing"]["paths"]), 12)
        self.assertEqual(result["sdram_timing"]["worst_margin_ns"],
                         dict.fromkeys(("read_setup", "read_hold", "write_setup", "write_hold"), 3.870))
        for file in sorted(reports.glob("sdram_*.rpt")):
            original = file.read_text()
            file.unlink()
            with self.subTest(file=file.name, case="missing"), self.assertRaisesRegex(RuntimeError, "SDRAM"):
                quartus.verify_reports(self.output, self.config)
            for bad in ("", original.replace("Found 1", "Found 0"),
                        original.replace("(0 violated)", "(1 violated)"),
                        original.replace("3.870", "-0.001"),
                        original.replace("; Slack ; 3.870", "; Slack ; 0.001"),
                        original.replace("Delay Model:", "Missing model:"),
                        original.replace("1200mV", "1100mV"),
                        original.replace("; From Node ;", "; Missing Node ;"),
                        re.sub(r"; To Node ; [^\n]+", "; To Node ; UART_TXD ;", original),
                        re.sub(r"; Launch Clock ; [^\n]+", "; Launch Clock ; reference ;", original),
                        re.sub(r"; Latch Clock ; [^\n]+", "; Latch Clock ; reference ;", original),
                        original.replace("Path #1:", "Path #2:")):
                file.write_text(bad)
                with self.subTest(file=file.name, content=bad), self.assertRaisesRegex(RuntimeError, "SDRAM"):
                    quartus.verify_reports(self.output, self.config)
            file.write_text(original)

    def test_generated_clock_requires_phase_source_master_and_pin(self):
        reports = self.reports()
        file = reports / f'{self.config["project"]}.sta.rpt'
        row = next(line for line in CLOCKS.splitlines() if line.startswith("; sdram_clock ;"))
        # Field positions follow the sanitized real table above, not a clock-name regex.
        for index, value in ((2, "Base"), (3, "20.000"), (5, "0.000"), (6, "20.000"),
                             (8, "2"), (9, "2"), (14, "false"), (15, "reference"),
                             (16, "reference"), (17, "{ UART_TXD }")):
            cells = row.split(";")
            cells[index] = f" {value} "
            file.write_text(CLOCKS.replace(row, ";".join(cells)))
            with self.subTest(field=index), self.assertRaisesRegex(RuntimeError, "fitted clock"):
                quartus.verify_reports(self.output, self.config)
        for bad in (CLOCKS.replace(row, ""), CLOCKS + row + "\n",
                    CLOCKS.replace("|inclk[0]", "|inclk[1]"),
                    CLOCKS.replace("MAX10_CLK1_50", "UART_RXD"),
                    CLOCKS.replace("; jtag_tck ;", "; other_tck ;"),
                    CLOCKS.replace("{ altera_reserved_tck }", "{ UART_RXD }"),
                    CLOCKS.replace("; jtag_tck ; Base ; 100.000", "; jtag_tck ; Base ; 40.000")):
            file.write_text(bad)
            with self.assertRaisesRegex(RuntimeError, "fitted clock"):
                quartus.verify_reports(self.output, self.config)

    def test_sdram_read_endpoint_requires_exact_struct_field_and_bit_range(self):
        reports = self.reports()
        name = "sdram_read_slow_85_setup.rpt"
        original = (reports / name).read_text()
        good = "n2d_memory_controller:u_memory|n2d_sdram_controller:u_sdram|regs_q.read_data[78]"
        self.assertIn(good, original)
        for bad in ("n2d_memory_controller:u_memory|n2d_sdram_controller:u_sdram|read_data_q[78]",  # pre-struct name
                    "n2d_memory_controller:u_memory|n2d_sdram_controller:u_sdram|regs_q.write_data[78]",  # wrong field
                    "n2d_memory_controller:u_memory|n2d_sdram_controller:u_sdramx|regs_q.read_data[78]",  # wrong hierarchy
                    "n2d_memory_controller:u_memory|regs_q.read_data[78]",  # missing level
                    "n2d_memory_controller:u_memory|n2d_sdram_controller:u_sdram|regs_q.read_data[128]",  # out of range
                    "n2d_memory_controller:u_memory|n2d_sdram_controller:u_sdram|regs_q.read_data[7a]"):
            with self.subTest(bad=bad):
                (reports / name).write_text(original.replace(good, bad))
                with self.assertRaisesRegex(RuntimeError, "unexpected SDRAM timing endpoints/clocks"):
                    quartus.sdram_timing(reports, self.config, SYSTEM_CLOCK)
        (reports / name).write_text(original)
        result = quartus.sdram_timing(reports, self.config, SYSTEM_CLOCK)
        self.assertEqual(12, len(result["paths"]))

    def test_timing_gate_rejects_missing_corners_checks_and_ignored_constraints(self):
        reports = self.reports()
        timing = reports / f'{self.config["project"]}.sta.summary'
        original = timing.read_text()
        for bad in (original.replace('Fast 1200mV 0C', 'Fast 1200mV 85C'),
                    re.sub(r"Type : [^\n]+ Model Hold [\s\S]*?TNS : 0.000\n", '', original),
                    original.rsplit('TNS', 1)[0], 'Slack : 1.0\nSlack : 2.0\n'):
            timing.write_text(bad)
            with self.assertRaises(RuntimeError):
                quartus.verify_reports(self.output, self.config)
        timing.write_text(original)
        checks = reports / 'check_timing.rpt'
        original_check = checks.read_text()
        for bad in (original_check.replace('; no_clock ; 1 ;', '; no_clock ; 2 ;'),
                    original_check.replace('pll_lock_sync', 'product_state'),
                    original_check.replace('DRAM_CLK', 'DRAM_DQ[0]'), ''):
            checks.write_text(bad)
            with self.assertRaisesRegex(RuntimeError, 'check_timing'):
                quartus.verify_reports(self.output, self.config)
        checks.write_text(original_check)
        for bad in ('', '; set_false_path ; Ignored ;\n',
                    'No constraints were ignored.\n; set_output_delay ; Ignored ;\n'):
            (reports / 'ignored.rpt').write_text(bad)
            with self.assertRaisesRegex(RuntimeError, 'SDC constraints'):
                quartus.verify_reports(self.output, self.config)

    def test_hardware_gate_requires_artifacts_timing_and_reviewed_warnings(self):
        reports = self.reports()
        self.assertEqual(quartus.verify_reports(self.output, self.config)["minimum_slack_ns"], 0.125)
        timing = reports / f'{self.config["project"]}.sta.summary'
        original = timing.read_text()
        timing.write_text(original.replace('Slack : 0.125', 'Slack : -0.001', 1))
        with self.assertRaisesRegex(RuntimeError, "timing slack"):
            quartus.verify_reports(self.output, self.config)
        timing.write_text(original)
        (self.output / "compile.log").write_text("    Critical Warning (123): an unreviewed problem\n")
        with self.assertRaisesRegex(RuntimeError, "unreviewed"):
            quartus.verify_reports(self.output, self.config)
        (self.output / "compile.log").write_text("")
        (reports / "unconstrained.rpt").write_text("; Unconstrained Clocks ; 1 ; 1 ;")
        with self.assertRaisesRegex(RuntimeError, "timing audit"):
            quartus.verify_reports(self.output, self.config)
        (reports / f'{self.config["project"]}.sof').unlink()
        with self.assertRaisesRegex(RuntimeError, "missing Quartus artifact"):
            quartus.verify_reports(self.output, self.config)

    def test_stale_image_cannot_satisfy_successful_tool_exit(self):
        output = self.root / "workdir" / "quartus" / self.config["project"]
        output.mkdir(parents=True)
        old = output / "stale.sof"
        old.write_text("old")
        with patch.object(quartus, "ROOT", self.root), patch.object(quartus, "load_config", return_value=self.config), \
                patch.object(quartus, "stage"), patch.object(quartus, "run"), \
                patch.object(quartus.shutil, "which", return_value="quartus_sh"), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(quartus.main([]), 1)
        self.assertFalse(old.exists())

    def test_backend_pairs_select_exactly_one_file(self):
        # Finite backend selection: every portable/Intel pair contributes exactly
        # one file to the hardware list, and a list with both or neither fails.
        pairs = (("src/common/rtl/n2a_sync_ram.sv", "src/common/rtl/n2a_sync_ram_intel.sv"),
                 ("src/common/rtl/n2a_sdp_ram_portable.sv", "src/common/rtl/n2a_sdp_ram_intel.sv"),
                 ("src/nand2doom/rtl/other/n2d_de10_lite_clock_portable.sv",
                  "src/nand2doom/rtl/other/n2d_de10_lite_clock_intel.sv"),
                 ("src/nand2doom/rtl/other/n2d_jtag_tap_portable.sv",
                  "src/nand2doom/rtl/other/n2d_jtag_tap_intel.sv"),
                 ("src/common/rtl/n2a_tdp_ram_portable.sv", "src/common/rtl/n2a_tdp_ram_intel.sv"))
        sources = self.config["sources"]
        for portable, intel in pairs:
            with self.subTest(pair=intel):
                self.assertEqual(1, sum(source in sources for source in (portable, intel)))
                self.assertIn(intel, sources)
                self.assertEqual(1, sum(1 for path in (ROOT / portable, ROOT / intel) if path.is_file()) - 1)
        for bad in (sources + ["src/nand2doom/rtl/other/n2d_de10_lite_clock_portable.sv"],
                    [source for source in sources if "n2d_de10_lite_clock" not in source]):
            with self.subTest(bad=len(bad)):
                self.assertNotEqual(1, sum(source in bad for source in pairs[2]))

    @unittest.skipUnless(shutil.which("verilator"), "verilator not installed")
    def test_intel_jtag_tap_lints_against_vendor_port_stub(self):
        # The Intel TAP backend is only in the Quartus list; lint it with the
        # common sld_virtual_jtag port stub so its wiring is checked here.
        sources = ["src/common/dv/jtag/sld_virtual_jtag_lint_stub.sv",
                   "src/common/rtl/n2a_jtag_virtual.sv",
                   "src/nand2doom/rtl/other/n2d_jtag_tap_intel.sv"]
        with tempfile.TemporaryDirectory() as directory:
            # Only the stub's file name differs from its vendor module name.
            waiver = Path(directory) / "stub.vlt"
            waiver.write_text('`verilator_config\n'
                              'lint_off -rule DECLFILENAME -file "*/sld_virtual_jtag_lint_stub.sv"\n')
            result = subprocess.run(
                ["verilator", "--lint-only", "-Wall", "--top-module", "n2d_jtag_tap",
                 str(waiver), *sources],
                cwd=ROOT, capture_output=True, text=True, timeout=120, check=False)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertNotIn("%Warning", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
