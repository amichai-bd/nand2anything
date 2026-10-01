"""Public-port contract of the cached boot ROM composition over the common ROM.

Oracle from the cached MAS "Boot ROM" (n2l_ram contract) and the common ROM
contract, not from the RTL structure:
- A channel request (valid with a line address) inside the ROM window
  [BASE_LINE, BASE_LINE + DEPTH) raises that channel's `hit` in the same cycle;
  an address outside the window never hits and never gets a response.
- A hit request driven before edge E1 is captured into that channel's slot at
  E1; the single ROM read port serves slots in the order data > fill > fetch,
  one per cycle, and a slot served at E1's following cycle answers after the
  next edge E2: `late` is high for exactly that one cycle with `late_line`
  equal to the image row at `line_addr - BASE_LINE` (two sampled edges in
  total, one edge after capture). Channels served later answer one cycle
  apart in priority order.
- Reset flushes pending slots: no late pulse after a reset that interrupts a
  captured request, and the ROM contents are unchanged afterwards.
- Image rows are the tracked 256 x 128 fixture image, staged as a runtime
  input and parsed under the exact-image rule (word w of a row is bits
  [32w +: 32], exactly as $readmemh loads the producer's row).
"""
import os
from pathlib import Path
import sys

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tools/build"))
import rom_image  # noqa: E402

EXPECTED_CLOCK_HZ = 12_500_000
IMAGE = "src/nand2linux/dv/other/rom_images/n2l_boot_rom_fixture.hex"
BASE_LINE = 0x8000_0000 >> 4  # N2L_BOOTROM_BASE_ADDR / CACHE_LINE_BYTES
DEPTH = 0x1000 // 16          # N2L_BOOTROM_SIZE_BYTES / CACHE_LINE_BYTES
CHANNELS = ("fetch", "data", "fill")


@cocotb.test(timeout_time=200, timeout_unit="us")
async def cached_boot_rom_contract(dut) -> None:
    seed = int(os.environ["DV_SEED"])
    clock_hz = int(os.environ["DV_CLOCK_HZ"])
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    assert seed >= 0, f"seed must be non-negative: {seed}"
    assert clock_hz == EXPECTED_CLOCK_HZ, (
        f"clock contract mismatch: expected={EXPECTED_CLOCK_HZ} observed={clock_hz}")
    assert max_cycles >= 128, f"cycle budget too small: {max_cycles}"
    period_ns = 1_000_000_000 // clock_hz

    tracked = ROOT / IMAGE
    staged = Path.cwd() / tracked.name
    assert staged.is_file(), f"runtime input {tracked.name} was not staged into {Path.cwd()}"
    assert staged.read_bytes() == tracked.read_bytes(), "staged image differs from the tracked file"
    image = rom_image.parse_hex_text(rom_image.read_text_exact(tracked), 128, DEPTH)
    cocotb.log.info("cached_boot_rom seed=%d clock_hz=%d max_cycles=%d image_sha256=%s",
                    seed, clock_hz, max_cycles, rom_image.sha256_text(rom_image.read_text_exact(tracked)))
    cycles = 0

    def drive(channel: str, valid: bool, line: int = 0) -> None:
        getattr(dut, f"{channel}_valid").value = int(valid)
        getattr(dut, f"{channel}_line_addr").value = line

    async def edge() -> None:
        nonlocal cycles
        cycles += 1
        assert cycles <= max_cycles, f"cycle budget exceeded: {cycles}>{max_cycles}"
        await RisingEdge(dut.clk)
        await ReadOnly()

    def lates() -> dict[str, int]:
        return {c: int(getattr(dut, f"{c}_late").value) for c in CHANNELS}

    def expect_row(channel: str, line: int) -> None:
        observed = int(getattr(dut, f"{channel}_late_line").value)
        expected = image.words[line - BASE_LINE]
        assert observed == expected, (
            f"{channel} line 0x{line:x}: expected=0x{expected:032x} observed=0x{observed:032x}")

    for c in CHANNELS:
        drive(c, False)
    dut.clk.value = 0
    dut.rst.value = 1
    cocotb.start_soon(Clock(dut.clk, period_ns, unit="ns").start())
    await edge()
    await edge()
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    await edge()
    assert lates() == {c: 0 for c in CHANNELS}

    async def single(channel: str, line: int) -> None:
        """One in-window request on one channel: hit combinationally before
        E1, captured at E1, no response after E1, answered after E2 with the
        row, late low again after E3; no other channel answers."""
        await FallingEdge(dut.clk)
        drive(channel, True, line)
        await ReadOnly()
        assert int(getattr(dut, f"{channel}_hit").value) == 1, f"{channel}: in-window request did not hit"
        await edge()  # E1: slot captured
        await FallingEdge(dut.clk)
        drive(channel, False)
        await ReadOnly()
        assert lates() == {c: 0 for c in CHANNELS}, f"{channel}: response already after E1"
        await edge()  # E2: owner_Q2H and line_Q2H registered
        observed = lates()
        assert observed == {c: int(c == channel) for c in CHANNELS}, f"{channel}: wrong late set {observed}"
        expect_row(channel, line)
        await edge()  # E3
        assert lates() == {c: 0 for c in CHANNELS}, f"{channel}: late is not a one-cycle pulse"

    # 1. Single requests: the first row (fetch), the last row (data), and three
    #    nonconsecutive rows spread over the channels; every channel answers at
    #    least once. Both endpoints are also read through fetch in the native
    #    plusarg fixture; per-channel endpoint symmetry is not claimed here.
    await single("fetch", BASE_LINE)
    await single("data", BASE_LINE + DEPTH - 1)
    await single("fill", BASE_LINE + 0x37)
    await single("fetch", BASE_LINE + 0x80)
    await single("data", BASE_LINE + 1)
    await single("fill", BASE_LINE + DEPTH - 2)

    # 2. Out-of-window addresses never hit and never answer (below and above).
    for channel, line in (("fetch", BASE_LINE - 1), ("data", BASE_LINE + DEPTH), ("fill", 0)):
        await FallingEdge(dut.clk)
        drive(channel, True, line)
        await ReadOnly()
        assert int(getattr(dut, f"{channel}_hit").value) == 0, f"{channel}: out-of-window request hit"
        await edge()
        await FallingEdge(dut.clk)
        drive(channel, False)
        for _ in range(3):
            await edge()
            assert lates() == {c: 0 for c in CHANNELS}, f"{channel}: response to an out-of-window request"

    # 3. Three simultaneous hits: served data, then fill, then fetch, one per
    #    cycle, each with its own row.
    lines = {"fetch": BASE_LINE + 0x10, "data": BASE_LINE + 0x20, "fill": BASE_LINE + 0x30}
    await FallingEdge(dut.clk)
    for c in CHANNELS:
        drive(c, True, lines[c])
    await ReadOnly()
    assert all(int(getattr(dut, f"{c}_hit").value) == 1 for c in CHANNELS)
    await edge()  # all three slots captured
    await FallingEdge(dut.clk)
    for c in CHANNELS:
        drive(c, False)
    await ReadOnly()
    assert lates() == {c: 0 for c in CHANNELS}
    for served in ("data", "fill", "fetch"):
        await edge()
        assert lates() == {c: int(c == served) for c in CHANNELS}, f"priority order broken at {served}: {lates()}"
        expect_row(served, lines[served])
    await edge()
    assert lates() == {c: 0 for c in CHANNELS}

    # 4. Reset flush: capture a fetch request, assert reset before it is
    #    served; no late pulse appears, and the row reads back afterwards.
    await FallingEdge(dut.clk)
    drive("fetch", True, BASE_LINE + 0x40)
    await edge()
    await FallingEdge(dut.clk)
    drive("fetch", False)
    dut.rst.value = 1
    for _ in range(3):
        await edge()
        assert lates() == {c: 0 for c in CHANNELS}, "response produced across reset"
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    await edge()
    assert lates() == {c: 0 for c in CHANNELS}, "stale response after reset release"
    await single("fetch", BASE_LINE + 0x40)
    cocotb.log.info("cached_boot_rom cycles=%d", cycles)
