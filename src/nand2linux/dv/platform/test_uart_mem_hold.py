"""Loader admission must not expose dirty or still-owned SDRAM to the host."""

import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def coherent_hold(dut):
    dut.clk.value = 0
    for name in ("rst", "hold_req", "cpu_held", "caches_drained",
                 "memory_drained", "caches_initialized", "port_busy"):
        getattr(dut, name).value = 0

    async def tick(**inputs):
        dut.clk.value = 0
        for name, value in inputs.items():
            getattr(dut, name).value = value
        await Timer(20, unit="ns")
        dut.clk.value = 1
        await Timer(20, unit="ns")

    async def reset():
        await tick(rst=1, hold_req=0, cpu_held=0, caches_drained=0,
                   memory_drained=0, caches_initialized=0, port_busy=0)
        await tick(rst=0)
        assert not dut.halt_req.value and not dut.held.value and not dut.failed.value

    async def acquire():
        await tick(hold_req=1)
        for _ in range(3):
            await tick()
            assert dut.halt_req.value and not dut.clean_start.value and not dut.held.value
        await tick(cpu_held=1, caches_initialized=1)
        assert dut.clean_start.value
        await tick()
        assert not dut.clean_start.value
        # Cache drain and memory drain are independent obligations.
        for _ in range(3):
            await tick(caches_drained=1)
            assert not dut.cache_reset.value and not dut.held.value
        await tick(caches_drained=0, memory_drained=1)
        assert not dut.cache_reset.value and not dut.held.value
        await tick(caches_drained=1)
        assert dut.cache_reset.value and not dut.held.value
        await tick(caches_initialized=0)
        assert not dut.cache_reset.value
        for _ in range(3):
            await tick()
            assert not dut.held.value
        await tick(caches_initialized=1)
        assert dut.held.value

    await reset()
    await acquire()
    # A timed-out endpoint request may still own memory: release must wait.
    await tick(hold_req=0, port_busy=1)
    assert not dut.held.value and dut.halt_req.value
    await tick(port_busy=0, memory_drained=0)
    assert dut.halt_req.value
    await tick(memory_drained=1)
    assert not dut.halt_req.value and not dut.failed.value

    # Failed halt cannot acknowledge or later escape when its input recovers.
    await reset()
    await tick(hold_req=1)
    for _ in range(17):
        await tick()
    assert dut.failed.value and dut.halt_req.value and not dut.held.value
    await tick(hold_req=0, cpu_held=1, caches_drained=1,
               memory_drained=1, caches_initialized=1)
    assert dut.failed.value and dut.halt_req.value and not dut.held.value
    await reset()
    await acquire()
