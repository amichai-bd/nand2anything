"""G5 actual canonical scanout, public pins only; one scenario per target.

No compilation/execution is implied by this source checkpoint. Each future
target selects ONE test below, 2M pixel clocks/120s, seed85. Bus12.5MHz and
pixel25MHz are the existing board relationship. The independent oracle is
anchored once by public VSYNC, never re-aligned to hide later drift.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from src.nand2linux.dv.display.vga_scanout_oracle import (
    FRAME, MAX_CYCLES, PIXEL_NS, VSYNC_TO_FRAME, boundary_schedule, contents, expected)


class Scanout:
    def __init__(self, dut):
        self.dut = dut
        self.text, self.font = contents()
        self.cycles = 0
        self.anchor = None
        self.observe = False
        self.rgb_start = None
        self.settings = lambda n: (1, 0x70)
        self.structural_off = False
        self.monitor = None

    async def sample(self):
        previous_vsync = None
        while True:
            await RisingEdge(self.dut.pixel_clk_i)
            await ReadOnly()
            self.cycles += 1
            assert self.cycles <= MAX_CYCLES, 'G5 pixel budget exhausted'
            if not self.observe:
                previous_vsync = None
                continue
            pins = tuple(int(p.value) for p in
                         (self.dut.hsync_o, self.dut.vsync_o,
                          self.dut.red_o, self.dut.green_o, self.dut.blue_o))
            if self.structural_off:
                assert pins == (1, 1, 0, 0, 0), (self.cycles, pins)
                continue
            if self.anchor is None and previous_vsync == 1 and pins[1] == 0:
                self.anchor = self.cycles
            previous_vsync = pins[1]
            if self.anchor is None:
                continue
            relative = self.cycles - self.anchor
            # Falling VSYNC denotes output x=0,y=490 by the timing contract.
            # Verify that interpretation: HS falls656 pixels later/rises752,
            # VS rises1600 later, and the entire pattern repeats420000 later.
            # RGB uses this SAME coordinate, with no fitted shift/extra delay.
            # Thus differing sync/glyph latency fails at cell and blank edges;
            # two memory reads are not assumed to "cancel" an RGB offset.
            enabled, color = self.settings(relative)
            want = expected(relative, self.text, self.font, enabled=enabled, color=color)
            assert pins[:2] == want[:2], ('sync', self.cycles, relative, pins, want)
            if self.rgb_start is not None and self.cycles >= self.rgb_start:
                assert pins == want, ('RGB alignment', self.cycles, relative, pins, want)

    async def until(self, cycle):
        assert cycle <= MAX_CYCLES
        while self.cycles < cycle:
            await RisingEdge(self.dut.pixel_clk_i)
            # Main stimulus resumes AFTER the ReadOnly monitor, not in its
            # scheduling region; the monitor still checks every intervening edge.
            await Timer(1, unit='ns')

    async def access(self, word, data=None, mask=15):
        d = self.dut
        await FallingEdge(d.clk_i)
        d.word_address_i.value = word
        d.byte_enable_i.value = mask
        d.write_data_i.value = 0 if data is None else data
        d.read_i.value = int(data is None)
        d.write_i.value = int(data is not None)
        await RisingEdge(d.clk_i)
        await Timer(1, unit='ns')
        result = int(d.read_data_o.value)
        await FallingEdge(d.clk_i)
        d.read_i.value = 0
        d.write_i.value = 0
        return result

    async def start(self, phase=7, *, enabled=1, color=0x70, structural_off=False):
        assert int(os.environ['DV_SEED']) == 85
        assert int(os.environ['DV_CLOCK_HZ']) == 25_000_000
        assert int(os.environ['DV_MAX_CYCLES']) == MAX_CYCLES
        d = self.dut
        for name in ('clk_i', 'pixel_clk_i', 'read_i', 'write_i',
                     'word_address_i', 'byte_enable_i', 'write_data_i'):
            getattr(d, name).value = 0
        d.reset_i.value = 1
        d.advance_i.value = 1
        cocotb.start_soon(Clock(d.clk_i, 80, unit='ns').start())
        await Timer(phase, unit='ns')
        self.monitor = cocotb.start_soon(self.sample())
        cocotb.start_soon(Clock(d.pixel_clk_i, PIXEL_NS, unit='ns').start())
        for _ in range(5):
            await RisingEdge(d.clk_i)
        await FallingEdge(d.clk_i)
        d.reset_i.value = 0
        assert await self.access(0) == 1
        assert await self.access(1) == 0x70
        assert await self.access(3) == 0x10081e50
        for base, data in ((1024, self.text), (2048, self.font)):
            for offset in range(0, 4096, 4):
                await self.access(base + offset // 4,
                                  int.from_bytes(data[offset:offset + 4], 'little'))
            for offset in (0, 4, 2396, 4092):
                assert await self.access(base + offset // 4) == int.from_bytes(
                    data[offset:offset + 4], 'little')
        await self.access(1, color)
        await self.access(0, enabled)
        self.settings = lambda n: (enabled, color)
        self.structural_off = structural_off
        self.observe = True

    async def aligned(self, *, settle=True):
        deadline = self.cycles + FRAME + 1
        while self.anchor is None:
            assert self.cycles < deadline, 'no public falling VSYNC within a frame'
            await self.until(self.cycles + 1)
        start = self.anchor + (FRAME if settle else 0)
        await self.until(start)
        self.rgb_start = start
        return start

    def close(self):
        if self.monitor is not None:
            self.monitor.cancel()


async def raster(dut, *, enabled=1, color=0xe1):
    s = Scanout(dut)
    try:
        await s.start(enabled=enabled, color=color)
        start = await s.aligned()
        await s.until(start + 2 * FRAME - 1)
        # The monitor became enabled just after start's sample. Check that
        # first sample in the next equal frame: every coordinate is checked
        # twice by including the final repeated anchor sample as well.
        await s.until(start + 2 * FRAME)
    finally:
        s.close()


async def boundary(dut, phase, before, change):
    s = Scanout(dut)
    old, new, word = {'color': ((1, 0x70), (1, 0xe1), 1),
                      'disable': ((1, 0x70), (0, 0x70), 0),
                      'enable': ((0, 0x70), (1, 0x70), 0)}[change]
    try:
        await s.start(phase, enabled=old[0], color=old[1])
        start = await s.aligned()
        write_at, _, setting = boundary_schedule(before, old, new)
        # Schedule coordinates remain relative to the ORIGINAL public edge.
        s.settings = lambda n: setting(n - FRAME)
        await s.until(start + write_at)
        value = new[1] if word == 1 else new[0]
        await s.access(word, value)
        # The bus edge arrives <=80ns after stimulus, safely outside1us margin.
        # Readback is requested state only, never pixel-active evidence.
        assert await s.access(word) == value
        await s.until(start + VSYNC_TO_FRAME + 2 * FRAME)
    finally:
        s.close()


@cocotb.test(timeout_time=80, timeout_unit='ms')
async def canonical_raster(dut):
    await raster(dut)


@cocotb.test(timeout_time=80, timeout_unit='ms')
async def canonical_palette(dut):
    await raster(dut, color=0x2d)


@cocotb.test(timeout_time=80, timeout_unit='ms')
async def canonical_runtime_disabled(dut):
    await raster(dut, enabled=0)


@cocotb.test(timeout_time=80, timeout_unit='ms')
async def canonical_structural_disabled(dut):
    # This test REQUIRES fixture SCANOUT_ENABLE=0 in its separate target.
    s = Scanout(dut)
    try:
        await s.start(structural_off=True)
        await s.until(s.cycles + 2 * FRAME)
        assert await s.access(0) == 1  # Requested enable cannot instantiate scanout.
        assert await s.access(3) == 0x10081e50
    finally:
        s.close()


@cocotb.test(timeout_time=80, timeout_unit='ms')
async def canonical_color_before_7(dut):
    await boundary(dut, 7, True, 'color')


@cocotb.test(timeout_time=80, timeout_unit='ms')
async def canonical_color_after_19(dut):
    await boundary(dut, 19, False, 'color')


@cocotb.test(timeout_time=80, timeout_unit='ms')
async def canonical_disable_before_19(dut):
    await boundary(dut, 19, True, 'disable')


@cocotb.test(timeout_time=80, timeout_unit='ms')
async def canonical_enable_after_7(dut):
    await boundary(dut, 7, False, 'enable')


@cocotb.test(timeout_time=80, timeout_unit='ms')
async def canonical_reset_reacquire(dut):
    s = Scanout(dut)
    try:
        await s.start()
        start = await s.aligned(settle=False)
        await s.until(start + FRAME)
        s.observe = False
        s.anchor = None
        s.rgb_start = None
        await FallingEdge(dut.clk_i)
        dut.reset_i.value = 1
        for _ in range(5):
            await RisingEdge(dut.clk_i)
        await Timer(1, unit='ns')
        assert tuple(int(p.value) for p in (dut.hsync_o, dut.vsync_o,
                     dut.red_o, dut.green_o, dut.blue_o)) == (1, 1, 0, 0, 0)
        await FallingEdge(dut.clk_i)
        dut.reset_i.value = 0
        assert await s.access(0) == 1
        assert await s.access(1) == 0x70
        s.observe = True
        start = await s.aligned(settle=False)
        await s.until(start + FRAME)
    finally:
        s.close()
