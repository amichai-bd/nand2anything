import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer


CLOCK_PERIOD_NS = 40


async def _edge(dut) -> dict[str, int]:
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    return {
        "arst_en": int(dut.q_arst_en_o.value),
        "hold": int(dut.q_hold_o.value),
        "array_first": int(dut.array_first_o.value),
        "array_last": int(dut.array_last_o.value),
        "array_en_last": int(dut.array_en_last_o.value),
        "bank_first": int(dut.bank_first_o.value),
        "bank_last": int(dut.bank_last_o.value),
        "bank0_last": int(dut.bank0_last_o.value),
        "bank_always_last": int(dut.bank_always_last_o.value),
        "mem_read": int(dut.mem_read_o.value),
        "mem_read_en": int(dut.mem_read_en_o.value),
        "mem_word_read": int(dut.mem_word_read_o.value),
        "regfile": int(dut.regfile_o.value),
    }


def _drive_idle(dut) -> None:
    dut.enable_i.value = 1
    dut.write_i.value = 0
    dut.read_i.value = 0
    dut.address_i.value = 0
    dut.lanes_i.value = 0
    dut.data_i.value = 0x11
    dut.word_i.value = 0
    dut.check_ok_i.value = 1
    dut.fatal_ok_i.value = 1
    dut.guard_i.value = 0


@cocotb.test(timeout_time=4, timeout_unit="us")
async def register_forms_contract(dut) -> None:
    cocotb.log.info("register forms seed=%s", os.environ["DV_SEED"])
    _drive_idle(dut)
    dut.reset_i.value = 1
    dut.reset_async_i.value = 1
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())

    await Timer(1, unit="ns")
    assert int(dut.q_arst_en_o.value) == 0x77, "async reset value before any edge"
    values = await _edge(dut)
    assert values["array_first"] == 0 and values["array_last"] == 0, values
    assert values["regfile"] == 0 and values["hold"] == 0, values
    assert (values["bank_first"], values["bank_last"]) == (0, 0), values
    assert values["bank0_last"] == 0x15, "no-reset bank follows enabled next state (0x11+4)"
    assert values["bank_always_last"] == 0, "enable-less reset bank sweeps under reset"

    # Release resets; enabled capture of the array and async-reset register.
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0
    dut.reset_async_i.value = 0
    dut.data_i.value = 0x20
    dut.write_i.value = 1
    dut.address_i.value = 1
    dut.word_i.value = 0xBEEF
    dut.lanes_i.value = 0b11
    values = await _edge(dut)
    assert values["arst_en"] == 0x20, values
    assert values["hold"] == 0x20, values
    assert (values["array_first"], values["array_last"]) == (0x20, 0x23), values
    assert values["array_en_last"] == 0x23, values
    assert (values["bank_first"], values["bank_last"]) == (0x21, 0x24), (
        "explicit-bound bank with bounds [1:4] must capture data+1 .. data+4")
    assert values["bank0_last"] == 0x24, values
    assert values["bank_always_last"] == 0x24, "enable-less bank captures data+4"

    # Lane write of the low byte while reading the same word: read-first on
    # both read ports, then the always-read port shows the merge and the
    # enabled port holds.
    await FallingEdge(dut.clk_i)
    dut.word_i.value = 0x1234
    dut.lanes_i.value = 0b01
    dut.read_i.value = 1
    values = await _edge(dut)
    assert values["mem_read"] == 0xBEEF, f"read-first expected 0xBEEF got 0x{values['mem_read']:04x}"
    assert values["mem_read_en"] == 0xBEEF, values
    await FallingEdge(dut.clk_i)
    dut.write_i.value = 0
    dut.read_i.value = 0
    values = await _edge(dut)
    assert values["mem_read"] == 0xBE34, f"lane merge expected 0xBE34 got 0x{values['mem_read']:04x}"
    assert values["mem_read_en"] == 0xBEEF, "disabled read must hold"

    # Enable low: array and async-enable register hold; the ERROR stable form
    # observes the hold. Guarded forms see guard_i high with a true condition.
    await FallingEdge(dut.clk_i)
    dut.enable_i.value = 0
    dut.data_i.value = 0x35
    dut.guard_i.value = 1
    values = await _edge(dut)
    assert values["arst_en"] == 0x20 and values["hold"] == 0x20, values
    assert (values["array_first"], values["array_last"]) == (0x20, 0x23), values
    assert (values["bank_first"], values["bank_last"], values["bank0_last"]) == (0x21, 0x24, 0x24), (
        "both explicit-bound banks must hold while enable is low")
    assert values["bank_always_last"] == 0x39, (
        "enable-less bank keeps capturing (0x35+4) while the enabled banks hold")
    values = await _edge(dut)
    assert values["hold"] == 0x20, values

    # Register file: indexed write, then a synchronous sweep to zero.
    await FallingEdge(dut.clk_i)
    dut.enable_i.value = 1
    dut.guard_i.value = 0
    dut.write_i.value = 1
    dut.address_i.value = 2
    dut.data_i.value = 0x5A
    dut.word_i.value = 0xAAAA
    values = await _edge(dut)
    assert values["regfile"] == 0x5A, values
    await FallingEdge(dut.clk_i)
    dut.word_i.value = 0x5555
    values = await _edge(dut)
    assert values["mem_word_read"] == 0xAAAA, (
        f"word port read-first expected 0xAAAA got 0x{values['mem_word_read']:04x}")
    await FallingEdge(dut.clk_i)
    dut.write_i.value = 0
    dut.reset_i.value = 1
    values = await _edge(dut)
    assert values["mem_word_read"] == 0x5555, values
    assert values["regfile"] == 0, "reset sweep must clear the register file"
    assert values["hold"] == 0, "synchronous reset must win over an active enable"
    assert values["array_first"] == 0 and values["array_last"] == 0, values
    assert (values["bank_first"], values["bank_last"]) == (0, 0), (
        "reset must win over the active enable in the explicit-bound reset bank")
    assert values["bank0_last"] == 0x5E, "no-reset bank is untouched by reset (0x5A+4)"
    assert values["bank_always_last"] == 0, "enable-less bank sweeps at the final reset"
    assert values["array_en_last"] == 0x5D, (
        "array without reset must keep following its enabled next state")
    assert values["arst_en"] == 0x5A, "sync reset must not touch the async register"
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0


@cocotb.test(timeout_time=2, timeout_unit="us")
async def clocked_assertion_deliberate_failure(dut) -> None:
    _drive_idle(dut)
    dut.reset_i.value = 1
    dut.reset_async_i.value = 1
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    await _edge(dut)
    await FallingEdge(dut.clk_i)
    dut.reset_i.value = 0
    dut.reset_async_i.value = 0
    dut.fatal_ok_i.value = 0
    for _ in range(3):
        await _edge(dut)
    raise AssertionError("N2A_ASSERT_CLOCKED_FATAL did not terminate the simulation")
