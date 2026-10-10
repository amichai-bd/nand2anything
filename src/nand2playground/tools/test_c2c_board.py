"""Exact board-pin, electrical, source-selection and staging checks.

GPIO values come from the Terasic pin tables linked in c2c/HAS.md; oscillator,
button, LED and console assignments additionally match reviewed local QSFs.
"""
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from src.nand2playground.tools.stage_quartus import ROOT, FPGA, stage

# Terasic DE2-115 table 4-12 and DE10-Lite table 3-7, GPIO[22..35].
GPIO_PINS = {
    "de2_115": "AG25 AD25 AH25 AE25 AG22 AE24 AH22 AF26 AE20 AG23 AF20 AH26 AH23 AG26".split(),
    "de10_lite": "AA9 Y8 AA8 Y7 AA7 Y6 AA6 Y5 AA5 Y4 AB3 Y3 AB2 AA2".split(),
}
SIGNALS = ["C2C_READY_N", "C2C_PEER_READY_N", "C2C_TX_REQ", "C2C_RX_REQ",
           "C2C_TX_D[0]", "C2C_RX_D[0]", "C2C_TX_D[1]", "C2C_RX_D[1]",
           "C2C_TX_D[2]", "C2C_RX_D[2]", "C2C_TX_D[3]", "C2C_RX_D[3]",
           "C2C_RX_ACK", "C2C_TX_ACK"]
SOURCE = re.compile(r"^set_global_assignment -name SYSTEMVERILOG_FILE (\S+)$", re.M)


def locations(text):
    return dict((name, pin) for pin, name in re.findall(
        r"^set_location_assignment PIN_(\w+) -to (\S+)$", text, re.M))


def sources(board, portable=False):
    result = [(FPGA / name).resolve() for name in SOURCE.findall(
        (FPGA / f"n2p_c2c_{board}.qsf").read_text())]
    return [p.with_name("n2a_sync_ram.sv") if portable and p.name == "n2a_sync_ram_intel.sv" else p
            for p in result]


class BoardTest(unittest.TestCase):
    def test_gpio_pin_roles_and_electrical_properties(self):
        for board, pins in GPIO_PINS.items():
            with self.subTest(board=board):
                text = (FPGA / f"n2p_c2c_{board}.qsf").read_text()
                actual = locations(text)
                self.assertEqual(len(actual), len(set(actual.values())), "pin collision")
                self.assertEqual(dict(zip(SIGNALS, pins)),
                                 {key: value for key, value in actual.items() if key.startswith("C2C_")})
                for index, signal in enumerate(SIGNALS):
                    self.assertIn(f'set_instance_assignment -name IO_STANDARD "3.3-V LVTTL" -to {signal}\n', text)
                    property_ = ('CURRENT_STRENGTH_NEW "MINIMUM CURRENT"' if index % 2 == 0
                                 else 'WEAK_PULL_UP_RESISTOR ON')
                    self.assertIn(f'set_instance_assignment -name {property_} -to {signal}\n', text)
                self.assertIn('RESERVE_ALL_UNUSED_PINS "AS INPUT TRI-STATED"', text)

    def test_reused_clock_reset_led_and_uart_pins(self):
        for board in GPIO_PINS:
            actual = locations((FPGA / f"n2p_c2c_{board}.qsf").read_text())
            remote = board == "de10_lite"
            ref = locations((FPGA / "n2p_dma_de10_lite.qsf" if remote else
                             ROOT / "src/nand2linux/fpga/n2l_de2_115.qsf").read_text())
            renames = {"CLOCK_50": "MAX10_CLK1_50", "KEY0_N": "KEY0_N"} if remote else {
                "CLOCK_50": "CLOCK_50", "KEY0_N": "KEY[0]", "LINK_LED": "LEDG[0]",
                "UART_RX": "UART_RX", "UART_TX": "UART_TX"}
            for name, pin in actual.items():
                if not name.startswith("C2C_"):
                    self.assertEqual(ref[renames.get(name, name)], pin, (board, name))
            # The remote image owns no console/PS2/header pins 1..4.
            if remote:
                self.assertFalse({"V10", "W10", "V9", "W9"} & set(actual.values()))

    def test_board_identity_memory_family_and_sources(self):
        for board in GPIO_PINS:
            text = (FPGA / f"n2p_c2c_{board}.qsf").read_text()
            self.assertIn(f'TOP_LEVEL_ENTITY n2p_c2c_{board}', text)
            self.assertIn('10M50DAF484C7G' if board == "de10_lite" else 'EP4CE115F29C7', text)
            self.assertEqual(1, sum(p.name == "n2a_sync_ram_intel.sv" for p in sources(board)))
            for source in sources(board):
                self.assertTrue(source.is_file(), source)
            if board == "de2_115":
                self.assertIn('set_parameter -name INTEL_DEVICE_FAMILY "Cyclone IV E" -to '
                              '"n2p_c2c_board:u_board|n2p_c2c_node:u_node|n2a_sync_ram:u_mem"', text)

    def test_both_board_source_closures_lint(self):
        verilator = shutil.which("verilator")
        self.assertIsNotNone(verilator, "Verilator is required")
        for board in GPIO_PINS:
            command = [verilator, "--lint-only", "-Wall", "-I.", "--top-module", f"n2p_c2c_{board}",
                       "src/nand2playground/dv/fpga/n2p_c2c_board_lint.v",
                       *(str(p.relative_to(ROOT)) for p in sources(board, portable=True))]
            result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=120)
            self.assertEqual(0, result.returncode, result.stdout + result.stderr)
            self.assertNotIn("%Warning", result.stderr)

    def test_staging_copies_exact_sources_without_rewriting(self):
        (ROOT / "workdir").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "workdir") as temp:
            for project in ("n2p_dma_de10_lite", "n2p_c2c_de2_115", "n2p_c2c_de10_lite"):
                output = Path(temp) / project
                staged = stage(output, project)
                text = (FPGA / (project + ".qsf")).read_text()
                files = [FPGA / (project + suffix) for suffix in (".qsf", ".qpf")]
                files += [(FPGA / name).resolve() for name in re.findall(
                    r"^set_global_assignment -name (?:SYSTEMVERILOG_FILE|SDC_FILE) (\S+)$", text, re.M)]
                for source in files:
                    self.assertEqual(source.read_bytes(), (output / source.relative_to(ROOT)).read_bytes())
                self.assertTrue((staged / (project + ".qsf")).is_file())
        with self.assertRaisesRegex(ValueError, "workdir"):
            stage(ROOT / "outside-generated")
        with self.assertRaisesRegex(ValueError, "unsupported"):
            stage(ROOT / "workdir/invalid", "other")


if __name__ == "__main__":
    unittest.main()
