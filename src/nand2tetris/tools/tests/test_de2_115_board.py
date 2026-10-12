"""DE2-115 board project checks: pin provenance and Verilator lint, no Quartus.

The board top is prepared for a later synthesis run (wiki/src/nand2tetris/system/
HAS.md, DE2-115 board port). These checks prove that every pin/electrical line is copied
verbatim from the reviewed nand2linux DE2-115 project, that every source the
Quartus project names exists, and that the board top lints clean under
Verilator -Wall with the same file list (portable memory backends in place of
the Intel ones, and port stubs for the vendor PLL and Virtual JTAG primitives).
"""
from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[4]
FPGA = ROOT / "src/nand2tetris/fpga"
QSF = FPGA / "hack_de2_115.qsf"
N2L_QSF = ROOT / "src/nand2linux/fpga/n2l_de2_115.qsf"
LINT_PREFIX = (
    "src/nand2tetris/dv/fpga/hack_de2_115_lint.vlt",
    "src/nand2tetris/dv/fpga/altpll_lint_stub.sv",
    "src/common/dv/jtag/sld_virtual_jtag_lint_stub.sv",
)
PORTABLE = {
    "n2a_rom_intel.sv": "n2a_rom_portable.sv",
    "n2a_sync_ram_intel.sv": "n2a_sync_ram.sv",
    "n2a_tdp_ram_intel.sv": "n2a_tdp_ram_portable.sv",
}
SOURCE = re.compile(r"^set_global_assignment -name SYSTEMVERILOG_FILE (\S+)$")
FAMILY = re.compile(
    r'^set_parameter -name INTEL_DEVICE_FAMILY "Cyclone IV E" -to "hack_computer:u_hack_computer\|(\w+):(\w+)"$')
INSTANCE = re.compile(r"^    (n2a_\w+) #\(.*?^    \) (u_\w+) \(", re.S | re.M)
DISPLAY_PIN = re.compile(r"^set_\w+_assignment .* -to (LEDR|LEDG|HEX[0-7])\[[0-9*]+\]$")


def qsf_lines(path):
    return [line.strip() for line in path.read_text().splitlines()
            if line.strip() and not line.startswith("#")]


def board_sources():
    sources = []
    for line in qsf_lines(QSF):
        match = SOURCE.match(line)
        if match:
            path = (FPGA / match.group(1)).resolve()
            sources.append(path.parent / PORTABLE.get(path.name, path.name))
    return sources


class De2115Board(unittest.TestCase):
    def test_pin_lines_are_copied_from_reviewed_n2l_project(self):
        reviewed = set(qsf_lines(N2L_QSF))
        pin_lines = [line for line in qsf_lines(QSF)
                     if line.startswith(("set_location_assignment", "set_instance_assignment"))]
        self.assertEqual(118, sum(line.startswith("set_location_assignment") for line in pin_lines))
        self.assertEqual([], [line for line in pin_lines if line not in reviewed])

    def test_unused_displays_are_pinned_and_driven_off(self):
        # Every LED and 7-segment pin and I/O-standard line of the reviewed
        # project, and only those; the top drives LEDs low and segments high.
        def display_lines(path):
            return [line for line in qsf_lines(path) if DISPLAY_PIN.match(line)]
        self.assertEqual(display_lines(N2L_QSF), display_lines(QSF))
        # 83 locations, LEDR[*] and LEDG[*] standards, one standard per segment
        self.assertEqual(83 + 2 + 8 * 7, len(display_lines(QSF)))
        top = (FPGA / "hack_de2_115.sv").read_text()
        for port in ("LEDR", "LEDG"):
            self.assertIn(f"    assign {port} = '0;\n", top)
        for digit in range(8):
            self.assertIn(f"    assign HEX{digit} = '1;\n", top)

    def test_project_identity_matches_board(self):
        lines = qsf_lines(QSF)
        self.assertIn('set_global_assignment -name DEVICE EP4CE115F29C7', lines)
        self.assertIn('set_global_assignment -name TOP_LEVEL_ENTITY hack_de2_115', lines)
        self.assertIn('set_global_assignment -name SDC_FILE hack_de2_115.sdc', lines)
        self.assertIn('PROJECT_REVISION = "hack_de2_115"', (FPGA / "hack_de2_115.qpf").read_text())

    def test_intel_memories_select_the_board_family(self):
        intel_modules = {Path(match.group(1)).name.removesuffix("_intel.sv")
                         for match in map(SOURCE.match, qsf_lines(QSF))
                         if match and match.group(1).endswith("_intel.sv")}
        computer = (ROOT / "src/nand2tetris/rtl/system/hack_computer.sv").read_text()
        expected = {(module, name) for module, name in INSTANCE.findall(computer)
                    if module in intel_modules}
        selected = {match.groups() for match in map(FAMILY.match, qsf_lines(QSF)) if match}
        self.assertEqual({"n2a_rom", "n2a_sync_ram", "n2a_tdp_ram"}, intel_modules)
        self.assertEqual(3, len(expected))
        self.assertEqual(expected, selected)
        self.assertIn(") u_hack_computer (", (FPGA / "hack_de2_115.sv").read_text())

    def test_every_project_source_exists(self):
        for line in qsf_lines(QSF):
            match = SOURCE.match(line)
            if match:
                self.assertTrue((FPGA / match.group(1)).is_file(), match.group(1))

    def test_board_top_lints_clean(self):
        verilator = shutil.which("verilator")
        self.assertIsNotNone(verilator, "Verilator is required")
        command = [verilator, "--lint-only", "-Wall", "-I.", "--top-module", "hack_de2_115",
                   *LINT_PREFIX, *(str(path.relative_to(ROOT)) for path in board_sources())]
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)
        self.assertNotIn("%Warning", result.stderr)


if __name__ == "__main__":
    unittest.main()
