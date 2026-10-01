"""Public byte-side pacing and bounded RX drain at exact 2 Mbaud."""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer


@cocotb.test()
async def exact_2m_mux_pacing(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 10000, 203)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.bit_clks.value = 6
    dut.con_tx_valid.value = 0
    dut.con_tx_byte.value = 0
    dut.phy_rx_valid.value = 0
    dut.phy_rx_byte.value = 0
    cycle = 0
    sent = []
    received = []

    async def observe():
        nonlocal cycle
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cycle += 1
            assert cycle < 10000
            if dut.phy_tx_valid.value:
                sent.append((cycle, int(dut.phy_tx_byte.value)))
            if dut.con_rx_valid.value:
                received.append(int(dut.con_rx_byte.value))

    clock = cocotb.start_soon(Clock(dut.clk, 80, unit='ns').start(start_high=False))
    observer = cocotb.start_soon(observe())
    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        for value in range(8):
            await FallingEdge(dut.clk)
            dut.con_tx_valid.value = 1
            dut.con_tx_byte.value = 0x30 + value
        await FallingEdge(dut.clk)
        dut.con_tx_valid.value = 0
        await ClockCycles(dut.clk, 540)
        assert [value for _, value in sent] == [0x30 + i for i in range(8)], sent
        intervals = [b[0] - a[0] for a, b in zip(sent, sent[1:])]
        assert intervals == [62, 63, 62, 63, 62, 63, 62], intervals
        assert int(dut.con_tx_dropped.value) == 0

        for value in range(64):
            await FallingEdge(dut.clk)
            dut.phy_rx_valid.value = 1
            dut.phy_rx_byte.value = 0x40 + value
            await FallingEdge(dut.clk)
            dut.phy_rx_valid.value = 0
            await ClockCycles(dut.clk, 61 + (value & 1))
        await ClockCycles(dut.clk, 100)
        assert received == [0x40 + i for i in range(64)], (len(received), received[:10])
        assert int(dut.con_rx_dropped.value) == 0

        await FallingEdge(dut.clk)
        dut.bit_clks.value = 25
        sent.clear()
        for value in (0x70, 0x71):
            await FallingEdge(dut.clk)
            dut.con_tx_valid.value = 1
            dut.con_tx_byte.value = value
        await FallingEdge(dut.clk)
        dut.con_tx_valid.value = 0
        await ClockCycles(dut.clk, 530)
        assert [value for _, value in sent] == [0x70, 0x71]
        assert sent[1][0] - sent[0][0] == 250
        dut._log.info('mux exact 2 Mbaud PASS tx_intervals=%s rx_bytes=64', intervals)
    finally:
        observer.cancel()
        clock.cancel()


@cocotb.test()
async def sustained_early_console_mux(dut):
    """A 16550-rate producer must cross the mux without byte loss."""
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 350_000, 248)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.bit_clks.value = 6
    dut.con_tx_valid.value = 0
    dut.con_tx_byte.value = 0
    dut.phy_rx_valid.value = 0
    dut.phy_rx_byte.value = 0
    expected = bytes(32 + (i * 37) % 95 for i in range(5000))
    got = []
    cycle = 0

    async def observe():
        nonlocal cycle
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cycle += 1
            assert cycle < 350_000, (cycle, len(got))
            if dut.phy_tx_valid.value:
                got.append(int(dut.phy_tx_byte.value))
                assert got[-1] == expected[len(got) - 1], (len(got), got[-1])

    clock = cocotb.start_soon(Clock(dut.clk, 80, unit='ns').start(start_high=False))
    observer = cocotb.start_soon(observe())
    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        for i, value in enumerate(expected):
            await FallingEdge(dut.clk)
            dut.con_tx_valid.value = 1
            dut.con_tx_byte.value = value
            await FallingEdge(dut.clk)
            dut.con_tx_valid.value = 0
            await ClockCycles(dut.clk, 61 + (i & 1))
        await ClockCycles(dut.clk, 128)
        assert bytes(got) == expected, (len(got), len(expected))
        assert int(dut.con_tx_dropped.value) == 0
        dut._log.info('mux sustained exact-rate stream PASS bytes=%d cycles=%d',
                      len(got), cycle)
    finally:
        observer.cancel()
        clock.cancel()


@cocotb.test()
async def reset_marker_drains_before_tail_bound(dut):
    """The maximum mux backlog and PHY shifter finish before helper reset."""
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 160_000, 254)
    marker = b'N2L_RESET_ARMING 57520100 00000040\r\n'
    expected = bytes((i * 37 + 11) & 0xFF for i in range(1024 - len(marker))) + marker
    got = bytearray()
    dut.clk.value = 0
    dut.rst.value = 1
    dut.bit_clks.value = 6
    dut.con_tx_valid.value = 0
    dut.con_tx_byte.value = 0
    dut.phy_rx_valid.value = 0
    dut.phy_rx_byte.value = 0
    clock = cocotb.start_soon(Clock(dut.clk, 80, unit='ns').start(start_high=False))

    async def receive_pin():
        for _ in expected:
            await FallingEdge(dut.uart_tx)
            await Timer(750, unit='ns')  # middle of first data bit, 2 Mbaud 8N1
            value = 0
            for bit in range(8):
                value |= int(dut.uart_tx.value) << bit
                await Timer(500, unit='ns')
            assert int(dut.uart_tx.value) == 1  # stop bit
            got.append(value)

    receiver = cocotb.start_soon(receive_pin())
    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        for value in expected:
            await FallingEdge(dut.clk)
            dut.con_tx_valid.value = 1
            dut.con_tx_byte.value = value
        await FallingEdge(dut.clk)
        dut.con_tx_valid.value = 0
        assert int(dut.con_tx_dropped.value) == 0
        # Model the helper's 10 ms after tcdrain. The 16550 may have emptied
        # before any of these downstream mux/PHY bytes reached the pin.
        await ClockCycles(dut.clk, 125_000)
        assert bytes(got) == expected, (len(got), got[-len(marker):])
        assert int(dut.phy_tx_drained.value) == 1
        assert int(dut.uart_tx.value) == 1
        await FallingEdge(dut.clk)
        dut.rst.value = 1
        await ClockCycles(dut.clk, 2)
        assert int(dut.uart_tx.value) == 1
        dut._log.info('full mux/PHY reset marker tail PASS bytes=%d', len(got))
    finally:
        receiver.cancel()
        clock.cancel()
