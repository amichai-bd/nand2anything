"""UART debug bridge over the complete Hack computer running the smoke ROM.

The host side is driven at UART bit timing with Timer: peek and poke of RAM
and SCREEN, block reads of RAM, SCREEN and across the address wrap, a zero
block count, peeks of KBD and FRAME, a response interleaved with the
program's own prints, a poke of UART_TX, and checks that the program keeps
running (it reaches its key poll and halt loop with the expected RAM
contents and FRAME keeps advancing), truncated commands abandoned by the
idle limit, a system reset in the middle of a command, and after the
restart a block read interleaved with the prints.
"""
import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, Timer

from . import hack_smoke_program as program
from .ps2_stimulus import press, release
from .uart_capture import BIT_NS, UartCapture
from .uart_stimulus import send_bytes
from ...tools.hack_uart import ACK_WRITE, encode_block, encode_peek, encode_poke

CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 40
FRAME_CYCLES = 800 * 525
FRAME_NS = FRAME_CYCLES * CLOCK_PERIOD_NS
POLL_NS = 100_000
RESPONSE_LIMIT_NS = 40 * BIT_NS  # two response frames, a print byte in flight, slack
WORD_NS = 20 * BIT_NS            # two response frames of one block word
SCAN_A = 0x1C
RAM_SCRATCH = 100
IDLE_LIMIT_BITS = 32   # hack_uart_bridge default IDLE_LIMIT_BITS
RESYNC_GAP_BITS = 100  # host pause before a retry, well beyond the limit


@cocotb.test(timeout_time=120, timeout_unit="ms")
async def uart_bridge_peek_poke(dut) -> None:
    assert int(os.environ["DV_CLOCK_HZ"]) == CLOCK_HZ
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    seed = int(os.environ["DV_SEED"])
    assert max_cycles >= 3 * FRAME_CYCLES
    cocotb.log.info("Hack UART bridge seed=%d max_cycles=%d (directed)", seed, max_cycles)
    budget_ns = max_cycles * CLOCK_PERIOD_NS

    dut.rst_i.value = 1
    dut.ps2_clk_i.value = 1
    dut.ps2_data_i.value = 1
    dut.scan_inject_valid_i.value = 0
    dut.scan_inject_byte_i.value = 0
    dut.uart_rx_i.value = 1
    dut.dbg_stall_i.value = 0
    dut.dbg_write_i.value = 0
    dut.dbg_address_i.value = 0
    dut.dbg_write_data_i.value = 0
    dut.dbg_tx_valid_i.value = 0
    dut.dbg_tx_byte_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    await Timer(4 * CLOCK_PERIOD_NS, unit="ns")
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

    async def wait_for_pc(addresses: set[int], what: str) -> None:
        elapsed = 0
        while int(dut.pc_o.value) not in addresses:
            assert elapsed < budget_ns, f"{what}: pc={int(dut.pc_o.value)} after cycle budget"
            await Timer(POLL_NS, unit="ns")
            elapsed += POLL_NS

    # While the program waits for its first VGA frame: a stray byte is
    # ignored, then RAM written by the program reads back through the bridge.
    await send_bytes(dut.uart_rx_i, b"\x00")
    assert await peek(program.RAM_SUM) == program.EXPECTED_RAM[program.RAM_SUM]
    assert await peek(program.RAM_SUM_PLUS) == program.EXPECTED_RAM[program.RAM_SUM_PLUS]

    # Poke RAM and SCREEN, peek them back; KBD idle; FRAME still 0 (< 17 ms).
    await poke(RAM_SCRATCH, 0x1234)
    assert await peek(RAM_SCRATCH) == 0x1234
    await poke(program.SCREEN_BASE + 7, 0xBEEF)
    assert await peek(program.SCREEN_BASE + 7) == 0xBEEF
    assert await peek(program.KBD) == 0, "KBD with no key held"
    assert await peek(program.FRAME) == 0, "FRAME before the first frame"
    assert await peek(0x6003) == 0, "unmapped I/O word reads 0"

    # Block reads: consecutive RAM words, consecutive SCREEN words, one word,
    # a block wrapping from the top of the data space to RAM_SUM, and a zero
    # count that answers nothing (the next command still works).
    await poke(RAM_SCRATCH + 1, 0x5678)
    await poke(RAM_SCRATCH + 2, 0x9ABC)
    assert await read_block(RAM_SCRATCH, 3) == [0x1234, 0x5678, 0x9ABC]
    await poke(program.SCREEN_BASE + 6, 0x0F0F)
    await poke(program.SCREEN_BASE + 8, 0x8001)
    assert await read_block(program.SCREEN_BASE + 6, 3) == [0x0F0F, 0xBEEF, 0x8001]
    assert await read_block(program.RAM_SUM_PLUS, 1) == [program.EXPECTED_RAM[program.RAM_SUM_PLUS]]
    assert await read_block(0x7FFE, 3) == [0, 0, program.EXPECTED_RAM[program.RAM_SUM]]
    zero_start = len(capture.bytes)
    await send_bytes(dut.uart_rx_i, encode_block(RAM_SCRATCH, 1)[:3] + b"\x00\x00")
    await Timer(RESPONSE_LIMIT_NS, unit="ns")
    assert capture.bytes[zero_start:] == [], "no response to a zero count"
    assert await peek(RAM_SCRATCH) == 0x1234

    # The program passes its FRAME wait despite the stalls and polls KBD.
    await wait_for_pc({program.key_wait_address() + offset for offset in range(4)}, "KBD poll")
    frame_now = await peek(program.FRAME)
    frame_seen = await peek(program.RAM_FRAME)
    assert 1 <= frame_seen <= frame_now, (frame_seen, frame_now)

    # Interleave: the key press makes the program print 'H' then 'i' while a
    # peek is in flight. The response pair is contiguous and has priority;
    # the print bytes still arrive, in order, and none is lost.
    stream_start = len(capture.bytes)
    command = encode_peek(program.RAM_SUM)
    await send_bytes(dut.uart_rx_i, command[:2])
    await press(dut, SCAN_A)
    await send_bytes(dut.uart_rx_i, command[2:])
    await wait_for_pc({program.halt_address(), program.halt_address() + 1}, "halt loop")
    await wait_for_bytes(stream_start + 4, "interleaved prints and response")
    await Timer(12 * BIT_NS, unit="ns")
    stream = capture.bytes[stream_start:]
    expected_value = program.EXPECTED_RAM[program.RAM_SUM]
    response = [expected_value >> 8, expected_value & 0xFF]
    cocotb.log.info("interleaved TX stream: %s", stream)
    assert len(stream) == 4, stream
    position = next((i for i in range(3) if stream[i:i + 2] == response), None)
    assert position is not None, f"response {response} not contiguous in {stream}"
    prints = stream[:position] + stream[position + 2:]
    assert prints == list(program.PRINT_BYTES), stream

    # A poke of UART_TX goes through the same decode: 'K' first (bridge
    # priority), then the program-side register transmits the byte.
    start = len(capture.bytes)
    await poke(program.UART_TX, ord("A"))
    await wait_for_bytes(start + 2, "UART_TX poke")
    assert capture.bytes[start:] == [ACK_WRITE[0], ord("A")], capture.bytes[start:]

    # The program halted with the expected state; KBD follows the key.
    assert await peek(program.KBD) == ord("a"), "KBD while a held"
    assert await peek(program.RAM_KEY) == ord("a")
    await release(dut, SCAN_A)
    assert await peek(program.KBD) == 0, "KBD after release"
    assert await peek(program.RAM_SUM) == program.EXPECTED_RAM[program.RAM_SUM]
    assert await peek(RAM_SCRATCH) == 0x1234
    for word, value in program.EXPECTED_SCREEN.items():
        assert await peek(program.SCREEN_BASE + word) == value, word
    assert int(dut.pc_o.value) in (program.halt_address(), program.halt_address() + 1)

    # Scanout keeps running: FRAME advances by one more frame of clocks.
    frame_before = await peek(program.FRAME)
    await Timer(FRAME_NS, unit="ns")
    frame_after = await peek(program.FRAME)
    assert frame_after >= frame_before + 1, (frame_before, frame_after)

    # Truncated command, then a retry after an idle gap beyond the limit: the
    # partial poke is dropped, the retry's 'W' is a command (not the old
    # low byte), exactly one 'K' answers and only the retried word changes.
    await poke(0x00C8, 0x1111)
    await poke(0x00C9, 0x2222)
    retry_start = len(capture.bytes)
    await send_bytes(dut.uart_rx_i, encode_poke(0x00C8, 0x1234)[:4])
    await Timer(RESYNC_GAP_BITS * BIT_NS, unit="ns")
    assert capture.bytes[retry_start:] == [], "no response to a truncated poke"
    await send_bytes(dut.uart_rx_i, encode_poke(0x00C9, 0xABCD))
    await wait_for_bytes(retry_start + 1, "retried poke")
    await Timer(12 * BIT_NS, unit="ns")
    assert capture.bytes[retry_start:] == [ACK_WRITE[0]], capture.bytes[retry_start:]
    assert await peek(0x00C8) == 0x1111, "truncated poke must not land"
    assert await peek(0x00C9) == 0xABCD, "retried poke lands"
    # A block command truncated before its count is dropped the same way.
    block_start = len(capture.bytes)
    await send_bytes(dut.uart_rx_i, encode_block(0x00C8, 2)[:4])
    await Timer(RESYNC_GAP_BITS * BIT_NS, unit="ns")
    assert capture.bytes[block_start:] == [], "no response to a truncated block"
    assert await read_block(0x00C8, 2) == [0x1111, 0xABCD]
    # A gap shorter than the limit keeps a command alive.
    short_start = len(capture.bytes)
    await send_bytes(dut.uart_rx_i, encode_poke(0x00C8, 0x3333)[:2])
    await Timer((IDLE_LIMIT_BITS - 12) * BIT_NS, unit="ns")
    await send_bytes(dut.uart_rx_i, encode_poke(0x00C8, 0x3333)[2:])
    await wait_for_bytes(short_start + 1, "slow poke")
    assert capture.bytes[short_start:] == [ACK_WRITE[0]], capture.bytes[short_start:]
    assert await peek(0x00C8) == 0x3333

    # Reset during bridge traffic: a poke is cut after its data_hi byte by a
    # system reset. The partial command is dropped (its last byte is
    # ignored), no write lands, RAM contents survive, the program restarts
    # from PC 0 and the next command works.
    reset_start = len(capture.bytes)
    partial = encode_poke(RAM_SCRATCH, 0x5678)
    await send_bytes(dut.uart_rx_i, partial[:4])
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1
    await Timer(4 * CLOCK_PERIOD_NS, unit="ns")
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0
    assert int(dut.pc_o.value) == 0, "PC after reset"
    await send_bytes(dut.uart_rx_i, partial[4:])
    await Timer(12 * BIT_NS, unit="ns")
    assert capture.bytes[reset_start:] == [], capture.bytes[reset_start:]
    assert await peek(RAM_SCRATCH) == 0x1234, "no write from the cut poke"
    assert await peek(program.RAM_SUM) == program.EXPECTED_RAM[program.RAM_SUM]
    await wait_for_pc({program.key_wait_address() + offset for offset in range(4)}, "KBD poll after reset")
    assert await peek(program.FRAME) >= 1

    # Block read interleaved with the restarted program's prints: the key
    # press makes it print 'H' then 'i' while a four-word block is in
    # flight. The eight block bytes are consecutive (a pending print waits
    # for the whole block) and both prints still arrive, in order.
    await poke(0x00CA, 0x4444)
    await poke(0x00CB, 0x5555)
    block_words = [0x3333, 0xABCD, 0x4444, 0x5555]
    block_bytes = [b for word in block_words for b in (word >> 8, word & 0xFF)]
    stream_start = len(capture.bytes)
    command = encode_block(0x00C8, len(block_words))
    await send_bytes(dut.uart_rx_i, command[:4])
    await press(dut, SCAN_A)
    await send_bytes(dut.uart_rx_i, command[4:])
    await wait_for_pc({program.halt_address(), program.halt_address() + 1}, "halt loop after reset")
    await wait_for_bytes(stream_start + len(block_bytes) + 2, "interleaved prints and block",
                         RESPONSE_LIMIT_NS + len(block_words) * WORD_NS)
    await Timer(12 * BIT_NS, unit="ns")
    stream = capture.bytes[stream_start:]
    cocotb.log.info("interleaved TX stream with block: %s", stream)
    assert len(stream) == len(block_bytes) + 2, stream
    position = next((i for i in range(3) if stream[i:i + len(block_bytes)] == block_bytes), None)
    assert position is not None, f"block {block_bytes} not contiguous in {stream}"
    prints = stream[:position] + stream[position + len(block_bytes):]
    assert prints == list(program.PRINT_BYTES), stream
    await release(dut, SCAN_A)
    assert await peek(program.KBD) == 0, "KBD after the second release"
    assert capture.framing_errors == 0
    capture.stop()
