"""Hack ASIC chip smoke: hack_chip (pad ring and IHP SRAM backends over DV
models) running the system smoke ROM from an external program memory.

Everything is observed at the chip pins, as on a board: the program's RAM
and screen writes read back through the UART debug bridge (RAM and the
screen CPU copy are the write-through IHP 1P backend), bridge pokes and a
block read of the screen CPU copy, KBD, FRAME and the reserved I/O word, the
FRAME wait and KBD poll followed on the program-address pads, a PS/2 key
that makes the program print over UART and halt, and one complete VGA frame
whose white pixels (from the 2P scan replica) are exactly the written screen
words at their letterbox positions.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

from ..system import hack_smoke_program as program
from ..system.ps2_stimulus import press, release
from ..system.uart_capture import BIT_NS, UartCapture
from ..system.uart_stimulus import send_bytes
from ...tools.hack_uart import ACK_WRITE, encode_block, encode_peek, encode_poke

CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 40
FRAME_CYCLES = 800 * 525
FRAME_NS = FRAME_CYCLES * CLOCK_PERIOD_NS
POLL_NS = 100_000
RESPONSE_LIMIT_NS = 40 * BIT_NS
WORD_NS = 20 * BIT_NS
SCAN_A = 0x1C
RAM_SCRATCH = 100
BOX_LEFT = 64
BOX_TOP = 112


def frame_statistics(screen: dict[int, int]) -> dict[str, int]:
    """White-pixel statistics of one frame showing `screen` (others zero)."""
    pixels = []
    for word, value in screen.items():
        for bit in range(16):
            if (value >> bit) & 1:
                x = BOX_LEFT + 16 * (word % 32) + bit
                y = BOX_TOP + word // 32
                pixels.append((y, x))
    pixels.sort()
    return {
        "white_count": len(pixels),
        "first": (pixels[0][1], pixels[0][0]),
        "last": (pixels[-1][1], pixels[-1][0]),
        "x_sum": sum(x for _, x in pixels),
        "y_sum": sum(y for y, _ in pixels),
    }


@cocotb.test(timeout_time=200, timeout_unit="ms")
async def chip_smoke(dut) -> None:
    assert int(os.environ["DV_CLOCK_HZ"]) == CLOCK_HZ
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    seed = int(os.environ["DV_SEED"])
    assert max_cycles >= 4 * FRAME_CYCLES
    cocotb.log.info("Hack chip smoke seed=%d max_cycles=%d (directed)", seed, max_cycles)
    budget_ns = max_cycles * CLOCK_PERIOD_NS

    dut.rst_i.value = 1
    dut.ps2_clk_i.value = 1
    dut.ps2_data_i.value = 1
    dut.uart_rx_i.value = 1
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    await Timer(6 * CLOCK_PERIOD_NS, unit="ns")
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0
    capture = UartCapture(dut.uart_tx_o)

    async def wait_for_bytes(count: int, what: str, limit_ns: int = RESPONSE_LIMIT_NS) -> None:
        elapsed = 0
        while len(capture.bytes) < count:
            assert elapsed < limit_ns, f"{what}: no response, got {capture.bytes}"
            await Timer(BIT_NS, unit="ns")
            elapsed += BIT_NS

    async def peek(address: int) -> int:
        start = len(capture.bytes)
        await send_bytes(dut.uart_rx_i, encode_peek(address))
        await wait_for_bytes(start + 2, f"peek {address:#06x}")
        high, low = capture.bytes[start:start + 2]
        return (high << 8) | low

    async def poke(address: int, value: int) -> None:
        start = len(capture.bytes)
        await send_bytes(dut.uart_rx_i, encode_poke(address, value))
        await wait_for_bytes(start + 1, f"poke {address:#06x}")
        assert capture.bytes[start] == ACK_WRITE[0], capture.bytes[start:]

    async def read_block(address: int, count: int) -> list[int]:
        start = len(capture.bytes)
        await send_bytes(dut.uart_rx_i, encode_block(address, count))
        await wait_for_bytes(start + 2 * count, f"block {address:#06x} x{count}",
                             RESPONSE_LIMIT_NS + count * WORD_NS)
        await Timer(12 * BIT_NS, unit="ns")
        data = capture.bytes[start:]
        assert len(data) == 2 * count, f"block {address:#06x} x{count}: {data}"
        return [(data[i] << 8) | data[i + 1] for i in range(0, len(data), 2)]

    async def wait_until(condition, what: str) -> None:
        elapsed = 0
        while not condition():
            assert elapsed < budget_ns, f"{what}: not reached within the cycle budget"
            await Timer(POLL_NS, unit="ns")
            elapsed += POLL_NS

    def pc() -> int:
        return int(dut.pc_o.value)

    # While the program waits for its first frame: its RAM writes (A- and
    # M-sourced) read back from the write-through RAM through the bridge.
    assert await peek(program.RAM_SUM) == program.EXPECTED_RAM[program.RAM_SUM]
    assert await peek(program.RAM_SUM_PLUS) == program.EXPECTED_RAM[program.RAM_SUM_PLUS]
    for word, value in program.EXPECTED_SCREEN.items():
        assert await peek(program.SCREEN_BASE + word) == value, f"screen word {word}"

    # Bridge pokes land in RAM and in both screen copies; the CPU copy reads
    # back word by word and as a block.
    screen = dict(program.EXPECTED_SCREEN)
    await poke(RAM_SCRATCH, 0x1234)
    assert await peek(RAM_SCRATCH) == 0x1234
    for word, value in ((6, 0x0F0F), (7, 0xBEEF), (8, 0x8001)):
        await poke(program.SCREEN_BASE + word, value)
        screen[word] = value
    assert await peek(program.SCREEN_BASE + 7) == 0xBEEF
    assert await read_block(program.SCREEN_BASE + 6, 3) == [0x0F0F, 0xBEEF, 0x8001]
    assert await peek(program.KBD) == 0, "KBD with no key held"
    assert await peek(program.FRAME) == 0, "FRAME before the first frame"
    assert await peek(0x6003) == 0, "unmapped I/O word reads 0"

    # One complete VGA frame drawn after the last screen write: the scan
    # replica shows exactly the written words at their letterbox positions.
    frames_after_writes = int(dut.frames_o.value)
    await wait_until(lambda: int(dut.frames_o.value) >= frames_after_writes + 2, "two frames")
    expected = frame_statistics(screen)
    observed = {
        "white_count": int(dut.white_count_o.value),
        "first": (int(dut.first_white_x_o.value), int(dut.first_white_y_o.value)),
        "last": (int(dut.last_white_x_o.value), int(dut.last_white_y_o.value)),
        "x_sum": int(dut.white_x_sum_o.value),
        "y_sum": int(dut.white_y_sum_o.value),
    }
    assert observed == expected, f"VGA frame observed={observed} expected={expected}"

    # The program has passed its FRAME wait and polls KBD (seen on the
    # program-address pads); RAM holds the FRAME value it read.
    await wait_until(lambda: pc() in {program.key_wait_address() + o for o in range(4)},
                     "KBD poll")
    frame_seen = await peek(program.RAM_FRAME)
    frame_now = await peek(program.FRAME)
    assert 1 <= frame_seen <= frame_now, (frame_seen, frame_now)

    # A PS/2 'a' makes the program store the key, print "Hi" and halt.
    await press(dut, SCAN_A)
    await wait_until(lambda: pc() in {program.halt_address(), program.halt_address() + 1},
                     "halt loop")
    await Timer(12 * BIT_NS, unit="ns")
    assert capture.bytes[-len(program.PRINT_BYTES):] == list(program.PRINT_BYTES), capture.bytes
    assert capture.framing_errors == 0
    assert await peek(program.RAM_KEY) == ord("a")
    assert await peek(program.KBD) == ord("a"), "KBD while a held"
    assert await peek(program.UART_TX) == 0, "UART idle after prints"
    await release(dut, SCAN_A)
    assert await peek(program.KBD) == 0, "KBD after release"
    assert await peek(RAM_SCRATCH) == 0x1234
