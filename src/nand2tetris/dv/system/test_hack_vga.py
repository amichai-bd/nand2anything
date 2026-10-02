import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 40
FRAME_CYCLES = 800 * 525
FRAME_NS = FRAME_CYCLES * CLOCK_PERIOD_NS

BOX_LEFT = 64
BOX_TOP = 112

# word -> value; expected white VGA pixels follow the Hack mapping.
PATTERN = {
    0: 0x0001,            # Hack (0, 0): bit 0 is the leftmost pixel
    31: 0x8000,           # Hack (511, 0): last word of row 0, bit 15
    8191: 0x8000,         # Hack (511, 255)
    32 * 100 + 5: 0x00F0,  # Hack (84..87, 100)
}


def expected_pixels() -> list[tuple[int, int]]:
    pixels = []
    for word, value in PATTERN.items():
        row, column = divmod(word, 32)
        for bit in range(16):
            if value >> bit & 1:
                pixels.append((BOX_LEFT + column * 16 + bit, BOX_TOP + row))
    return sorted(pixels, key=lambda p: (p[1], p[0]))


@cocotb.test(timeout_time=120, timeout_unit="ms")
async def vga_letterbox_and_sync(dut) -> None:
    assert int(os.environ["DV_CLOCK_HZ"]) == CLOCK_HZ
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    seed = int(os.environ["DV_SEED"])
    assert max_cycles >= 3 * FRAME_CYCLES + 64
    cocotb.log.info("Hack VGA seed=%d max_cycles=%d (directed)", seed, max_cycles)

    dut.rst_i.value = 1
    dut.screen_write_i.value = 0
    dut.screen_address_i.value = 0
    dut.screen_data_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    await Timer(4 * CLOCK_PERIOD_NS, unit="ns")
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0

    for word, value in PATTERN.items():
        await FallingEdge(dut.clk_i)
        dut.screen_write_i.value = 1
        dut.screen_address_i.value = word
        dut.screen_data_i.value = value
    await FallingEdge(dut.clk_i)
    dut.screen_write_i.value = 0

    # Three frame times: the published statistics then describe a complete
    # frame that started after the pattern was written.
    await Timer(3 * FRAME_NS, unit="ns")
    await RisingEdge(dut.clk_i)
    await ReadOnly()

    frames = int(dut.frame_o.value)
    assert frames in (2, 3), f"FRAME counter {frames} after three frame times"

    pixels = expected_pixels()
    observed = {
        "visible_count": int(dut.visible_count_o.value),
        "hsync_low_count": int(dut.hsync_low_count_o.value),
        "vsync_low_count": int(dut.vsync_low_count_o.value),
        "white_count": int(dut.white_count_o.value),
        "first_white": (int(dut.first_white_x_o.value), int(dut.first_white_y_o.value)),
        "last_white": (int(dut.last_white_x_o.value), int(dut.last_white_y_o.value)),
        "white_x_sum": int(dut.white_x_sum_o.value),
        "white_y_sum": int(dut.white_y_sum_o.value),
    }
    expected = {
        "visible_count": 640 * 480,
        "hsync_low_count": 525 * 96,
        "vsync_low_count": 2 * 800,
        "white_count": len(pixels),
        "first_white": pixels[0],
        "last_white": pixels[-1],
        "white_x_sum": sum(x for x, _ in pixels),
        "white_y_sum": sum(y for _, y in pixels),
    }
    assert observed == expected, f"expected={expected} observed={observed}"
