import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


CLOCK_PERIOD_NS = 40
STAGES = 3


async def _sample(dut) -> tuple[int, int]:
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    return int(dut.reset_three_o.value), int(dut.sync_three_o.value)


@cocotb.test(timeout_time=2, timeout_unit="us")
async def nondefault_parameter_contract(dut) -> None:
    max_cycles = int(os.environ["DV_MAX_CYCLES"])
    assert max_cycles >= 6, f"cycle budget too small: {max_cycles}"
    cocotb.log.info(
        "clock/reset parameter fixture seed=%s max_cycles=%d",
        os.environ["DV_SEED"],
        max_cycles,
    )
    dut.reset_i.value = 1
    dut.async_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")
    assert int(dut.reset_three_o.value) == 1
    assert int(dut.sync_three_o.value) == 1

    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0
    for edge in range(1, STAGES + 1):
        reset_value, sync_value = await _sample(dut)
        expected = int(edge < STAGES)
        assert reset_value == expected, (
            f"reset edge={edge} expected={expected} observed={reset_value}"
        )
        assert sync_value == expected, (
            f"CDC edge={edge} expected={expected} observed={sync_value}"
        )
