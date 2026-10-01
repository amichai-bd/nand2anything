import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge


def _required_integer(name: str) -> int:
    value = int(os.environ[name])
    assert value >= 0, f"{name} must be non-negative, observed={value}"
    return value


async def _exercise_public_ports(dut, expected_increment: int) -> None:
    clock_hz = _required_integer("DV_CLOCK_HZ")
    max_cycles = _required_integer("DV_MAX_CYCLES")
    seed = _required_integer("DV_SEED")
    assert clock_hz > 0, f"DV_CLOCK_HZ must be positive, observed={clock_hz}"
    assert max_cycles >= 6, f"cycle bound too small: required=6 observed={max_cycles}"

    period_ns = 1_000_000_000 / clock_hz
    cocotb.start_soon(Clock(dut.clk_i, period_ns, unit="ns").start())
    rng = random.Random(seed)
    cocotb.log.info("fixture seed=%d max_cycles=%d", seed, max_cycles)

    cycles = 0
    dut.rst_ni.value = 0
    dut.data_i.value = 0
    for _ in range(2):
        await RisingEdge(dut.clk_i)
        cycles += 1
    await ReadOnly()
    assert int(dut.data_o.value) == 0, (
        f"cycle={cycles} reset expected=0 observed={int(dut.data_o.value)}"
    )
    await FallingEdge(dut.clk_i)
    dut.rst_ni.value = 1

    for operation in range(4):
        stimulus = rng.randrange(256)
        dut.data_i.value = stimulus
        await RisingEdge(dut.clk_i)
        cycles += 1
        assert cycles <= max_cycles, (
            f"cycle bound exceeded: max_cycles={max_cycles} cycle={cycles}"
        )
        await ReadOnly()
        observed = int(dut.data_o.value)
        expected = (stimulus + expected_increment) & 0xFF
        assert observed == expected, (
            f"cycle={cycles} operation={operation} data_i=0x{stimulus:02x} "
            f"expected=0x{expected:02x} observed=0x{observed:02x}"
        )
        await FallingEdge(dut.clk_i)


@cocotb.test(timeout_time=2, timeout_unit="us")
async def fixture_pass(dut) -> None:
    await _exercise_public_ports(dut, expected_increment=1)


@cocotb.test(timeout_time=2, timeout_unit="us")
async def fixture_deliberate_mismatch(dut) -> None:
    await _exercise_public_ports(dut, expected_increment=2)
