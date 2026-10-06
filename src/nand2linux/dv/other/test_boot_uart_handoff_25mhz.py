"""25 MHz (DE2-115) cold-boot handoff: bit_clks 12 (12.5-clock exact 2 Mbaud)
and a 500-clock quiet guard, four 2 Mbaud characters as at 12.5 MHz."""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


@cocotb.test(timeout_time=200, timeout_unit="us")
async def boot_rate_handoff_25mhz(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25_000_000, 1200, 305)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.rx_valid.value = 0
    dut.rx_byte.value = 0
    dut.rx_errors.value = 0
    dut.rx_idle.value = 1
    dut.tx_ready.value = 1
    dut.tx_drained.value = 1
    dut.engine_tx_valid.value = 0
    dut.engine_tx_byte.value = 0
    cocotb.start_soon(Clock(dut.clk, 40, unit="ns").start())
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0

    async def send(byte):
        await FallingEdge(dut.clk)
        dut.rx_byte.value = byte
        dut.rx_valid.value = 1
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        dut.rx_valid.value = 0

    assert int(dut.phy_bit_clks.value) == 12
    await send(ord("I"))
    observed = []
    for _ in range(8):
        await Timer(1, unit="ns")
        assert int(dut.phy_tx_valid.value)
        observed.append(int(dut.phy_tx_byte.value))
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
    assert bytes(observed) == b"N2DMA\x01\x02\n"

    await send(ord("B"))
    dut.tx_drained.value = 0
    await Timer(1, unit="ns")
    assert (int(dut.phy_tx_valid.value), int(dut.phy_tx_byte.value)) == (1, ord("b"))
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.tx_drained.value = 1
    # Four characters of quiet: 500 clocks (20 us), the 12.5 MHz guard's time
    for _ in range(499):
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.high_rate.value) == 0
        assert int(dut.phy_bit_clks.value) == 12
    for _ in range(4):
        await RisingEdge(dut.clk)
        await ReadOnly()
    assert int(dut.high_rate.value) == 1
    assert int(dut.phy_bit_clks.value) == 12
    assert int(dut.fault.value) == 0
