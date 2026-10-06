"""Tetris booting on the simulated Hack computer: PS/2 keys in, VGA frames
out. The fixture records selected frames to PBM files; the test converts
them to PNG under workdir/ and checks the piece from the VGA pixels."""
import os
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from .ps2_stimulus import press, release
from .uart_capture import BIT_NS, UartCapture
from ...tools.hack_emu import png_1bit_bytes

CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 40
FRAME_CYCLES = 800 * 525
FRAME_NS = FRAME_CYCLES * CLOCK_PERIOD_NS
VGA_WIDTH, VGA_HEIGHT = 640, 480

# Hack screen window inside the VGA raster and the Tetris board geometry
# (wiki/tools/n2t-sw/SPEC.md "Tetris").
BOX_LEFT, BOX_TOP = 64, 112
HACK_WIDTH, HACK_HEIGHT = 512, 256
BOARD_X, BOARD_Y, CELL_W, CELL_H = 176, 8, 16, 12
ROWS, COLS = 20, 10
SEED_WORD, GRAVITY_WORD = 0x3FF0, 0x3FF1
SEED = 15                   # first piece: the I, horizontal at columns 3..6
SPAWN_CELLS = {(0, 3), (0, 4), (0, 5), (0, 6)}
SCAN_LEFT, SCAN_RIGHT = 0x6B, 0x74
TITLE = [ord(c) for c in "TETRIS\n"]


def read_pbm(path: Path) -> list[str]:
    """Rows of '0'/'1' (PBM: 1 = black) from a plain P1 file."""
    tokens = path.read_text().split()
    assert tokens[0] == "P1" and tokens[1:3] == [str(VGA_WIDTH), str(VGA_HEIGHT)], tokens[:3]
    bits = "".join(tokens[3:])
    assert len(bits) == VGA_WIDTH * VGA_HEIGHT, f"{path}: {len(bits)} pixels"
    return [bits[y * VGA_WIDTH:(y + 1) * VGA_WIDTH] for y in range(VGA_HEIGHT)]


def white_pixels(rows: list[str]) -> set[tuple[int, int]]:
    return {(x, y) for y, row in enumerate(rows) for x, bit in enumerate(row) if bit == "0"}


def cells(rows: list[str]) -> set[tuple[int, int]]:
    """Board cells whose centre pixel is white in the VGA frame."""
    return {(r, c) for r in range(ROWS) for c in range(COLS)
            if rows[BOX_TOP + BOARD_Y + r * CELL_H + CELL_H // 2]
                   [BOX_LEFT + BOARD_X + c * CELL_W + CELL_W // 2] == "0"}


def write_png(rows: list[str], path: Path) -> None:
    packed = []
    for row in rows:
        bits = "".join("1" if bit == "0" else "0" for bit in row)   # PNG: 1 = white
        packed.append(int(bits, 2).to_bytes(VGA_WIDTH // 8, "big"))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png_1bit_bytes(VGA_WIDTH, VGA_HEIGHT, packed))


@cocotb.test(timeout_time=2_000, timeout_unit="ms")
async def tetris_plays(dut) -> None:
    assert int(os.environ["DV_CLOCK_HZ"]) == CLOCK_HZ
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    seed = int(os.environ["DV_SEED"])
    assert max_cycles >= 30 * FRAME_CYCLES
    cocotb.log.info("Hack Tetris seed=%d max_cycles=%d (directed; game seed %d)", seed, max_cycles, SEED)
    budget_ns = max_cycles * CLOCK_PERIOD_NS
    png_dir = Path(os.environ.get("COCOTB_RESULTS_RELATIVE_TO", ".")) / "png"
    spent_ns = 0

    dut.rst_i.value = 1
    dut.ps2_clk_i.value = 1
    dut.ps2_data_i.value = 1
    dut.dbg_stall_i.value = 0
    dut.dbg_write_i.value = 0
    dut.dbg_address_i.value = 0
    dut.dbg_write_data_i.value = 0
    dut.dbg_tx_valid_i.value = 0
    dut.dbg_tx_byte_i.value = 0
    dut.capture_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    await Timer(4 * CLOCK_PERIOD_NS, unit="ns")
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0
    uart = UartCapture(dut.uart_tx_o)

    async def wait_ns(duration: int) -> None:
        nonlocal spent_ns
        spent_ns += duration
        assert spent_ns < budget_ns, "cycle budget exhausted"
        await Timer(duration, unit="ns")

    async def poke(address: int, value: int) -> None:
        """Stall the CPU, write one data word through the debug port, resume."""
        await FallingEdge(dut.clk_i)
        dut.dbg_stall_i.value = 1
        for _ in range(4):
            await RisingEdge(dut.clk_i)
            await ReadOnly()
            if int(dut.dbg_stalled_o.value) == 1:
                break
        else:
            raise AssertionError("CPU did not report stalled")
        await FallingEdge(dut.clk_i)
        dut.dbg_address_i.value = address
        dut.dbg_write_data_i.value = value
        dut.dbg_write_i.value = 1
        await RisingEdge(dut.clk_i)
        await FallingEdge(dut.clk_i)
        dut.dbg_write_i.value = 0
        dut.dbg_stall_i.value = 0

    async def capture(name: str) -> list[str]:
        """Record the next complete frame and return its rows; PNG under workdir."""
        index = int(dut.capture_count_o.value)
        await FallingEdge(dut.clk_i)
        dut.capture_i.value = 1
        await FallingEdge(dut.clk_i)
        dut.capture_i.value = 0
        await RisingEdge(dut.capture_done_o)
        nonlocal spent_ns
        spent_ns += 2 * FRAME_NS
        rows = read_pbm(Path(f"hack_frame_{index}.pbm"))
        write_png(rows, png_dir / f"{name}.png")
        inside = {(x, y) for x, y in white_pixels(rows)
                  if BOX_LEFT <= x < BOX_LEFT + HACK_WIDTH and BOX_TOP <= y < BOX_TOP + HACK_HEIGHT}
        assert inside == white_pixels(rows), f"{name}: white pixels outside the Hack window"
        assert (BOX_LEFT + 175, BOX_TOP + 100) in inside and (BOX_LEFT + 336, BOX_TOP + 100) in inside, \
            f"{name}: board border missing"
        cocotb.log.info("frame %s: %d white pixels, cells %s", name, len(inside), sorted(cells(rows)))
        return rows

    async def tap(scan: int) -> None:
        """Press and release an arrow key. Capture returns at the vsync just
        before a frame boundary, which is when the game steps, so one frame
        of make contains that step and one frame of break contains the
        release. A second idle frame on each edge only repeated the same
        sample."""
        await press(dut, scan, extended=True)
        await wait_ns(FRAME_NS)
        await release(dut, scan, extended=True)
        await wait_ns(FRAME_NS)

    # The game reads the seed when it starts and the gravity period at every
    # drop; 100 frames parks gravity while frames are compared.
    await poke(SEED_WORD, SEED)
    await poke(GRAVITY_WORD, 100)

    while uart.bytes[:len(TITLE)] != TITLE:
        assert spent_ns < 10 * FRAME_NS, f"no title after boot budget: {uart.bytes}"
        await wait_ns(FRAME_NS // 4)
    assert uart.framing_errors == 0
    # The title goes out before newGame finishes drawing. Spawn capture
    # records the next full frame after the following vsync, which is the
    # same post-title wait an extra idle frame used to add.

    spawn = await capture("spawn")
    assert cells(spawn) == SPAWN_CELLS, f"spawn cells {sorted(cells(spawn))}"

    # Period 1 drops on the second step after the word is seen (the first
    # step only shortens the countdown). Three frames cover that step plus
    # a frame of phase slack. Six frames at period 2 dropped the same I
    # three rows; the check is only that it is lower and still in columns
    # 3-6.
    await poke(GRAVITY_WORD, 1)
    await wait_ns(3 * FRAME_NS)
    await poke(GRAVITY_WORD, 100)
    fell = await capture("fell")
    rows_before = {r for r, _ in cells(spawn)}
    rows_after = {r for r, _ in cells(fell)}
    assert {c for _, c in cells(fell)} == {3, 4, 5, 6} and len(rows_after) == 1, cells(fell)
    assert min(rows_after) > max(rows_before), f"piece did not fall: {rows_before} -> {rows_after}"

    await tap(SCAN_LEFT)
    left = await capture("left")
    assert {c for _, c in cells(left)} == {2, 3, 4, 5}, f"left: {sorted(cells(left))}"

    await tap(SCAN_RIGHT)
    right = await capture("right")
    assert {c for _, c in cells(right)} == {3, 4, 5, 6}, f"right: {sorted(cells(right))}"
    assert {r for r, _ in cells(right)} == {r for r, _ in cells(left)}, "gravity parked between moves"

    await Timer(12 * BIT_NS, unit="ns")
    assert uart.bytes == TITLE, f"UART after play: {uart.bytes}"
    assert uart.framing_errors == 0
    cocotb.log.info("Tetris on RTL: spawn %s, fell to rows %s, PNGs in %s",
                    sorted(cells(spawn)), sorted(rows_after), png_dir)
    uart.stop()
