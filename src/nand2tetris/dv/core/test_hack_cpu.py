import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from .hack_model import (
    CONTROL_A,
    CONTROL_D,
    CONTROL_D_MINUS_A,
    HackState,
    encode_a,
    encode_c,
    step,
)


CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 40


def required_environment() -> int:
    assert int(os.environ["DV_CLOCK_HZ"]) == CLOCK_HZ
    maximum = int(os.environ["DV_MAX_CYCLES"])
    seed = int(os.environ["DV_SEED"])
    assert maximum >= 16
    cocotb.log.info("Hack CPU step check seed=%d max_cycles=%d", seed, maximum)
    return maximum


def observed_state(dut) -> HackState:
    return HackState(int(dut.a_o.value), int(dut.d_o.value), int(dut.instruction_address_o.value))


async def execute(dut, state: HackState, instruction: int, memory_data: int = 0) -> HackState:
    await FallingEdge(dut.clk_i)
    dut.instruction_i.value = instruction
    dut.memory_read_data_i.value = memory_data
    await Timer(1, unit="ns")
    expected_state, expected_write = step(state, instruction, memory_data)
    observed_enable = int(dut.memory_write_enable_o.value)
    assert observed_enable == expected_write.enable
    assert int(dut.memory_address_o.value) == expected_write.address
    if expected_write.enable:
        observed_data = int(dut.memory_write_data_o.value)
        assert observed_data == expected_write.data, (
            f"instruction=0x{instruction:04x} "
            f"expected_write_data=0x{expected_write.data:04x} "
            f"observed_write_data=0x{observed_data:04x}"
        )
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    assert observed_state(dut) == expected_state, (
        f"instruction=0x{instruction:04x} expected_state={expected_state} "
        f"observed_state={observed_state(dut)}"
    )
    return expected_state


@cocotb.test(timeout_time=20, timeout_unit="us")
async def cpu_step_contract(dut) -> None:
    required_environment()
    dut.rst_i.value = 1
    dut.step_i.value = 1
    dut.instruction_i.value = encode_c(CONTROL_D, destination=0b001)
    dut.memory_read_data_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    await Timer(1, unit="ns")
    assert int(dut.memory_write_enable_o.value) == 0
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    state = HackState()
    assert observed_state(dut) == state
    await Timer(1, unit="ns")
    dut.rst_i.value = 0

    sequence = (
        (encode_a(7), 0),
        (encode_c(CONTROL_A, destination=0b010), 0),       # D=A
        (encode_a(3), 0),
        (encode_c(CONTROL_D_MINUS_A, destination=0b010), 0),  # D=D-A = 4
        (encode_a(21), 0),
        (encode_c(CONTROL_D, jump=0b001), 0),              # positive D;JGT
        (encode_a(30), 0),
        (encode_c(CONTROL_D, jump=0b010), 0),              # nonzero D;JEQ
        (encode_c(CONTROL_D, destination=0b111), 0),       # old-A write, A/D update
        (encode_a(4), 0),
        (encode_c(CONTROL_A, destination=0b010, use_m=1), 0x8001),  # D=M
        (encode_a(12), 0),
        (encode_c(CONTROL_D, jump=0b100), 0),              # negative D;JLT
        (encode_c(0b101010, jump=0b111), 0),               # 0;JMP
    )
    for instruction, memory_data in sequence:
        state = await execute(dut, state, instruction, memory_data)

    await FallingEdge(dut.clk_i)
    dut.instruction_i.value = encode_c(CONTROL_D, destination=0b001)
    dut.rst_i.value = 1
    await Timer(1, unit="ns")
    assert int(dut.memory_write_enable_o.value) == 0
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    assert observed_state(dut) == HackState()


@cocotb.test(timeout_time=20, timeout_unit="us")
async def cpu_step_enable(dut) -> None:
    """step_i low holds A, D and PC and suppresses the M write; step_i high
    retires exactly the presented instruction, so a two-cycle integration
    can present the instruction and its M operand before stepping."""
    required_environment()
    dut.rst_i.value = 1
    dut.step_i.value = 0
    dut.instruction_i.value = 0
    dut.memory_read_data_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    await RisingEdge(dut.clk_i)
    await Timer(1, unit="ns")
    dut.rst_i.value = 0
    state = HackState()

    async def hold(instruction: int, memory_data: int, cycles: int) -> None:
        for _ in range(cycles):
            await FallingEdge(dut.clk_i)
            dut.step_i.value = 0
            dut.instruction_i.value = instruction
            dut.memory_read_data_i.value = memory_data
            await Timer(1, unit="ns")
            assert int(dut.memory_write_enable_o.value) == 0, "write while held"
            await RisingEdge(dut.clk_i)
            await ReadOnly()
            assert observed_state(dut) == state, (
                f"state changed while held: expected={state} "
                f"observed={observed_state(dut)}"
            )

    async def retire(instruction: int, memory_data: int = 0) -> None:
        nonlocal state
        # Leave the read-only phase, raise step before the next falling edge
        # at which execute() presents the instruction, then retire it.
        await Timer(1, unit="ns")
        dut.step_i.value = 1
        state = await execute(dut, state, instruction, memory_data)

    # Held A-load, then retired.
    await hold(encode_a(5), 0, 3)
    await retire(encode_a(5))
    # Held M write with M-source operand (D=M+1 ; M), then retired once.
    m_write = encode_c(0b110111, destination=0b011, use_m=1)  # D,M = M+1
    await hold(m_write, 41, 2)
    await retire(m_write, 41)
    assert state.d == 42
    # A held jump target does not jump while held.
    await hold(encode_c(0b101010, jump=0b111), 0, 2)
    await retire(encode_c(0b101010, jump=0b111))
    assert state.pc == 5
    await hold(encode_a(1), 0, 1)
