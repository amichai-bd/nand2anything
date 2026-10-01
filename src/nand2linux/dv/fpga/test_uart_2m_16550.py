"""Check the public 16550 byte cadence for the selected divisor-6 mode."""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge, Timer


@cocotb.test()
async def exact_2m_16550_pacing(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 5000, 202)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.wr_valid.value = 0
    dut.wr_word.value = 0
    dut.wr_lanes.value = 0
    dut.rd_valid.value = 0
    dut.rd_lanes.value = 0
    dut.word_idx.value = 0
    dut.rx_valid.value = 0
    dut.rx_byte.value = 0
    cycle = 0
    emitted = []

    async def observe():
        nonlocal cycle
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cycle += 1
            assert cycle < 5000
            if dut.tx_valid.value:
                emitted.append((cycle, int(dut.tx_byte.value)))

    async def write(value, lane):
        await FallingEdge(dut.clk)
        dut.wr_valid.value = 1
        dut.wr_lanes.value = 1 << lane
        dut.wr_word.value = value << (8 * lane)
        await FallingEdge(dut.clk)
        dut.wr_valid.value = 0

    clock = cocotb.start_soon(Clock(dut.clk, 80, unit='ns').start(start_high=False))
    observer = cocotb.start_soon(observe())
    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await write(0x83, 3)  # DLAB + 8N1
        await write(6, 0)     # DLL
        await write(0, 1)     # DLM
        await write(0x03, 3)  # 8N1, enable THR
        await ReadOnly()
        assert int(dut.divisor.value) == 6
        for value in range(8):
            await write(0x40 + value, 0)
        await ClockCycles(dut.clk, 550)
        await ReadOnly()
        assert [value for _, value in emitted] == [0x40 + i for i in range(8)], emitted
        intervals = [b[0] - a[0] for a, b in zip(emitted, emitted[1:])]
        assert intervals == [62, 63, 62, 63, 62, 63, 62], intervals
        dut._log.info('16550 exact 2 Mbaud pacing PASS bytes=8 intervals=%s', intervals)
    finally:
        observer.cancel()
        clock.cancel()


@cocotb.test()
async def irq_reflects_committed_receive_state(dut):
    """A received byte changes external IRQ at the edge, with no MMIO-to-PLIC feedthrough."""
    dut.clk.value = 0
    dut.rst.value = 1
    dut.wr_valid.value = 0
    dut.wr_word.value = 0
    dut.wr_lanes.value = 0
    dut.rd_valid.value = 0
    dut.rd_lanes.value = 0
    dut.word_idx.value = 0
    dut.rx_valid.value = 0
    dut.rx_byte.value = 0
    clock = cocotb.start_soon(Clock(dut.clk, 80, unit='ns').start(start_high=False))

    async def write(value, lane):
        await FallingEdge(dut.clk)
        dut.wr_valid.value = 1
        dut.wr_lanes.value = 1 << lane
        dut.wr_word.value = value << (8 * lane)
        await FallingEdge(dut.clk)
        dut.wr_valid.value = 0

    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await write(0x01, 2)  # FIFO enabled, trigger one byte
        await write(0x01, 1)  # RDA interrupt enabled
        await ReadOnly()
        assert int(dut.uart_irq.value) == 0

        await FallingEdge(dut.clk)
        dut.rx_valid.value = 1
        dut.rx_byte.value = 0xa5
        await Timer(1, unit='ns')
        assert int(dut.uart_irq.value) == 0, 'IRQ changed before RX acceptance edge'
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.uart_irq.value) == 1, 'committed RX byte did not raise IRQ'

        await FallingEdge(dut.clk)
        dut.rx_valid.value = 0
        dut.rd_valid.value = 1
        dut.rd_lanes.value = 1  # RBR read consumes the only byte
        await Timer(1, unit='ns')
        assert int(dut.uart_irq.value) == 1, 'IRQ cleared before RBR read edge'
        await RisingEdge(dut.clk)
        await ReadOnly()
        assert int(dut.uart_irq.value) == 0, 'RBR read did not clear IRQ'
    finally:
        clock.cancel()


@cocotb.test()
async def polled_early_console_stream(dut):
    """A firmware-style LSR/THR loop must emit a long early boot log exactly."""
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (12_500_000, 350_000, 247)
    dut.clk.value = 0
    dut.rst.value = 1
    dut.wr_valid.value = 0
    dut.wr_word.value = 0
    dut.wr_lanes.value = 0
    dut.rd_valid.value = 0
    dut.rd_lanes.value = 0
    dut.word_idx.value = 0
    dut.rx_valid.value = 0
    dut.rx_byte.value = 0
    expected = bytes(32 + (i * 37) % 95 for i in range(5000))
    emitted = []
    cycle = 0

    async def observe():
        nonlocal cycle
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            cycle += 1
            assert cycle < 350_000, (cycle, len(emitted))
            if dut.tx_valid.value:
                emitted.append(int(dut.tx_byte.value))
                assert emitted[-1] == expected[len(emitted) - 1], (len(emitted), emitted[-1])

    async def write(value, lane):
        await FallingEdge(dut.clk)
        dut.word_idx.value = 0
        dut.wr_valid.value = 1
        dut.wr_lanes.value = 1 << lane
        dut.wr_word.value = value << (8 * lane)
        await FallingEdge(dut.clk)
        dut.wr_valid.value = 0

    clock = cocotb.start_soon(Clock(dut.clk, 80, unit='ns').start(start_high=False))
    observer = cocotb.start_soon(observe())
    try:
        await ClockCycles(dut.clk, 4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        await write(0x83, 3)
        await write(6, 0)
        await write(0, 1)
        await write(0x03, 3)
        assert int(dut.divisor.value) == 6
        for value in expected:
            while True:
                await FallingEdge(dut.clk)
                dut.word_idx.value = 1
                await RisingEdge(dut.clk)
                await ReadOnly()
                if (int(dut.rd_word.value) >> 8) & 0x20:
                    break
            await write(value, 0)
        await ClockCycles(dut.clk, 128)
        assert bytes(emitted) == expected, (len(emitted), len(expected))
        dut._log.info('polled exact 2 Mbaud stream PASS bytes=%d cycles=%d',
                      len(emitted), cycle)
    finally:
        observer.cancel()
        clock.cancel()
