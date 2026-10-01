import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


CLOCK_PERIOD_NS = 40


async def _word(dut, address: int) -> int:
    dut.read_address_i.value = address
    await ReadOnly()
    return int(dut.read_data_o.value)


@cocotb.test(timeout_time=2, timeout_unit="us")
async def gated_write_contract(dut) -> None:
    cocotb.log.info("mem write arst gated seed=%s", os.environ["DV_SEED"])
    dut.reset_i.value = 0
    dut.write_i.value = 0
    dut.address_i.value = 0
    dut.data_i.value = 0
    dut.read_address_i.value = 1
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())

    # Establish known storage with reset released.
    await FallingEdge(dut.clk_i)
    dut.write_i.value = 1
    dut.address_i.value = 1
    dut.data_i.value = 0x11
    await RisingEdge(dut.clk_i)
    assert await _word(dut, 1) == 0x11

    # Reset edge between clocks with a write requested: no write, no clear.
    await FallingEdge(dut.clk_i)
    dut.data_i.value = 0xAA
    await Timer(5, unit="ns")
    dut.reset_i.value = 1
    await Timer(1, unit="ns")
    assert await _word(dut, 1) == 0x11, "reset edge must neither write nor clear"

    # Clock edges while reset is held with the write still requested: no write.
    for _ in range(2):
        await RisingEdge(dut.clk_i)
        assert await _word(dut, 1) == 0x11, "reset-held clock must not write"

    # Release reset between clocks; the next enabled write lands.
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0
    dut.data_i.value = 0xBB
    await RisingEdge(dut.clk_i)
    assert await _word(dut, 1) == 0xBB, "first enabled write after release must land"

    # Write disabled: the word holds.
    await FallingEdge(dut.clk_i)
    dut.write_i.value = 0
    dut.data_i.value = 0xCC
    await RisingEdge(dut.clk_i)
    assert await _word(dut, 1) == 0xBB
