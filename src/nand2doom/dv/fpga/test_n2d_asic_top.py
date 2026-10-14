"""n2d_asic_top lockstep equivalence with the n2d_de2_115 board fixture."""
import cocotb
from cocotb.utils import get_sim_time

from src.nand2doom.dv.fpga.test_n2d_de2_115 import board_contract

# n2d_asic_top_fixture mismatch vector, most significant first.
GROUPS = ("jtag tdo", "halt_ack", "system reset", "init_done", "DQ output enable",
          "DQ data", "DQM", "SDRAM command", "CKE/CS_N", "SDRAM bank/address",
          "DRAM_CLK", "VGA_CLK", "HS/VS", "RGB", "UART_TX", "unused")


@cocotb.test(timeout_time=25, timeout_unit="ms")
async def asic_top_board_equivalence(dut):
    # The full DE2-115 board contract (SDRAM, 3 Mbaud UART debug and stream
    # load, PS/2, palette/framebuffer swap and VGA DAC) runs on the board
    # pins while the fixture compares every ASIC output on each 25 MHz phase.
    await board_contract(dut)
    compares = int(dut.compare_count_o.value)
    mismatches = int(dut.mismatch_count_o.value)
    first = int(dut.first_mismatch_o.value)
    named = [name for bit, name in enumerate(GROUPS) if first >> (15 - bit) & 1]
    assert mismatches == 0, f"{mismatches} mismatching samples; first in {named}"
    # One sample per 20 ns CLOCK_50 period: the comparator saw the whole run.
    assert compares >= int(get_sim_time(unit="ns")) // 20 - 1, compares
    cocotb.log.info(f"PASS n2d_asic_top equals n2d_de2_115 on {compares} samples")
