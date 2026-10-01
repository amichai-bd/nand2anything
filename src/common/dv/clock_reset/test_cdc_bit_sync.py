import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 1_000_000_000 // CLOCK_HZ
STAGES = 2


async def _sample_after_rising(dut) -> int:
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    return int(dut.sync_o.value)


async def _propagate_level(dut, level: int, start_cycle: int) -> int:
    dut.async_i.value = level
    for stage in range(1, STAGES + 1):
        observed = await _sample_after_rising(dut)
        expected = level if stage == STAGES else 1 - level
        assert observed == expected, (
            f"cycle={start_cycle + stage} stage={stage} input={level} "
            f"expected={expected} observed={observed}"
        )
    return start_cycle + STAGES


@cocotb.test(timeout_time=2, timeout_unit="us")
async def cdc_bit_sync_contract(dut) -> None:
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    seed = int(os.environ["DV_SEED"])
    assert max_cycles >= 8, f"cycle budget too small: required=8 observed={max_cycles}"
    cocotb.log.info("cdc_bit_sync seed=%d max_cycles=%d", seed, max_cycles)
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())

    dut.reset_i.value = 1
    dut.async_i.value = 0
    await Timer(1, unit="ns")
    assert int(dut.sync_o.value) == 0, "reset value must assert asynchronously"

    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0
    cycle = await _propagate_level(dut, 1, 0)

    await FallingEdge(dut.clk_i)
    cycle = await _propagate_level(dut, 0, cycle)
    assert cycle <= max_cycles, f"cycle budget exceeded: {cycle}>{max_cycles}"

    await FallingEdge(dut.clk_i)
    dut.async_i.value = 1
    await _sample_after_rising(dut)
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 1
    await Timer(1, unit="ns")
    assert int(dut.sync_o.value) == 0, (
        "reset did not restore RESET_VALUE asynchronously"
    )
