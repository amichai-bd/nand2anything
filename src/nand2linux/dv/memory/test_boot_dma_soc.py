"""CPU cannot retire until synthetic boot DMA writes and releases SDRAM."""

import os

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer


@cocotb.test()
async def boot_dma_soc_first_retire(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_MAX_CYCLES']),
            int(os.environ['DV_SEED'])) in ((12_500_000, 30_000, 223), (25_000_000, 30_000, 223))
    dut.clk.value = 0
    dut.rst.value = 1
    dut.dma_req_valid.value = 0
    dut.dma_req_write.value = 0
    dut.dma_req_address.value = 0
    dut.dma_req_data.value = 0
    dut.dma_req_mask.value = 0
    dut.verified_release.value = 0
    dut.boot_record_valid.value = 0
    dut.boot_record_generation.value = 0
    dut.boot_record_entry.value = 0
    dut.boot_record_dtb.value = 0
    dut.warm_request.value = 0
    dut.stall_engine_ready.value = 0
    dut.stall_producers_stopped.value = 0
    clock = cocotb.start_soon(Clock(dut.clk, 10**9 // int(os.environ['DV_CLOCK_HZ']), unit='ns').start(start_high=False))
    cycles = 0

    async def step(count=1):
        nonlocal cycles
        for _ in range(count):
            await ClockCycles(dut.clk, 1)
            cycles += 1
            assert cycles <= 30_000
            assert int(dut.dma_fault.value) == 0

    try:
        await step(4)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        while not int(dut.sdram_initialized.value):
            await step()
            assert int(dut.cpu_run.value) == 0
            assert int(dut.rst_func.value) == 1
            assert int(dut.retire_valid.value) == 0

        # RAM base 0x80000000 maps to SDRAM byte offset zero. Fetch NOP,
        # then loop at PC+4. No model backdoor loads the instruction line.
        words = [0x00000013, 0x0000006F, 0x00000013, 0x00000013]
        line = int.from_bytes(b''.join(w.to_bytes(4, 'little') for w in words), 'little')
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 1
        dut.dma_req_address.value = 0
        dut.dma_req_data.value = line
        dut.dma_req_mask.value = 0xFFFF
        await Timer(1, unit='ns')
        while not int(dut.dma_req_ready.value):
            await step()
        await step()
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 0
        while not int(dut.dma_drained.value):
            await step()
            assert int(dut.retire_valid.value) == 0
        assert int(dut.model_writes.value) == 1

        # Read the backing SDRAM line through the same boot owner.
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 0
        while not int(dut.dma_req_ready.value):
            await step()
        await step()
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 0
        while not int(dut.dma_resp_valid.value):
            await step()
            assert int(dut.retire_valid.value) == 0
        assert int(dut.dma_resp_data.value) == line
        while not int(dut.dma_drained.value):
            await step()

        await FallingEdge(dut.clk)
        dut.verified_release.value = 1
        await step()
        await FallingEdge(dut.clk)
        dut.verified_release.value = 0
        while not int(dut.cpu_run.value):
            await step()
        assert int(dut.rst_func.value) == 0
        first = None
        for _ in range(400):
            if int(dut.retire_valid.value):
                first = (int(dut.retire_pc.value), int(dut.retire_instruction.value))
                break
            await step()
        assert first == (0x80000000, 0x00000013), first
        assert int(dut.model_reads.value) >= 2  # DMA read and CPU fetch
        assert int(dut.dma_req_ready.value) == 0

        # A real host MMIO request must drain the CPU and return SDRAM to the
        # DMA owner. The old image may not run again without a second load.
        await FallingEdge(dut.clk)
        # The supervisor accepts only when cold_ready is true. The faster
        # device can produce first retire before the D-cache sweep finishes;
        # wait for platform readiness before issuing the host write.
        while not int(dut.unused_platform_ready.value):
            await step()
            await FallingEdge(dut.clk)
        dut.warm_request.value = 1
        for _ in range(20):
            await step()
            assert int(dut.cpu_run.value) == 1
            if int(dut.warm_host_status.value) == 1:
                break
        else:
            raise AssertionError('warm request not accepted')
        await FallingEdge(dut.clk)
        dut.warm_request.value = 0
        saw_warm_reset = False
        for _ in range(4000):
            await step()
            assert int(dut.warm_failed.value) == 0
            if int(dut.rst_func.value) and not int(dut.cpu_run.value):
                saw_warm_reset = True
            if saw_warm_reset:
                assert int(dut.cpu_run.value) == 0
                assert int(dut.retire_valid.value) == 0
            if saw_warm_reset and not int(dut.warm_busy.value) and int(dut.dma_drained.value):
                break
        else:
            raise AssertionError(f'warm reset did not re-arm boot DMA: phase={int(dut.warm_phase.value)} busy={int(dut.warm_busy.value)} rst={int(dut.rst_func.value)} run={int(dut.cpu_run.value)} drained={int(dut.dma_drained.value)} ready={int(dut.engine_ready_actual.value)} request={int(dut.cpu_request_active.value)}')
        assert saw_warm_reset
        assert int(dut.rst_func.value) == 1

        replacement = int.from_bytes(b''.join(w.to_bytes(4, 'little') for w in
            [0x00100013, 0x0000006F, 0x00000013, 0x00000013]), 'little')
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 1
        dut.dma_req_data.value = replacement
        await Timer(1, unit='ns')
        while not int(dut.dma_req_ready.value):
            await step()
        await step()
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 0
        while not int(dut.dma_drained.value):
            await step()
            assert int(dut.retire_valid.value) == 0
        assert int(dut.model_writes.value) == 2

        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 0
        while not int(dut.dma_req_ready.value):
            await step()
        await step()
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 0
        while not int(dut.dma_resp_valid.value):
            await step()
            assert int(dut.cpu_run.value) == 0
        assert int(dut.dma_resp_data.value) == replacement
        while not int(dut.dma_drained.value):
            await step()

        await FallingEdge(dut.clk)
        dut.verified_release.value = 1
        await step()
        await FallingEdge(dut.clk)
        dut.verified_release.value = 0
        while not int(dut.cpu_run.value):
            await step()
        second = None
        for _ in range(400):
            if int(dut.retire_valid.value):
                second = (int(dut.retire_pc.value), int(dut.retire_instruction.value))
                break
            await step()
        assert second == (0x80000000, 0x00100013), second

        # Induce a late SDRAM-ready indication after a second safe commit.
        # A sticky RELEASE_WAIT fault must defeat even a later release pulse.
        await FallingEdge(dut.clk)
        while not int(dut.unused_platform_ready.value):
            await step()
            await FallingEdge(dut.clk)
        dut.warm_request.value = 1
        for _ in range(20):
            await step()
            if int(dut.warm_host_status.value) == 1:
                break
        else:
            raise AssertionError('second warm request not accepted')
        await FallingEdge(dut.clk)
        dut.warm_request.value = 0
        for _ in range(4000):
            await step()
            if int(dut.warm_reset_active.value):
                break
        else:
            raise AssertionError('second warm reset did not reach safe commit')
        dut.stall_engine_ready.value = 1
        for _ in range(4000):
            await step()
            if not int(dut.warm_reset_active.value):
                break
        else:
            raise AssertionError('warm supervisor did not enter RELEASE_WAIT')
        assert int(dut.warm_busy.value) == 1
        for _ in range(4000):
            await step()
            if int(dut.warm_failed.value):
                break
        else:
            raise AssertionError('delayed readiness did not fault')
        assert int(dut.warm_reset_active.value) == 0
        assert int(dut.cpu_run.value) == 0
        dut.stall_engine_ready.value = 0
        await step(20)
        assert int(dut.engine_ready_actual.value) == 1
        await FallingEdge(dut.clk)
        dut.verified_release.value = 1
        await step()
        await FallingEdge(dut.clk)
        dut.verified_release.value = 0
        await step(20)
        assert int(dut.warm_failed.value) == 1
        assert int(dut.cpu_run.value) == 0
        assert int(dut.retire_valid.value) == 0

        await FallingEdge(dut.clk)
        dut.rst.value = 1
        await step(2)
        assert int(dut.cpu_run.value) == 0
        assert int(dut.rst_func.value) == 1

        # A new cold epoch lets us offer the warm request during a real CPU
        # fetch miss, then hold the drain witness low. Pre-commit timeout must
        # leave the CPU owner unchanged and never re-arm DMA.
        await step(2)
        await FallingEdge(dut.clk)
        dut.rst.value = 0
        while not int(dut.sdram_initialized.value):
            await step()
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 1
        dut.dma_req_data.value = line
        await Timer(1, unit='ns')
        while not int(dut.dma_req_ready.value):
            await step()
        await step()
        await FallingEdge(dut.clk)
        dut.dma_req_valid.value = 0
        while not int(dut.dma_drained.value):
            await step()
        # Keep fetching new lines beyond the cache initialization sweep.
        # The cache tag sweeps start only at CPU release and cold_ready
        # (platform_ready) waits for both of them, so a single-line loop makes
        # its only fetch misses while the supervisor intentionally refuses
        # requests. That holds in both profiles: the ratio1 loop misses about
        # 5 and 20 cycles after release, cold_ready rises about 256 cycles
        # after release, and the loop never misses again. A 1 KiB NOP run
        # (no loads or stores) keeps instruction-fetch misses, the only SDRAM
        # traffic, outstanding past cold_ready.
        nop_line = sum(0x13 << (32 * i) for i in range(4))
        for address in range(0, 1024, 16):
            await FallingEdge(dut.clk)
            dut.dma_req_valid.value = 1
            dut.dma_req_write.value = 1
            dut.dma_req_address.value = address
            dut.dma_req_data.value = nop_line
            await Timer(1, unit='ns')
            while not int(dut.dma_req_ready.value):
                await step()
            await step()
            await FallingEdge(dut.clk)
            dut.dma_req_valid.value = 0
            while not int(dut.dma_drained.value):
                await step()
        await FallingEdge(dut.clk)
        dut.verified_release.value = 1
        await step()
        await FallingEdge(dut.clk)
        dut.verified_release.value = 0
        for _ in range(400):
            await FallingEdge(dut.clk)
            await Timer(1, unit='ns')
            if int(dut.cpu_request_active.value) and int(dut.unused_platform_ready.value):
                break
        else:
            raise AssertionError('no CPU fetch was pending for warm request')
        assert int(dut.cpu_run.value) == 1
        dut.stall_producers_stopped.value = 1
        dut.warm_request.value = 1
        await Timer(1, unit='ns')
        assert int(dut.cpu_request_active.value) == 1
        for _ in range(20):
            await step()
            if int(dut.warm_host_status.value) == 1:
                break
        else:
            raise AssertionError('pending-traffic warm request not accepted')
        await FallingEdge(dut.clk)
        dut.warm_request.value = 0
        for _ in range(20_000):
            await step()
            assert int(dut.warm_reset_active.value) == 0
            assert int(dut.cpu_run.value) == 1
            assert int(dut.dma_req_ready.value) == 0
            if int(dut.warm_failed.value):
                break
        else:
            raise AssertionError('held pending traffic did not fault')
        dut.stall_producers_stopped.value = 0
        await step(20)
        assert int(dut.warm_failed.value) == 1
        assert int(dut.cpu_run.value) == 1
        dut._log.info('composed boot DMA first-retire PASS cycles=%d', cycles)
    finally:
        clock.cancel()
