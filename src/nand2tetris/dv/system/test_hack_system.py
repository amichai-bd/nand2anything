import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from . import hack_smoke_program as program
from .ps2_stimulus import press, release
from .uart_capture import BIT_NS, UartCapture

CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 40
FRAME_CYCLES = 800 * 525
POLL_NS = 100_000
SCAN_A = 0x1C


@cocotb.test(timeout_time=120, timeout_unit="ms")
async def system_smoke(dut) -> None:
    assert int(os.environ["DV_CLOCK_HZ"]) == CLOCK_HZ
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    seed = int(os.environ["DV_SEED"])
    assert max_cycles >= 2 * FRAME_CYCLES
    cocotb.log.info("Hack system smoke seed=%d max_cycles=%d (directed)", seed, max_cycles)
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

    async def wait_for_pc(addresses: set[int], what: str) -> None:
        elapsed = 0
        while int(dut.pc_o.value) not in addresses:
            assert elapsed < budget_ns, f"{what}: pc={int(dut.pc_o.value)} after cycle budget"
            await Timer(POLL_NS, unit="ns")
            elapsed += POLL_NS

    async def stall() -> None:
        await FallingEdge(dut.clk_i)
        dut.dbg_stall_i.value = 1
        for _ in range(4):
            await RisingEdge(dut.clk_i)
            await ReadOnly()
            if int(dut.dbg_stalled_o.value) == 1:
                return
        raise AssertionError("CPU did not report stalled")

    async def resume() -> None:
        await FallingEdge(dut.clk_i)
        dut.dbg_stall_i.value = 0

    async def peek(address: int) -> int:
        await FallingEdge(dut.clk_i)
        dut.dbg_address_i.value = address
        await RisingEdge(dut.clk_i)
        await ReadOnly()
        return int(dut.dbg_read_data_o.value)

    async def poke(address: int, value: int) -> None:
        await FallingEdge(dut.clk_i)
        dut.dbg_address_i.value = address
        dut.dbg_write_data_i.value = value
        dut.dbg_write_i.value = 1
        await RisingEdge(dut.clk_i)
        await FallingEdge(dut.clk_i)
        dut.dbg_write_i.value = 0

    # The program waits for the first VGA frame, then polls the keyboard.
    await wait_for_pc({program.key_wait_address() + offset for offset in range(4)}, "KBD poll")
    key_poll_cycle = int(dut.pc_o.value)
    await press(dut, SCAN_A)
    await wait_for_pc({program.halt_address(), program.halt_address() + 1}, "halt loop")
    # Let the last UART frame finish.
    await Timer(12 * BIT_NS, unit="ns")
    assert capture.bytes == list(program.PRINT_BYTES), (
        f"UART expected {list(program.PRINT_BYTES)} observed {capture.bytes}"
    )
    assert capture.framing_errors == 0

    await stall()
    observed_ram = {address: await peek(address) for address in program.EXPECTED_RAM}
    assert observed_ram == program.EXPECTED_RAM, observed_ram
    observed_screen = {
        word: await peek(program.SCREEN_BASE + word) for word in program.EXPECTED_SCREEN
    }
    assert observed_screen == program.EXPECTED_SCREEN, observed_screen
    frame_seen = await peek(program.RAM_FRAME)
    frame_now = await peek(program.FRAME)
    assert 1 <= frame_seen <= frame_now, (frame_seen, frame_now)
    assert await peek(program.RAM_KEY) == ord("a")
    assert await peek(program.KBD) == ord("a"), "KBD while a held"
    assert await peek(program.UART_TX) == 0, "UART idle after prints"
    assert await peek(0x6003) == 0, "unmapped I/O word reads 0"

    # Debug writes land through the same decode, in RAM and screen.
    await poke(5, 0x1234)
    await poke(program.SCREEN_BASE + 7, 0xBEEF)
    assert await peek(5) == 0x1234
    assert await peek(program.SCREEN_BASE + 7) == 0xBEEF
    halt_pc = int(dut.pc_o.value)
    assert halt_pc in (program.halt_address(), program.halt_address() + 1)
    await resume()

    await release(dut, SCAN_A)
    await stall()
    assert await peek(program.KBD) == 0, "KBD after release"
    assert int(dut.pc_o.value) in (program.halt_address(), program.halt_address() + 1)

    # Reset suppresses debug writes too: with stall held through reset, writes
    # attempted during reset must not land, and the words written earlier
    # must survive the reset.
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 1
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    assert int(dut.dbg_stalled_o.value) == 1, "stall is honoured during reset"
    await poke(5, 0xBEEF)
    await poke(program.SCREEN_BASE + 7, 0xABCD)
    await poke(program.RAM_SUM, 0x0F0F)
    await FallingEdge(dut.clk_i)
    dut.rst_i.value = 0
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    assert int(dut.pc_o.value) == 0, "reset restarts the CPU at PC 0"
    assert int(dut.dbg_stalled_o.value) == 1
    preserved = {
        5: await peek(5),
        program.SCREEN_BASE + 7: await peek(program.SCREEN_BASE + 7),
        program.RAM_SUM: await peek(program.RAM_SUM),
    }
    assert preserved == {5: 0x1234, program.SCREEN_BASE + 7: 0xBEEF,
                         program.RAM_SUM: program.EXPECTED_RAM[program.RAM_SUM]}, (
        f"memory changed by debug writes during reset: {preserved}"
    )
    assert await peek(program.FRAME) == 0, "FRAME cleared by reset"
    # Debug writes work again after reset, while still stalled.
    await poke(5, 0x5A5A)
    assert await peek(5) == 0x5A5A
    await resume()
    cocotb.log.info("smoke: key polled at pc=%d, FRAME at read=%d, now=%d",
                    key_poll_cycle, frame_seen, frame_now)
    capture.stop()
