"""PS/2 device-side stimulus for cocotb tests: Timer-paced frames, no
per-system-clock loops. The device drives data while the clock is high and
the receiver samples on the falling edge."""
from cocotb.triggers import Timer

PS2_HALF_PERIOD_NS = 1000  # 2 us PS/2 clock, well inside the 200 us timeout
FRAME_GAP_NS = 400         # idle gap after the stop bit (synchronizer latency)

SCAN_BREAK = 0xF0
SCAN_EXTENDED = 0xE0


def frame_bits(value: int, *, parity_error: bool = False) -> list[int]:
    data = [(value >> index) & 1 for index in range(8)]
    parity = 1 ^ (sum(data) & 1)
    if parity_error:
        parity ^= 1
    return [0, *data, parity, 1]


async def send_byte(dut, value: int, *, parity_error: bool = False) -> None:
    for bit in frame_bits(value, parity_error=parity_error):
        dut.ps2_data_i.value = bit
        await Timer(PS2_HALF_PERIOD_NS, unit="ns")
        dut.ps2_clk_i.value = 0
        await Timer(PS2_HALF_PERIOD_NS, unit="ns")
        dut.ps2_clk_i.value = 1
    dut.ps2_data_i.value = 1
    await Timer(FRAME_GAP_NS, unit="ns")


async def press(dut, scan: int, *, extended: bool = False) -> None:
    if extended:
        await send_byte(dut, SCAN_EXTENDED)
    await send_byte(dut, scan)


async def release(dut, scan: int, *, extended: bool = False) -> None:
    if extended:
        await send_byte(dut, SCAN_EXTENDED)
    await send_byte(dut, SCAN_BREAK)
    await send_byte(dut, scan)
