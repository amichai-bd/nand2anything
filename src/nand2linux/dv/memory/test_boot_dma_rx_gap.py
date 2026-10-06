"""The 25 MHz board's one-second receive gap: 25,000,000 clocks round-trips.

At CLK_SCALE 2 the boot-DMA wall-clock limits are 25M cycles, above the old
24-bit counters (16,777,215). An open frame must not fault before the full
gap and must fault right at it (a 24-bit counter would wrap and never fault).
"""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

GAP = 25_000_000
CLK_NS = 10


@cocotb.test()
async def boot_dma_rx_gap_25m(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25_000_000, 25_001_000, 306)
    cocotb.start_soon(Clock(dut.clk, CLK_NS, unit='ns').start())
    for name in ('rx_valid', 'rx_byte', 'rx_errors', 'expected_role', 'expected_seq_num',
                 'expected_seq_exhausted', 'expected_offset', 'done_valid', 'done_slot',
                 'read_slot', 'read_offset', 'reject_ready'):
        getattr(dut, name).value = 0
    dut.firmware_len.value = 8192
    dut.kernel_len.value = 1
    dut.dtb_len.value = 1
    dut.expected_generation.value = 9
    dut.rst.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    dut.rst.value = 0
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    assert int(dut.fault.value) == 0
    # Open a W frame with its first byte, then go silent
    dut.rx_byte.value = 0x57
    dut.rx_valid.value = 1
    await RisingEdge(dut.clk)
    await Timer(1, unit='ns')
    dut.rx_valid.value = 0
    await Timer((GAP - 4) * CLK_NS, unit='ns')
    assert int(dut.fault.value) == 0, 'gap fault before 25,000,000 clocks'
    await Timer(8 * CLK_NS, unit='ns')
    assert int(dut.fault.value) == 1, 'no gap fault at 25,000,000 clocks'
    dut._log.info('boot DMA receive gap PASS gap_cycles=%d', GAP)
