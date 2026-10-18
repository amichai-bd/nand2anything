"""Public commit sequencing: UART completion is not physical drain or reset readiness."""
import os

import cocotb
from cocotb.triggers import Timer


@cocotb.test()
async def bench_epoch(dut):
    inputs = ("rst ep_hold frame_start frame_abort header_valid response_done command "
              "response_status rx_valid rx_error tx_drained rx_idle coherent_held "
              "transactions_drained memory_safe pixel_reset_ack caches_initialized engine_ready").split()
    dut.clk.value = 0
    cycles = 0
    for name in inputs:
        getattr(dut, name).value = 0

    async def tick(**values):
        nonlocal cycles
        cycles += 1
        assert cycles <= int(os.environ.get("DV_MAX_CYCLES", "600"))
        dut.clk.value = 0
        for name, value in values.items():
            getattr(dut, name).value = value
        await Timer(20, unit="ns")
        dut.clk.value = 1
        await Timer(20, unit="ns")

    async def reset():
        await tick(**dict.fromkeys(inputs, 0), **{})
        await tick(rst=1)
        await tick(rst=0, ep_hold=1, coherent_held=1, rx_idle=1,
                   transactions_drained=1)

    async def reply(command, status=0, extra=False):
        await tick(header_valid=1, command=command, response_status=status)
        await tick(header_valid=0, rx_valid=int(extra))
        await tick(rx_valid=0, response_done=1)
        await tick(response_done=0)

    await reset()
    await reply(4)
    await reply(3)
    await tick(ep_hold=0)
    for _ in range(3):
        await tick()
        assert dut.hold_req.value and not dut.quiesce.value and not dut.functional_reset.value
    await tick(tx_drained=1, transactions_drained=0)
    assert not dut.quiesce.value
    await tick(transactions_drained=1)
    assert dut.quiesce.value
    # Refresh may defer the safe offer: no reset until it arrives.
    for _ in range(3):
        await tick()
        assert not dut.functional_reset.value
    await tick(memory_safe=1)
    assert dut.functional_reset.value and dut.bench_record.value and not dut.bench_run.value
    for _ in range(4):
        await tick()
        assert dut.functional_reset.value
    await tick(pixel_reset_ack=1)
    assert not dut.functional_reset.value and dut.quiesce.value
    await tick(caches_initialized=1)
    assert dut.quiesce.value
    await tick(pixel_reset_ack=0)
    assert not dut.quiesce.value and dut.admission_blocked.value
    assert not dut.bench_run.value
    await tick(engine_ready=1)
    assert dut.bench_run.value and not dut.hold_req.value and not dut.admission_blocked.value

    # Identify cancels the arm. A later Release resumes, never reboots.
    await reset()
    await reply(4)
    await reply(1)
    await reply(3)
    await tick(ep_hold=0, tx_drained=1)
    assert not dut.hold_req.value and not dut.bench_record.value

    # Even an extra byte after the status was sent must not leave a boot arm.
    await reset()
    await reply(4, extra=True)
    await reply(3)
    await tick(ep_hold=0, tx_drained=1)
    assert not dut.bench_record.value

    # A rejected release clears Entry; retry Release cannot commit it.
    await reset()
    await reply(4)
    await reply(3, status=10)
    await reply(3)
    await tick(ep_hold=0, tx_drained=1)
    assert not dut.bench_record.value

    # Failed Entry and an unqualified held acknowledgement cannot arm boot.
    for entry_status, held in ((5, 1), (7, 1), (0, 0)):
        await reset()
        await tick(coherent_held=held)
        await reply(4, status=entry_status)
        await reply(3)
        await tick(ep_hold=0, tx_drained=1)
        assert not dut.bench_record.value and not dut.bench_run.value

    # Missing physical drain times out with the hart held. Late drain cannot
    # revive that failed epoch; reset alone clears the fault.
    await reset()
    await reply(4)
    await reply(3)
    for _ in range(33):
        await tick(ep_hold=0)
    assert dut.failed.value and dut.hold_req.value and not dut.bench_run.value
    await tick(tx_drained=1, memory_safe=1, pixel_reset_ack=1,
               caches_initialized=1, engine_ready=1)
    assert dut.failed.value and not dut.bench_run.value

    # Independently withhold each reset-domain handshake. A late response
    # cannot resurrect an epoch after its bounded failure, even if every
    # readiness input subsequently agrees.
    for missing in ("memory_safe", "pixel_assert", "pixel_release", "cache_init", "engine_ready"):
        await reset()
        await reply(4)
        await reply(3)
        await tick(ep_hold=0, tx_drained=1)
        assert dut.quiesce.value
        if missing != "memory_safe":
            await tick(memory_safe=1)
            assert dut.functional_reset.value
        if missing not in ("memory_safe", "pixel_assert"):
            for _ in range(5):
                await tick(pixel_reset_ack=1)
            assert not dut.functional_reset.value
        if missing == "pixel_release":
            await tick(caches_initialized=1)
        if missing == "cache_init":
            await tick(pixel_reset_ack=0)
        if missing == "engine_ready":
            await tick(pixel_reset_ack=0, caches_initialized=1)
            assert not dut.quiesce.value and dut.admission_blocked.value
        for _ in range(33):
            await tick()
        assert dut.failed.value and dut.hold_req.value and not dut.bench_run.value, missing
        await tick(memory_safe=1, pixel_reset_ack=0, caches_initialized=1, engine_ready=1)
        assert dut.failed.value and not dut.bench_run.value, missing
        # Cold/warm reset of this domain has priority over the pending epoch.
        await tick(rst=1)
        assert not dut.bench_record.value and not dut.bench_run.value and not dut.failed.value
