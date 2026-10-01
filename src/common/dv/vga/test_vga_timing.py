import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge


EXPECTED_CLOCK_HZ = 25_000_000
H_VISIBLE = 4
H_FRONT_PORCH = 1
H_SYNC = 2
H_BACK_PORCH = 1
V_VISIBLE = 3
V_FRONT_PORCH = 1
V_SYNC = 1
V_BACK_PORCH = 1
H_TOTAL = H_VISIBLE + H_FRONT_PORCH + H_SYNC + H_BACK_PORCH
V_TOTAL = V_VISIBLE + V_FRONT_PORCH + V_SYNC + V_BACK_PORCH


def _expected(horizontal: int, vertical: int) -> dict[str, int]:
    return {
        "pixel_x_o": horizontal,
        "pixel_y_o": vertical,
        "visible_o": int(horizontal < H_VISIBLE and vertical < V_VISIBLE),
        "hsync_o": int(
            H_VISIBLE + H_FRONT_PORCH
            <= horizontal
            < H_VISIBLE + H_FRONT_PORCH + H_SYNC
        ),
        "vsync_o": int(
            not (
                V_VISIBLE + V_FRONT_PORCH
                <= vertical
                < V_VISIBLE + V_FRONT_PORCH + V_SYNC
            )
        ),
        "line_start_o": int(horizontal == 0),
        "line_end_o": int(horizontal == H_TOTAL - 1),
        "frame_start_o": int(horizontal == 0 and vertical == 0),
        "frame_end_o": int(
            horizontal == H_TOTAL - 1 and vertical == V_TOTAL - 1
        ),
    }


def _check(dut, *, cycle: int, horizontal: int, vertical: int) -> None:
    for signal_name, expected in _expected(horizontal, vertical).items():
        observed = int(getattr(dut, signal_name).value)
        assert observed == expected, (
            f"cycle={cycle} coordinate=({horizontal},{vertical}) "
            f"signal={signal_name} expected={expected} observed={observed}"
        )


@cocotb.test(timeout_time=20, timeout_unit="us")
async def vga_timing_full_frame_contract(dut) -> None:
    seed = int(os.environ["DV_SEED"])
    clock_hz = int(os.environ["DV_CLOCK_HZ"])
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    frame_cycles = H_TOTAL * V_TOTAL
    assert seed >= 0, f"seed must be non-negative: {seed}"
    assert clock_hz == EXPECTED_CLOCK_HZ, (
        f"clock contract mismatch: expected={EXPECTED_CLOCK_HZ} "
        f"observed={clock_hz}"
    )
    assert max_cycles >= frame_cycles + 1, (
        f"cycle budget too small: required={frame_cycles + 1} "
        f"observed={max_cycles}"
    )
    cocotb.log.info(
        "vga_timing seed=%d clock_hz=%d max_cycles=%d frame_cycles=%d",
        seed,
        clock_hz,
        max_cycles,
        frame_cycles,
    )

    dut.reset_i.value = 1
    cocotb.start_soon(
        Clock(dut.clk_i, 1_000_000_000 // clock_hz, unit="ns").start()
    )
    for _ in range(2):
        await RisingEdge(dut.clk_i)

    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0
    await ReadOnly()

    for cycle in range(frame_cycles):
        horizontal = cycle % H_TOTAL
        vertical = cycle // H_TOTAL
        _check(
            dut,
            cycle=cycle,
            horizontal=horizontal,
            vertical=vertical,
        )
        await RisingEdge(dut.clk_i)
        await ReadOnly()

    _check(dut, cycle=frame_cycles, horizontal=0, vertical=0)
