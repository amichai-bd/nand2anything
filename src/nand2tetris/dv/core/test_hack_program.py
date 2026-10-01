import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from .hack_model import HackState, smoke_program, step


CLOCK_HZ = 25_000_000
CLOCK_PERIOD_NS = 40
EXPECTED_PC_TRACE = (0, 1, 2, 3, 4, 5, 8, 9, 10)


@cocotb.test(timeout_time=20, timeout_unit="us")
async def program_smoke(dut) -> None:
    assert int(os.environ["DV_CLOCK_HZ"]) == CLOCK_HZ
    maximum = int(os.environ["DV_MAX_CYCLES"])
    seed = int(os.environ["DV_SEED"])
    assert maximum >= len(EXPECTED_PC_TRACE)
    program = smoke_program()
    cocotb.log.info(
        "Hack program smoke seed=%d words=%d max_cycles=%d", seed, len(program), maximum
    )

    dut.rst_i.value = 1
    dut.instruction_i.value = 0
    cocotb.start_soon(Clock(dut.clk_i, CLOCK_PERIOD_NS, unit="ns").start())
    await RisingEdge(dut.clk_i)
    await ReadOnly()
    state = HackState()
    assert int(dut.instruction_address_o.value) == state.pc
    await Timer(1, unit="ns")
    dut.rst_i.value = 0

    ram_model: dict[int, int] = {}
    observed_trace: list[int] = []
    signature_written = False
    for cycle in range(maximum):
        await FallingEdge(dut.clk_i)
        observed_trace.append(state.pc)
        assert state.pc < len(program), f"PC escaped owned ROM: pc={state.pc}"
        instruction = program[state.pc]
        dut.instruction_i.value = instruction
        await Timer(1, unit="ns")
        next_state, expected_write = step(state, instruction)
        observed_write = int(dut.memory_write_enable_o.value)
        assert observed_write == expected_write.enable
        if expected_write.enable:
            observed = (
                int(dut.memory_address_o.value),
                int(dut.memory_write_data_o.value),
            )
            expected = (expected_write.address, expected_write.data)
            assert observed == expected, (
                f"cycle={cycle} expected_write={expected} observed={observed}"
            )
            ram_model[expected_write.address] = expected_write.data
            signature_written = expected == (0, 5)

        await RisingEdge(dut.clk_i)
        await ReadOnly()
        state = next_state
        observed_state = HackState(
            int(dut.a_o.value),
            int(dut.d_o.value),
            int(dut.instruction_address_o.value),
        )
        assert observed_state == state, (
            f"cycle={cycle} instruction=0x{instruction:04x} "
            f"expected_state={state} observed_state={observed_state}"
        )
        if signature_written and state.pc == 11:
            assert ram_model == {0: 5}
            assert int(dut.memory_read_data_o.value) == 5
            break
    else:
        raise AssertionError("program did not expose RAM[0]=5 within the cycle bound")

    assert tuple(observed_trace) == EXPECTED_PC_TRACE
