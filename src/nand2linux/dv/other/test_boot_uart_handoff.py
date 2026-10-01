"""Public byte-side check of the cold-boot control-rate transition."""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


@cocotb.test(timeout_time=100, timeout_unit="us")
async def boot_rate_handoff(dut):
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
    cocotb.start_soon(Clock(dut.clk, 80, unit="ns").start())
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

    async def sample():
        await Timer(1, unit="ns")
        return int(dut.phy_tx_valid.value), int(dut.phy_tx_byte.value)

    # Exact 2 Mbaud (bit_clks 6) in every state: no other control rate exists.
    assert int(dut.phy_bit_clks.value) == 6
    assert int(dut.engine_rx_valid.value) == 0
    await send(ord("I"))
    observed = []
    for _ in range(8):
        valid, byte = await sample()
        assert valid
        assert int(dut.phy_bit_clks.value) == 6
        observed.append(byte)
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
    assert bytes(observed) == b"N2DMA\x01\x02\n"
    assert int(dut.high_rate.value) == 0

    await send(ord("B"))
    dut.tx_drained.value = 0
    valid, byte = await sample()
    assert (valid, byte) == (1, ord("b"))
    assert int(dut.phy_bit_clks.value) == 6
    await RisingEdge(dut.clk)
    for _ in range(8):
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.high_rate.value) == 0
    await FallingEdge(dut.clk)
    dut.tx_drained.value = 1
    for _ in range(249):
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.high_rate.value) == 0
        assert int(dut.phy_bit_clks.value) == 6
    for _ in range(4):
        await RisingEdge(dut.clk)
        await ReadOnly()
    assert int(dut.high_rate.value) == 1
    assert int(dut.phy_bit_clks.value) == 6
    await FallingEdge(dut.clk)
    dut.engine_tx_valid.value = 1
    dut.engine_tx_byte.value = 0x5A
    dut.rx_valid.value = 1
    await Timer(1, unit="ns")
    assert int(dut.engine_rx_valid.value) == 1
    assert (int(dut.phy_tx_valid.value), int(dut.phy_tx_byte.value)) == (1, 0x5A)

    await FallingEdge(dut.clk)
    dut.rst.value = 1
    dut.rx_valid.value = 0
    dut.engine_tx_valid.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    await send(ord("W"))
    await Timer(1, unit="ns")
    assert int(dut.fault.value) == 1
    assert int(dut.high_rate.value) == 0
    assert int(dut.phy_tx_valid.value) == 0
    assert int(dut.phy_bit_clks.value) == 6
    await FallingEdge(dut.clk)
    dut.rst.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    dut.rx_errors.value = 1
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.fault.value) == 1
