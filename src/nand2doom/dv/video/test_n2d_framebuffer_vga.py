import os
import zlib

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge


CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 40
H_VISIBLE = 640
H_TOTAL = 800
V_VISIBLE = 480
V_TOTAL = 525
FRAME_CYCLES = H_TOTAL * V_TOTAL
ACTIVE_PIXEL_COUNT = 320 * 200
KNOWN_FRAME_CRC32 = 0xC3AEAAEF


def _drive_idle(dut) -> None:
    dut.framebuffer_request_valid_i.value = 0
    dut.framebuffer_request_write_i.value = 0
    dut.framebuffer_request_address_i.value = 0
    dut.framebuffer_request_write_data_i.value = 0
    dut.framebuffer_request_write_strobe_i.value = 0
    dut.palette_request_valid_i.value = 0
    dut.palette_request_write_i.value = 0
    dut.palette_request_index_i.value = 0
    dut.palette_request_write_data_i.value = 0
    dut.palette_request_write_strobe_i.value = 0
    dut.palette_commit_i.value = 0


async def _start(dut) -> None:
    assert int(os.environ["DV_CLOCK_HZ"]) == CLOCK_HZ
    _drive_idle(dut)
    dut.reset_i.value = 1
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    for _ in range(2):
        await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0


async def _framebuffer_request(
    dut, *, address: int, write_data: int = 0, write_strobe: int = 0
) -> int:
    dut.framebuffer_request_valid_i.value = 1
    dut.framebuffer_request_write_i.value = int(write_strobe != 0)
    dut.framebuffer_request_address_i.value = address
    dut.framebuffer_request_write_data_i.value = write_data
    dut.framebuffer_request_write_strobe_i.value = write_strobe
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    assert int(dut.framebuffer_request_ready_o.value) == 1
    assert int(dut.framebuffer_response_valid_o.value) == 1
    result = int(dut.framebuffer_response_read_data_o.value)
    await FallingEdge(dut.clk_i)
    dut.framebuffer_request_valid_i.value = 0
    dut.framebuffer_request_write_i.value = 0
    dut.framebuffer_request_write_strobe_i.value = 0
    return result


async def _palette_request(
    dut, *, index: int, write_data: int = 0, write_strobe: int = 0
) -> int:
    dut.palette_request_valid_i.value = 1
    dut.palette_request_write_i.value = int(write_strobe != 0)
    dut.palette_request_index_i.value = index
    dut.palette_request_write_data_i.value = write_data
    dut.palette_request_write_strobe_i.value = write_strobe
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    assert int(dut.palette_request_ready_o.value) == 1
    assert int(dut.palette_response_valid_o.value) == 1
    result = int(dut.palette_response_read_data_o.value)
    await FallingEdge(dut.clk_i)
    dut.palette_request_valid_i.value = 0
    dut.palette_request_write_i.value = 0
    dut.palette_request_write_strobe_i.value = 0
    return result


def _index_for_source(source_x: int, source_y: int) -> int:
    return ((source_x * 3) + (source_y * 5)) & 0xFF


def _palette_rgb(index: int) -> int:
    red = (index >> 4) & 0xF
    green = index & 0xF
    blue = red ^ green
    return (red << 8) | (green << 4) | blue


def _expected_rgb(x: int, y: int) -> int:
    if x >= H_VISIBLE or not 40 <= y < 440:
        return 0
    return _palette_rgb(_index_for_source(x // 2, (y - 40) // 2))


@cocotb.test(timeout_time=200, timeout_unit="us")
async def framebuffer_cpu_palette_contract(dut) -> None:
    seed = int(os.environ["DV_SEED"])
    maximum = int(os.environ["DV_MAX_CYCLES"])
    assert maximum >= 32
    cocotb.log.info(
        "n2d framebuffer focused seed=%d max_cycles=%d", seed, maximum
    )
    await _start(dut)

    await FallingEdge(dut.clk_i)
    assert int(dut.active_palette_bank_o.value) == 0
    assert int(dut.palette_commit_pending_o.value) == 0
    assert int(dut.vga_red_o.value) == 0
    assert int(dut.vga_green_o.value) == 0
    assert int(dut.vga_blue_o.value) == 0

    await _framebuffer_request(
        dut, address=0, write_data=0x44332211, write_strobe=0xF
    )
    assert await _framebuffer_request(dut, address=0) == 0x44332211

    await _framebuffer_request(
        dut, address=0, write_data=0x0000AA00, write_strobe=0x2
    )
    assert await _framebuffer_request(dut, address=0) == 0x4433AA11

    await _framebuffer_request(dut, address=4, write_data=0, write_strobe=0xF)
    lane_word = 0
    for lane, value in enumerate((0x12, 0x34, 0x56, 0x78)):
        lane_word |= value << (lane * 8)
        await _framebuffer_request(
            dut,
            address=4,
            write_data=value << (lane * 8),
            write_strobe=1 << lane,
        )
        assert await _framebuffer_request(dut, address=4) == lane_word

    await _framebuffer_request(
        dut, address=8, write_data=0x11223344, write_strobe=0xF
    )
    assert (
        await _framebuffer_request(
            dut, address=8, write_data=0xAABBCCDD, write_strobe=0xF
        )
        == 0x11223344
    )
    assert await _framebuffer_request(dut, address=8) == 0xAABBCCDD

    await _framebuffer_request(
        dut, address=63_996, write_data=0xA5C35A7E, write_strobe=0xF
    )
    assert await _framebuffer_request(dut, address=63_996) == 0xA5C35A7E

    await _framebuffer_request(
        dut, address=63_998, write_data=0xD4C3B2A1, write_strobe=0xF
    )
    assert await _framebuffer_request(dut, address=63_998) == 0x0000B2A1
    await _framebuffer_request(
        dut, address=64_000, write_data=0xFFFFFFFF, write_strobe=0xF
    )
    assert await _framebuffer_request(dut, address=64_000) == 0

    # Every rotation across the four physical banks, including word crossing.
    oracle = bytearray(range(16))
    for offset in range(0, 16, 4):
        await _framebuffer_request(dut, address=64 + offset,
                                   write_data=int.from_bytes(oracle[offset:offset + 4], "little"),
                                   write_strobe=15)
    for offset in range(4):
        old = int.from_bytes(oracle[offset:offset + 4], "little")
        assert await _framebuffer_request(dut, address=64 + offset,
                                          write_data=0xA1B2C3D4, write_strobe=5) == old
        oracle[offset] = 0xD4
        oracle[offset + 2] = 0xB2
        assert await _framebuffer_request(dut, address=64 + offset) == int.from_bytes(
            oracle[offset:offset + 4], "little")
    assert await _framebuffer_request(dut, address=0xFFFF,
                                      write_data=0xFFFFFFFF, write_strobe=15) == 0
    assert await _framebuffer_request(dut, address=0) == 0x4433AA11

    await _palette_request(dut, index=5, write_data=0xFFFFFABC, write_strobe=0xF)
    assert await _palette_request(dut, index=5) == 0xABC
    await _palette_request(dut, index=6, write_data=0x05A, write_strobe=0x1)
    assert await _palette_request(dut, index=6) == 0x05A
    await _palette_request(dut, index=6, write_data=0xC00, write_strobe=0x2)
    assert await _palette_request(dut, index=6) == 0xC5A
    await FallingEdge(dut.clk_i)
    dut.palette_commit_i.value = 1
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    assert int(dut.active_palette_bank_o.value) == 0
    assert int(dut.palette_commit_pending_o.value) == 1
    await FallingEdge(dut.clk_i)
    dut.palette_commit_i.value = 0


async def _write_known_frame(dut) -> None:
    for address in range(0, ACTIVE_PIXEL_COUNT, 4):
        values = []
        for lane in range(4):
            linear = address + lane
            source_y, source_x = divmod(linear, 320)
            values.append(_index_for_source(source_x, source_y))
        word = sum(value << (8 * lane) for lane, value in enumerate(values))
        await _framebuffer_request(
            dut, address=address, write_data=word, write_strobe=0xF
        )

    # Corrupt full words, then restore with unaligned individual byte strobes.
    # The subsequent complete-frame oracle proves the scan copy sees those
    # partial writes; software read-first responses prove the other copy.
    for address in (317, 4093, 32765, 63997):
        await _framebuffer_request(dut, address=address, write_data=0xFFFFFFFF,
                                   write_strobe=15)
        current = bytearray(255 if address + lane < ACTIVE_PIXEL_COUNT else 0
                            for lane in range(4))
        for lane in range(4):
            y, x = divmod(address + lane, 320)
            value = _index_for_source(x, y) if address + lane < ACTIVE_PIXEL_COUNT else 0
            assert await _framebuffer_request(dut, address=address,
                                              write_data=value << (8 * lane),
                                              write_strobe=1 << lane) == int.from_bytes(current, "little")
            current[lane] = value
        assert await _framebuffer_request(dut, address=address) == int.from_bytes(current, "little")

    for index in range(256):
        await _palette_request(
            dut, index=index, write_data=_palette_rgb(index), write_strobe=0x3
        )


async def _wait_for_asserted(signal, clk, *, limit: int, name: str) -> None:
    for _ in range(limit):
        await RisingEdge(clk)
        await ReadOnly()
        if int(signal.value):
            return
    raise AssertionError(f"timeout waiting for {name} after {limit} cycles")


@cocotb.test(timeout_time=50, timeout_unit="ms")
async def framebuffer_actual_frame_crc_contract(dut) -> None:
    seed = int(os.environ["DV_SEED"])
    maximum = int(os.environ["DV_MAX_CYCLES"])
    assert maximum >= (2 * FRAME_CYCLES) + 20_000
    cocotb.log.info(
        "n2d framebuffer frame seed=%d max_cycles=%d frame_cycles=%d expected_crc=%08x",
        seed,
        maximum,
        FRAME_CYCLES,
        KNOWN_FRAME_CRC32,
    )
    await _start(dut)
    await _write_known_frame(dut)

    await FallingEdge(dut.clk_i)
    dut.palette_commit_i.value = 1
    await RisingEdge(dut.clk_i)
    await FallingEdge(dut.clk_i)
    dut.palette_commit_i.value = 0
    assert int(dut.palette_commit_pending_o.value) == 1

    await _wait_for_asserted(
        dut.active_palette_bank_o,
        dut.clk_i,
        limit=FRAME_CYCLES,
        name="palette bank swap",
    )
    assert int(dut.palette_commit_pending_o.value) == 0
    # Bank zero now drives scanout. Bank one is newly inactive and remains
    # independently black until software changes it.
    await FallingEdge(dut.clk_i)
    assert await _palette_request(dut, index=17) == 0
    await _palette_request(dut, index=17, write_data=0x123, write_strobe=0x3)
    assert await _palette_request(dut, index=17) == 0x123
    await _wait_for_asserted(
        dut.frame_start_o,
        dut.clk_i,
        limit=FRAME_CYCLES,
        name="aligned frame start",
    )

    crc = 0
    starts = 0
    ends = 0
    for cycle in range(FRAME_CYCLES):
        x = cycle % H_TOTAL
        y = cycle // H_TOTAL
        observed_x = int(dut.pixel_x_o.value)
        observed_y = int(dut.pixel_y_o.value)
        assert (observed_x, observed_y) == (x, y), (
            f"cycle={cycle} coordinate expected={(x, y)} "
            f"observed={(observed_x, observed_y)}"
        )

        expected_visible = int(x < H_VISIBLE and y < V_VISIBLE)
        expected_hsync = int(not (656 <= x < 752))
        expected_vsync = int(not (490 <= y < 492))
        assert int(dut.visible_o.value) == expected_visible
        assert int(dut.vga_hsync_o.value) == expected_hsync
        assert int(dut.vga_vsync_o.value) == expected_vsync

        observed_rgb = (
            (int(dut.vga_red_o.value) << 8)
            | (int(dut.vga_green_o.value) << 4)
            | int(dut.vga_blue_o.value)
        )
        expected_rgb = _expected_rgb(x, y)
        assert observed_rgb == expected_rgb, (
            f"cycle={cycle} coordinate={(x, y)} "
            f"expected_rgb=0x{expected_rgb:03x} observed_rgb=0x{observed_rgb:03x}"
        )
        crc = zlib.crc32(observed_rgb.to_bytes(2, "big"), crc)

        starts += int(dut.frame_start_o.value)
        ends += int(dut.frame_end_o.value)
        if cycle + 1 < FRAME_CYCLES:
            await RisingEdge(dut.clk_i)
            await ReadOnly()

    assert starts == 1
    assert ends == 1
    assert int(dut.frame_sequence_o.value) >= 2
    assert crc == KNOWN_FRAME_CRC32, (
        f"frame CRC mismatch expected=0x{KNOWN_FRAME_CRC32:08x} "
        f"observed=0x{crc:08x}"
    )

    await RisingEdge(dut.clk_i)
    await ReadOnly()
    assert int(dut.frame_start_o.value) == 1
    assert (int(dut.pixel_x_o.value), int(dut.pixel_y_o.value)) == (0, 0)

    # Public coordinates lag the RAM fetch by two cycles. Collide a write
    # with source byte 5's first fetch; the old byte must feed BOTH pixels.
    # Then the next vertically duplicated line must observe the new byte.
    for _ in range((40 * H_TOTAL) + 16):
        await FallingEdge(dut.clk_i)
        if (int(dut.pixel_x_o.value), int(dut.pixel_y_o.value)) == (8, 40):
            break
    else:
        raise AssertionError("timeout waiting for scan/write collision position")
    old_index = _index_for_source(5, 0)
    new_index = old_index ^ 0xFF
    old_word = await _framebuffer_request(dut, address=5, write_data=new_index, write_strobe=1)
    assert old_word & 0xFF == old_index, "CPU collision response must be read-first"
    observed = {}
    for _ in range(H_TOTAL + 4):
        await FallingEdge(dut.clk_i)
        position = (int(dut.pixel_x_o.value), int(dut.pixel_y_o.value))
        if position in ((10, 40), (11, 40), (10, 41), (11, 41)):
            observed[position] = ((int(dut.vga_red_o.value) << 8) |
                                  (int(dut.vga_green_o.value) << 4) |
                                  int(dut.vga_blue_o.value))
    assert observed == {(10, 40): _palette_rgb(old_index),
                        (11, 40): _palette_rgb(old_index),
                        (10, 41): _palette_rgb(new_index),
                        (11, 41): _palette_rgb(new_index)}, observed
    assert (await _framebuffer_request(dut, address=5)) & 0xFF == new_index
