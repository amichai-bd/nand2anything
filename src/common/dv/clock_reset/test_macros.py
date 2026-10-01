import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


CLOCK_PERIOD_NS = 40


async def _rising_values(dut) -> dict[str, int]:
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    return {
        "dff": int(dut.q_dff_o.value),
        "dff_en": int(dut.q_dff_en_o.value),
        "rst": int(dut.q_rst_o.value),
        "rst_val": int(dut.q_rst_val_o.value),
        "rst_en": int(dut.q_rst_en_o.value),
        "arst": int(dut.q_arst_o.value),
    }


@cocotb.test(timeout_time=2, timeout_unit="us")
async def macro_contract(dut) -> None:
    cocotb.log.info("macro fixture seed=%s", os.environ["DV_SEED"])
    dut.reset_sync_i.value = 1
    dut.reset_async_i.value = 1
    dut.enable_i.value = 1
    dut.must_be_one_i.value = 1
    dut.forbidden_i.value = 0
    dut.data_i.value = 0x11
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())

    await Timer(1, unit="ns")
    assert int(dut.q_arst_o.value) == 0x5A, (
        f"async reset expected=0x5a observed=0x{int(dut.q_arst_o.value):02x}"
    )
    values = await _rising_values(dut)
    expected_reset = {
        "dff": 0x11,
        "dff_en": 0x11,
        "rst": 0x00,
        "rst_val": 0xA5,
        "rst_en": 0x3C,
        "arst": 0x5A,
    }
    assert values == expected_reset, (
        f"synchronous reset mismatch expected={expected_reset} observed={values}"
    )

    await FallingEdge(dut.clk_i)
    dut.reset_sync_i.value = 0
    dut.reset_async_i.value = 0
    dut.data_i.value = 0x12
    values = await _rising_values(dut)
    assert all(value == 0x12 for value in values.values()), (
        f"enabled capture expected=0x12 observed={values}"
    )

    await FallingEdge(dut.clk_i)
    dut.enable_i.value = 0
    dut.data_i.value = 0x34
    values = await _rising_values(dut)
    expected_hold = {
        "dff": 0x34,
        "dff_en": 0x12,
        "rst": 0x34,
        "rst_val": 0x34,
        "rst_en": 0x12,
        "arst": 0x34,
    }
    assert values == expected_hold, (
        f"enable hold mismatch expected={expected_hold} observed={values}"
    )


@cocotb.test(timeout_time=2, timeout_unit="us")
async def assertion_deliberate_failure(dut) -> None:
    dut.reset_sync_i.value = 1
    dut.reset_async_i.value = 1
    dut.enable_i.value = 0
    dut.must_be_one_i.value = 1
    dut.forbidden_i.value = 0
    dut.data_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    await FallingEdge(dut.clk_i)
    dut.reset_sync_i.value = 0
    dut.reset_async_i.value = 0
    dut.forbidden_i.value = 1
    await Timer(200, unit="ns")
    raise AssertionError("N2A_ASSERT_NEVER did not terminate the simulation")
