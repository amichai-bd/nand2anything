import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 1_000_000_000 // CLOCK_HZ
STAGES = 2


def _cycle_budget() -> int:
    value = int(os.environ["DV_MAX_CYCLES"])
    assert value >= 8, f"cycle budget too small: required=8 observed={value}"
    return value


async def _sample_after_rising(dut) -> int:
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    return int(dut.reset_o.value)


@cocotb.test(timeout_time=2, timeout_unit="us")
async def reset_sync_contract(dut) -> None:
    max_cycles = _cycle_budget()
    seed = int(os.environ["DV_SEED"])
    cocotb.log.info("reset_sync seed=%d max_cycles=%d", seed, max_cycles)
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())

    dut.async_reset_i.value = 1
    await Timer(1, unit="ns")
    assert int(dut.reset_o.value) == 1, "asynchronous assertion did not propagate"

    await FallingEdge(dut.clk_i)
    dut.async_reset_i.value = 0
    for release_edge in range(1, STAGES + 1):
        observed = await _sample_after_rising(dut)
        expected = int(release_edge < STAGES)
        assert observed == expected, (
            f"release_edge={release_edge} expected={expected} observed={observed}"
        )

    await FallingEdge(dut.clk_i)
    await Timer(7, unit="ns")
    dut.async_reset_i.value = 1
    await Timer(1, unit="ns")
    assert int(dut.reset_o.value) == 1, (
        "reassertion changed only on a clock edge; asynchronous assertion required"
    )

    await FallingEdge(dut.clk_i)
    dut.async_reset_i.value = 0
    for release_edge in range(1, STAGES + 1):
        observed = await _sample_after_rising(dut)
        expected = int(release_edge < STAGES)
        assert observed == expected, (
            f"second_release_edge={release_edge} expected={expected} "
            f"observed={observed}"
        )
