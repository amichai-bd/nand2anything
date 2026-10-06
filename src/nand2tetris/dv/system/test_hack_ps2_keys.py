import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge, Timer

from .ps2_stimulus import SCAN_BREAK, SCAN_EXTENDED, press, release, send_byte

CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 40

SCAN_A = 0x1C
SCAN_B = 0x32
SCAN_C = 0x21
SCAN_ONE = 0x16
SCAN_ZERO = 0x45
SCAN_SPACE = 0x29
SCAN_ENTER = 0x5A
SCAN_BACKSPACE = 0x66
SCAN_ESC = 0x76
SCAN_TAB = 0x0D
SCAN_F1 = 0x05
SCAN_SHIFT_LEFT = 0x12
SCAN_SHIFT_RIGHT = 0x59
SCAN_LEFT = 0x6B
SCAN_UP = 0x75
SCAN_RIGHT = 0x74
SCAN_DOWN = 0x72
SCAN_DELETE = 0x71
SCAN_BACKSLASH = 0x5D
SCAN_QUOTE = 0x52


@cocotb.test(timeout_time=5, timeout_unit="ms")
async def ps2_key_codes(dut) -> None:
    assert int(os.environ["DV_CLOCK_HZ"]) == CLOCK_HZ
    seed = int(os.environ["DV_SEED"])
    cocotb.log.info("Hack PS/2 key decoder seed=%d (directed)", seed)

    dut.rst_i.value = 1
    dut.ps2_clk_i.value = 1
    dut.ps2_data_i.value = 1
    dut.inject_valid_i.value = 0
    dut.inject_byte_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    await Timer(4 * CLOCK_PERIOD_NS, unit="ns")
    dut.rst_i.value = 0
    await Timer(4 * CLOCK_PERIOD_NS, unit="ns")

    def expect(code: int, what: str) -> None:
        observed = int(dut.key_code_o.value)
        assert observed == code, f"{what}: expected key code {code}, observed {observed}"

    expect(0, "idle after reset")

    await press(dut, SCAN_A)
    expect(ord("a"), "a make")
    await release(dut, SCAN_A)
    expect(0, "a break")

    # Shift changes the code of the held key; release matches the raw key.
    await press(dut, SCAN_SHIFT_LEFT)
    expect(0, "shift alone")
    await press(dut, SCAN_A)
    expect(ord("A"), "shift+a")
    await release(dut, SCAN_SHIFT_LEFT)
    expect(ord("a"), "a still held after shift release")
    await release(dut, SCAN_A)
    expect(0, "a break after shift release")

    await press(dut, SCAN_ONE)
    expect(ord("1"), "digit 1")
    await press(dut, SCAN_SHIFT_RIGHT)
    expect(ord("!"), "shifted digit 1")
    await release(dut, SCAN_SHIFT_RIGHT)
    await release(dut, SCAN_ONE)
    expect(0, "digit break")

    for scan, code, what in (
        (SCAN_ZERO, ord("0"), "digit 0"),
        (SCAN_SPACE, ord(" "), "space"),
        (SCAN_ENTER, 128, "enter"),
        (SCAN_BACKSPACE, 129, "backspace"),
        (SCAN_ESC, 140, "esc"),
        (SCAN_F1, 141, "F1"),
        (SCAN_BACKSLASH, ord("\\"), "backslash"),
        (SCAN_QUOTE, ord("'"), "quote"),
        (SCAN_TAB, 0, "unmapped key held"),
    ):
        await press(dut, scan)
        expect(code, what)
        await release(dut, scan)
        expect(0, f"{what} break")

    for scan, code, what in (
        (SCAN_LEFT, 130, "left"),
        (SCAN_UP, 131, "up"),
        (SCAN_RIGHT, 132, "right"),
        (SCAN_DOWN, 133, "down"),
        (SCAN_DELETE, 139, "delete"),
    ):
        await press(dut, scan, extended=True)
        expect(code, what)
        await release(dut, scan, extended=True)
        expect(0, f"{what} break")

    # The two codes the decoder spells numerically (Quartus rejects their string escapes).
    await press(dut, SCAN_SHIFT_LEFT)
    await press(dut, SCAN_QUOTE)
    expect(ord('"'), "shifted quote")
    await release(dut, SCAN_QUOTE)
    await release(dut, SCAN_SHIFT_LEFT)
    expect(0, "shifted quote break")

    # Extended prefix distinguishes keys that share a scan byte.
    await press(dut, SCAN_ENTER, extended=True)
    expect(128, "keypad enter")
    await release(dut, SCAN_ENTER, extended=True)
    expect(0, "keypad enter break")

    # Two keys: the last make is reported; releasing the other changes nothing.
    await press(dut, SCAN_A)
    await press(dut, SCAN_B)
    expect(ord("b"), "second key wins")
    await release(dut, SCAN_A)
    expect(ord("b"), "other key release ignored")
    await release(dut, SCAN_B)
    expect(0, "held key break")

    # Typematic repeat of the held key keeps the code.
    await press(dut, SCAN_C)
    await press(dut, SCAN_C)
    expect(ord("c"), "typematic repeat")
    await release(dut, SCAN_C)
    expect(0, "repeat break")

    # A frame with bad parity is ignored.
    await send_byte(dut, SCAN_A, parity_error=True)
    expect(0, "parity error ignored")

    # Injected scan codes (the JTAG keyboard endpoint's offers) decode exactly
    # like received frames: make, F0 break, E0 arrows, shift, and a mix with
    # physical frames. Each offer is one byte held for one clock while ready.
    async def inject(*scan_bytes: int) -> None:
        for value in scan_bytes:
            dut.inject_byte_i.value = value
            dut.inject_valid_i.value = 1
            await RisingEdge(dut.clk_i)
            assert int(dut.inject_ready_o.value) == 1, "idle decoder refused an offer"
            dut.inject_valid_i.value = 0
            await RisingEdge(dut.clk_i)

    assert int(dut.inject_ready_o.value) == 1, "ready while the PS/2 line is idle"
    await inject(SCAN_A)
    expect(ord("a"), "injected a make")
    await inject(SCAN_BREAK, SCAN_A)
    expect(0, "injected F0 break")
    for scan, code, what in (
        (SCAN_LEFT, 130, "left"),
        (SCAN_UP, 131, "up"),
        (SCAN_RIGHT, 132, "right"),
        (SCAN_DOWN, 133, "down"),
    ):
        await inject(SCAN_EXTENDED, scan)
        expect(code, f"injected {what}")
        await inject(SCAN_EXTENDED, SCAN_BREAK, scan)
        expect(0, f"injected {what} break")
    await inject(SCAN_SHIFT_LEFT, SCAN_ONE)
    expect(ord("!"), "injected shift+1")
    await inject(SCAN_BREAK, SCAN_ONE, SCAN_BREAK, SCAN_SHIFT_LEFT)
    expect(0, "injected shift and key break")
    # Sources share one decoder: a physical make released by an injected break.
    await press(dut, SCAN_B)
    expect(ord("b"), "physical b make")
    await inject(SCAN_BREAK, SCAN_B)
    expect(0, "injected break of a physical key")

    # A physical frame completing while a byte is offered refuses the offer in
    # exactly that cycle (ready low) and decodes the physical byte; the endpoint
    # would retry the refused byte, as the host protocol requires. The offered
    # byte is the same key, so its acceptance in neighbouring cycles is a
    # typematic repeat and the held key is unambiguous.
    bits = [0] + [(SCAN_C >> i) & 1 for i in range(8)] + [1 ^ (bin(SCAN_C).count("1") & 1), 1]
    for bit in bits[:-1]:
        dut.ps2_data_i.value = bit
        await Timer(1000, unit="ns")
        dut.ps2_clk_i.value = 0
        await Timer(1000, unit="ns")
        dut.ps2_clk_i.value = 1
    dut.ps2_data_i.value = 1
    dut.inject_byte_i.value = SCAN_C
    dut.inject_valid_i.value = 1
    await Timer(1000, unit="ns")
    dut.ps2_clk_i.value = 0          # the stop-bit falling edge completes the frame
    refused = False
    for _ in range(6):
        await RisingEdge(dut.clk_i)
        if not int(dut.inject_ready_o.value):
            refused = True
    dut.inject_valid_i.value = 0
    dut.ps2_clk_i.value = 1
    await Timer(1000, unit="ns")
    assert refused, "a completing physical frame must refuse the coincident offer"
    expect(ord("c"), "physical frame wins the collision cycle")
    await release(dut, SCAN_C)
    expect(0, "collision key break")
