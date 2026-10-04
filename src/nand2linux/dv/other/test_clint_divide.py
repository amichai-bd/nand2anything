"""CLINT mtime at the board timebase: one tick every MTIME_DIVIDE SoC clocks.

The 25 MHz DE2-115 divides by 2 so mtime keeps the 12.5 MHz timebase the
device tree announces. The reference is the clock count, not the RTL.
"""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

MTIME_LO_WORD = 0xBFF8 >> 2
MTIMECMP_LO_WORD = 0x4000 >> 2
MTIMECMP_HI_WORD = 0x4004 >> 2


@cocotb.test()
async def clint_mtime_divide(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) == (25_000_000, 2000, 304)
    divide = 2
    dut.clk.value = 0
    dut.rst.value = 1
    dut.wr_en.value = 0
    dut.word_idx.value = 0
    dut.wr_word.value = 0
    cocotb.start_soon(Clock(dut.clk, 40, unit='ns').start(start_high=False))

    async def write(word_idx, value):
        await FallingEdge(dut.clk)
        dut.wr_en.value = 1
        dut.word_idx.value = word_idx
        dut.wr_word.value = value
        await FallingEdge(dut.clk)
        dut.wr_en.value = 0

    for _ in range(3):
        await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    samples = []
    for _ in range(400):
        await RisingEdge(dut.clk)
        await ReadOnly()
        samples.append(int(dut.mtime.value))
    steps = [b - a for a, b in zip(samples, samples[1:])]
    assert set(steps) == {0, 1}, steps[:16]
    assert all(steps[i] != steps[i + 1] for i in range(len(steps) - 1)), steps[:16]
    # 399 clock intervals at one tick per two clocks: 199 or 200 ticks,
    # depending on the phase the first sample sees
    assert samples[-1] - samples[0] in ((len(samples) - 1) // divide,
                                        (len(samples) - 1) // divide + 1), (samples[0], samples[-1])

    # A software write replaces the count; ticks continue every other clock
    await write(MTIME_LO_WORD, 1000)
    await RisingEdge(dut.clk)
    await ReadOnly()
    start = int(dut.mtime.value)
    assert 1000 <= start <= 1001, start
    # mtimecmp 50 ticks ahead fires after 100 clocks (4 us at 25 MHz)
    await write(MTIMECMP_HI_WORD, 0)
    await write(MTIMECMP_LO_WORD, start + 50)
    clocks = 0
    while True:
        await RisingEdge(dut.clk)
        await ReadOnly()
        clocks += 1
        if int(dut.timer_irq.value):
            break
        assert clocks < 200, 'timer never fired'
    assert 90 <= clocks <= 100, clocks
    dut._log.info('CLINT divide-%d PASS ticks=%d irq_after=%d clocks', divide,
                  samples[-1] - samples[0], clocks)
