import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 40
CLKS_PER_BIT = 217
TEST_BYTE = 0xA6
FRAME_BITS = [0] + [(TEST_BYTE >> bit_index) & 1 for bit_index in range(8)] + [1]


def _required_nonnegative_integer(name: str) -> int:
    value = int(os.environ[name])
    assert value >= 0, f"{name} must be non-negative, observed={value}"
    return value


@cocotb.test(timeout_time=150, timeout_unit="us")
async def uart_byte_loopback_smoke(dut) -> None:
    clock_hz = _required_nonnegative_integer("DV_CLOCK_HZ")
    max_cycles = _required_nonnegative_integer("DV_MAX_CYCLES")
    seed = _required_nonnegative_integer("DV_SEED")
    assert clock_hz == CLOCK_HZ, (
        f"clock contract mismatch expected={CLOCK_HZ} observed={clock_hz}"
    )

    cycles = 0

    async def clock_cycles(count: int) -> None:
        nonlocal cycles
        for _ in range(count):
            cycles += 1
            assert cycles <= max_cycles, (
                f"cycle bound exceeded cycle={cycles} maximum={max_cycles}"
            )
            await RisingEdge(dut.clk_i)
            await ReadOnly()
            await Timer(1, unit="ps")

    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    dut.reset_i.value = 1
    dut.tx_byte_valid_i.value = 0
    dut.tx_byte_i.value = 0
    await clock_cycles(2)

    assert int(dut.serial_o.value) == 1, "TX must idle high during reset"
    assert int(dut.tx_byte_ready_o.value) == 1, "TX must be ready after reset"
    assert int(dut.tx_busy_o.value) == 0, "TX busy must clear on reset"
    assert int(dut.rx_busy_o.value) == 0, "RX busy must clear on reset"
    assert int(dut.rx_byte_valid_o.value) == 0
    assert int(dut.rx_framing_error_o.value) == 0

    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0
    dut.tx_byte_i.value = TEST_BYTE
    dut.tx_byte_valid_i.value = 1
    await clock_cycles(1)
    dut.tx_byte_valid_i.value = 0

    assert int(dut.serial_o.value) == 0, "accepted byte must begin with start bit"
    assert int(dut.tx_byte_ready_o.value) == 0
    assert int(dut.tx_busy_o.value) == 1

    completions: list[tuple[int, int, int]] = []

    # The acceptance edge is frame cycle zero. Check every remaining cycle,
    # rather than only centers, so each start/data/stop bit is exactly 217
    # clocks and repeated adjacent bit values cannot hide a timing error.
    for frame_cycle in range(1, len(FRAME_BITS) * CLKS_PER_BIT):
        await clock_cycles(1)
        bit_index = frame_cycle // CLKS_PER_BIT
        expected = FRAME_BITS[bit_index]
        observed = int(dut.serial_o.value)
        assert observed == expected, (
            f"frame mismatch frame_cycle={frame_cycle} bit={bit_index} "
            f"expected={expected} observed={observed}"
        )
        assert int(dut.tx_busy_o.value) == 1, (
            f"TX busy dropped inside frame frame_cycle={frame_cycle}"
        )
        assert int(dut.tx_byte_ready_o.value) == 0, (
            f"TX ready asserted inside frame frame_cycle={frame_cycle}"
        )
        valid = int(dut.rx_byte_valid_o.value)
        error = int(dut.rx_framing_error_o.value)
        if valid or error:
            completions.append((valid, error, int(dut.rx_byte_o.value)))

    assert completions == [(1, 0, TEST_BYTE)], (
        "RX must emit exactly one valid completion and no framing error, "
        f"observed={completions}"
    )

    await clock_cycles(1)

    assert int(dut.serial_o.value) == 1
    assert int(dut.tx_byte_ready_o.value) == 1
    assert int(dut.tx_busy_o.value) == 0
    assert cycles <= max_cycles
    cocotb.log.info(
        "UART byte PHY passed byte=0x%02x seed=%d cycles=%d clks_per_bit=%d",
        TEST_BYTE,
        seed,
        cycles,
        CLKS_PER_BIT,
    )
