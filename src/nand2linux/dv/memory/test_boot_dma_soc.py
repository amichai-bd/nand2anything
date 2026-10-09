"""CPU cannot retire until synthetic boot DMA writes and releases SDRAM."""

import os
import json
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, Timer
from src.nand2linux.dv.platform.cpu_source import CpuSource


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
    await Timer(1, unit='ps')
    fast = bool(int(dut.fast_memory_enabled.value))
    clock = (None if fast else cocotb.start_soon(Clock(dut.clk, 10**9 // int(os.environ['DV_CLOCK_HZ']), unit='ns').start(start_high=False)))
    cpu_clock = dut.fixture_cpu_clk if fast else dut.clk
    cycles = 0
    warm_source = CpuSource(dut, clock=cpu_clock, fields=('warm_request',)) if fast else None

    async def drive_warm(value):
        if warm_source is None:
            dut.warm_request.value = value
        else:
            await warm_source.launch({'warm_request': value})


    async def step(count=1):
        nonlocal cycles
        for _ in range(count):
            await ClockCycles(cpu_clock, 1)
            if fast:
                await Timer(1, unit='ps')
            cycles += 1
            assert cycles <= 30_000
            assert int(dut.dma_fault.value) == 0

    try:
        await step(4)
        await FallingEdge(cpu_clock)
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
        await FallingEdge(cpu_clock)
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 1
        dut.dma_req_address.value = 0
        dut.dma_req_data.value = line
        dut.dma_req_mask.value = 0xFFFF
        await Timer(1, unit='ns')
        while not int(dut.dma_req_ready.value):
            await step()
        await step()
        await FallingEdge(cpu_clock)
        dut.dma_req_valid.value = 0
        while not int(dut.dma_drained.value):
            await step()
            assert int(dut.retire_valid.value) == 0
        assert int(dut.model_writes.value) == 1

        # Read the backing SDRAM line through the same boot owner.
        await FallingEdge(cpu_clock)
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 0
        while not int(dut.dma_req_ready.value):
            await step()
        await step()
        await FallingEdge(cpu_clock)
        dut.dma_req_valid.value = 0
        while not int(dut.dma_resp_valid.value):
            await step()
            assert int(dut.retire_valid.value) == 0
        assert int(dut.dma_resp_data.value) == line
        while not int(dut.dma_drained.value):
            await step()

        await FallingEdge(cpu_clock)
        dut.verified_release.value = 1
        await step()
        await FallingEdge(cpu_clock)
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
        await FallingEdge(cpu_clock)
        # The supervisor accepts only when cold_ready is true. The faster
        # device can produce first retire before the D-cache sweep finishes;
        # wait for platform readiness before issuing the host write.
        while not int(dut.unused_platform_ready.value):
            await step()
            await FallingEdge(cpu_clock)
        await drive_warm(1)
        for _ in range(20):
            await step()
            assert int(dut.cpu_run.value) == 1
            if int(dut.warm_host_status.value) == 1:
                break
        else:
            raise AssertionError('warm request not accepted')
        await FallingEdge(cpu_clock)
        await drive_warm(0)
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
        await FallingEdge(cpu_clock)
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 1
        dut.dma_req_data.value = replacement
        await Timer(1, unit='ns')
        while not int(dut.dma_req_ready.value):
            await step()
        await step()
        await FallingEdge(cpu_clock)
        dut.dma_req_valid.value = 0
        while not int(dut.dma_drained.value):
            await step()
            assert int(dut.retire_valid.value) == 0
        assert int(dut.model_writes.value) == 2

        await FallingEdge(cpu_clock)
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 0
        while not int(dut.dma_req_ready.value):
            await step()
        await step()
        await FallingEdge(cpu_clock)
        dut.dma_req_valid.value = 0
        while not int(dut.dma_resp_valid.value):
            await step()
            assert int(dut.cpu_run.value) == 0
        assert int(dut.dma_resp_data.value) == replacement
        while not int(dut.dma_drained.value):
            await step()

        await FallingEdge(cpu_clock)
        dut.verified_release.value = 1
        await step()
        await FallingEdge(cpu_clock)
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
        await FallingEdge(cpu_clock)
        while not int(dut.unused_platform_ready.value):
            await step()
            await FallingEdge(cpu_clock)
        await drive_warm(1)
        for _ in range(20):
            await step()
            if int(dut.warm_host_status.value) == 1:
                break
        else:
            raise AssertionError('second warm request not accepted')
        await FallingEdge(cpu_clock)
        await drive_warm(0)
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
        await FallingEdge(cpu_clock)
        dut.verified_release.value = 1
        await step()
        await FallingEdge(cpu_clock)
        dut.verified_release.value = 0
        await step(20)
        assert int(dut.warm_failed.value) == 1
        assert int(dut.cpu_run.value) == 0
        assert int(dut.retire_valid.value) == 0

        await FallingEdge(cpu_clock)
        dut.rst.value = 1
        await step(2)
        assert int(dut.cpu_run.value) == 0
        assert int(dut.rst_func.value) == 1

        # A new cold epoch lets us offer the warm request during a real CPU
        # fetch miss, then hold the drain witness low. Pre-commit timeout must
        # leave the CPU owner unchanged and never re-arm DMA.
        await step(2)
        await FallingEdge(cpu_clock)
        dut.rst.value = 0
        while not int(dut.sdram_initialized.value):
            await step()
        await FallingEdge(cpu_clock)
        dut.dma_req_valid.value = 1
        dut.dma_req_write.value = 1
        dut.dma_req_data.value = line
        await Timer(1, unit='ns')
        while not int(dut.dma_req_ready.value):
            await step()
        await step()
        await FallingEdge(cpu_clock)
        dut.dma_req_valid.value = 0
        while not int(dut.dma_drained.value):
            await step()
        # Keep fetching new lines beyond the cache initialization sweep.
        # A single-line loop reaches its first miss before cold_ready in the
        # fast profile, when the supervisor intentionally refuses requests.
        if int(os.environ['DV_CLOCK_HZ']) == 25_000_000:
            nop_line = sum(0x13 << (32 * i) for i in range(4))
            for address in range(0, 1024, 16):
                await FallingEdge(cpu_clock)
                dut.dma_req_valid.value = 1
                dut.dma_req_write.value = 1
                dut.dma_req_address.value = address
                dut.dma_req_data.value = nop_line
                await Timer(1, unit='ns')
                while not int(dut.dma_req_ready.value):
                    await step()
                await step()
                await FallingEdge(cpu_clock)
                dut.dma_req_valid.value = 0
                while not int(dut.dma_drained.value):
                    await step()
        await FallingEdge(cpu_clock)
        dut.verified_release.value = 1
        await step()
        await FallingEdge(cpu_clock)
        dut.verified_release.value = 0
        for _ in range(400):
            await FallingEdge(cpu_clock)
            await Timer(1, unit='ns')
            if int(dut.cpu_request_active.value) and int(dut.unused_platform_ready.value):
                break
        else:
            raise AssertionError('no CPU fetch was pending for warm request')
        assert int(dut.cpu_run.value) == 1
        dut.stall_producers_stopped.value = 1
        await drive_warm(1)
        await Timer(1, unit='ns')
        assert int(dut.cpu_request_active.value) == 1
        for _ in range(20):
            await step()
            if int(dut.warm_host_status.value) == 1:
                break
        else:
            raise AssertionError('pending-traffic warm request not accepted')
        await FallingEdge(cpu_clock)
        await drive_warm(0)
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
        if warm_source is not None:
            Path('boot-warm-virtual-source.json').write_text(json.dumps(dict(
                source_class='simulation_only_virtual_cpu_registered_producer',
                period_ps=warm_source.contract.period_ps,
                first_cpu_edge_ps=warm_source.contract.first_rising_ps,
                records=warm_source.contract.records),indent=2)+'\n')
        dut._log.info('composed boot DMA first-retire PASS cycles=%d', cycles)
    finally:
        if clock is not None:
            clock.cancel()


@cocotb.test()
async def related_clock_contract(dut):
    """Independent timestamp/phase oracle; wrong-edge mutant must be rejected."""
    import json
    from pathlib import Path
    from cocotb.utils import get_sim_time
    for name in ('clk', 'dma_req_valid', 'dma_req_write', 'dma_req_address',
                 'dma_req_data', 'dma_req_mask', 'verified_release', 'boot_record_valid',
                 'boot_record_generation', 'boot_record_entry', 'boot_record_dtb',
                 'warm_request', 'stall_engine_ready', 'stall_producers_stopped'):
        getattr(dut,name).value=0
    dut.boot_serial_rx.value=1
    dut.rst.value=1
    await Timer(1,unit='ps')
    assert int(dut.fast_memory_enabled.value), 'clock contract requires fast fixture'
    bad=bool(int(dut.phase_mutant.value))
    previous_cpu=int(dut.fixture_cpu_clk.value)
    previous_mem=int(dut.fixture_mem_clk.value)
    cpu_edges,mem_edges,trace=[],[],[]
    rejected=False
    released=False
    try:
        for ns in range(1,321):
            # Deliberately sample1ps after each integral-ns scheduling boundary.
            await Timer(1,unit='ns')
            cpu=int(dut.fixture_cpu_clk.value)
            mem=int(dut.fixture_mem_clk.value)
            cpu_rise=cpu and not previous_cpu
            mem_rise=mem and not previous_mem
            cold=int(dut.fixture_cold_reset.value)
            trace.append(dict(time_ps=int(get_sim_time(unit='ps')),cpu=cpu,mem=mem,
                              cold=cold,last=int(dut.fixture_mem_last.value)))
            if mem_rise:
                mem_edges.append(ns)
            if cpu_rise:
                cpu_edges.append(ns)
                if not mem_rise:
                    if bad:
                        rejected=True
                        break
                    raise AssertionError(('CPU/memory rising edges not coincident',trace[-12:]))
            if ns==41:
                dut.rst.value=0
            if released:
                assert not cold, ('cold reset spontaneously reasserted',trace[-12:])
            elif not cold:
                assert cpu_rise, ('reset release not at CPU edge',trace[-12:])
                released=True
            # After cold release, phase3 is the fast period immediately before
            # the next aligned edge; post-edge phase0 is sampled as last0.
            if released and ns>141 and not bad:
                next_cpu_edge=20+40*(1+(ns-20)//40)
                assert int(dut.fixture_mem_last.value)==int(next_cpu_edge-ns<=10), ('phase prediction',ns,trace[-12:])
            previous_cpu,previous_mem=cpu,mem
        if bad:
            assert rejected, 'independent clock oracle admitted wrong-phase mutant'
        else:
            assert released
            assert all(b-a==40 for a,b in zip(cpu_edges,cpu_edges[1:])), cpu_edges
            assert all(b-a==10 for a,b in zip(mem_edges,mem_edges[1:])), mem_edges
            assert all(x in mem_edges for x in cpu_edges), (cpu_edges,mem_edges)
    finally:
        Path('related-clock-contract.json').write_text(json.dumps(dict(cpu_edges=cpu_edges,
            mem_edges=mem_edges,mutant=bad,rejected=rejected,trace=trace),indent=2)+'\n')


@cocotb.test()
async def related_reset_boundaries(dut):
    """Off-edge cold abort and release 1ps before/after coincident edges."""
    import json
    from pathlib import Path
    from cocotb.utils import get_sim_time
    for name in ('clk','dma_req_valid','dma_req_write','dma_req_address','dma_req_data',
                 'dma_req_mask','verified_release','boot_record_valid','boot_record_generation',
                 'boot_record_entry','boot_record_dtb','warm_request','stall_engine_ready',
                 'stall_producers_stopped'):
        getattr(dut,name).value=0
    dut.boot_serial_rx.value=1;dut.rst.value=1
    await Timer(1,unit='ps')
    assert int(dut.fast_memory_enabled.value) and not int(dut.phase_mutant.value)
    records=[]

    async def at(time_ps):
        delay=time_ps-int(get_sim_time(unit='ps'))
        assert delay>0
        await Timer(delay,unit='ps')

    try:
        # Includes an exactly coincident release scheduled 1ps after the HDL
        # edge has settled: explicit old-edge semantics, no delta-order guess.
        for index,offset in enumerate((-1,1,0,-1,1)):
            boundary=180000+index*240000
            asserted=boundary-53500
            await at(asserted)
            dut.rst.value=1
            await Timer(1,unit='ps')
            assert int(dut.fixture_cold_reset.value), 'off-edge async abort delayed to clock'
            assert not int(dut.dma_resp_valid.value) and not int(dut.cpu_run.value)
            release=boundary+offset
            await at(release)
            if offset==0:
                await Timer(1,unit='ps')
                release+=1  # settled coincident-edge release uses the next CPU edge
            dut.rst.value=0
            await Timer(1,unit='ps')
            assert int(dut.fixture_cold_reset.value), 'asynchronous release bypassed synchronizer'
            first=boundary if offset<0 else boundary+40000
            second=first+40000
            await at(first+1)
            assert int(dut.fixture_cold_reset.value), 'release before second CPU synchronizer edge'
            await at(second-1)
            assert int(dut.fixture_cold_reset.value), 'release before coincident CPU edge'
            await at(second+1)
            assert not int(dut.fixture_cold_reset.value), 'shared release missed second CPU edge'
            assert int(dut.fixture_cpu_clk.value) and int(dut.fixture_mem_clk.value)
            assert not int(dut.cpu_run.value) and int(dut.rst_func.value), 'raw fast boot run released CPU'
            records.append(dict(assert_ps=asserted,release_ps=release,first_cpu_ps=first,
                                shared_release_ps=second,offset_ps=offset))
    finally:
        Path('related-reset-boundaries.json').write_text(json.dumps(records,indent=2)+'\n')
