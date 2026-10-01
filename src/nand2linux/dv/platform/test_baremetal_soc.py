"""Retained RV32I architectural checkpoint on the canonical Linux pipeline."""
import cocotb
from .baremetal_model import baremetal_program, expected_baremetal, SIGNATURE, SIGNATURE_WORD_ADDRESS
from .linux_driver import host

@cocotb.test()
async def baremetal_soc_program(dut):
    from .test_machine_checkpoint import Runner
    expected = expected_baremetal()
    events = await Runner(dut).run(baremetal_program(), stop_pc=expected[-1].pc, bound=128)
    assert tuple(events) == expected
    assert sum(e.memory_valid for e in events) == 3
    assert (await host(dut, SIGNATURE_WORD_ADDRESS))[1] == SIGNATURE
