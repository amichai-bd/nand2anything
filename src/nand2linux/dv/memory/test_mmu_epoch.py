"""800-cycle public-port cancellation/reissue matrix; no obsolete wait port."""
import os
from src.nand2linux.dv.memory.mmu_epoch_oracle import (
    CASES, FIELDS, POINTER, FRESH_LEAF, ROOT_ADDRESS, LEAF_ADDRESS,
    no_epoch_result, request, cancelled, fresh_result)

try:
    import cocotb
except ImportError:
    cocotb = None

if cocotb is not None:
    @cocotb.test()
    async def canonical_mmu_epoch(dut):
        from cocotb.triggers import Timer
        assert int(os.environ['DV_CLOCK_HZ']) == 25000000
        limit = int(os.environ['DV_MAX_CYCLES'])
        assert limit == 800 and int(os.environ['DV_SEED']) == 102
        cycles = 0
        for name in ('clk', 'rst', 'data_slot', 'start_data', 'start_fetch',
                     'flush', 'redirect', 'advance', 'retry', 'pte_data'):
            getattr(dut, name).value = 0

        def sample():
            return {name: int(getattr(dut, name).value) for name in FIELDS}

        async def step(**inputs):
            nonlocal cycles
            dut.clk.value = 0
            for name, value in inputs.items():
                getattr(dut, name).value = value
            await Timer(20, unit='ns')
            before = sample()  # actual offer at the accepting edge
            dut.clk.value = 1
            await Timer(20, unit='ns')
            cycles += 1
            assert cycles <= limit
            return before, sample()  # post-NBA outputs, not fabricated history

        harmless_reads = 0
        for fetch, level, cancel, stale in CASES:
            await step(rst=1, data_slot=0, start_data=0, start_fetch=0,
                       flush=0, redirect=0, advance=0, retry=0, pte_data=0)
            _, post = await step(rst=0, data_slot=not fetch)
            cancelled(post)
            _, post = await step(start_data=not fetch, start_fetch=fetch)
            request(post, ROOT_ADDRESS)
            pre, _ = await step(start_data=0, start_fetch=0, pte_data=0)
            request(pre, ROOT_ADDRESS)
            pre, _ = await step()  # E+1 response alignment, no second PTE offer
            no_epoch_result(pre); assert not pre['request_valid'], pre
            if level == 0:
                pre, _ = await step(pte_data=POINTER)  # registered, not yet decoded
                no_epoch_result(pre); assert not pre['request_valid'], pre
                pre, _ = await step(pte_data=0)  # decoded from the register
                request(pre, LEAF_ADDRESS)
                pre, _ = await step()  # align the level-zero response too
                no_epoch_result(pre); assert not pre['request_valid'], pre
            signal = 'flush' if cancel == 'flush_fill' else cancel
            if cancel == 'flush_fill':
                # The stale PTE is registered; its decode cycle would fill
                pre, _ = await step(pte_data=stale)
                no_epoch_result(pre); assert not pre['request_valid'], pre
                stale_in = 0
            else:
                stale_in = stale
            pre, post = await step(pte_data=stale_in, **{signal: 1})
            # Redirect may leave a harmless same-cycle PTE read admitted.
            # Flush/retry withdraw it; cold reset has synchronous priority.
            if cancel in ('flush', 'flush_fill', 'retry'):
                assert not pre['request_valid'], pre
            if cancel == 'redirect' and pre['request_valid']:
                request(pre, LEAF_ADDRESS)
                harmless_reads += 1
            cancelled(post)
            # No request grant, but data_slot remains asserted to expose an
            # incorrectly filled D-TLB. Fetch.ready exposes an I-TLB/fault leak.
            for poison in (stale, 0):
                _, post = await step(pte_data=poison, **{signal: 0})
                cancelled(post)

            # Identical VA and root, now a distinct valid physical leaf. A
            # poisoned stale hit must not bypass these two fresh public reads.
            _, post = await step(start_data=not fetch, start_fetch=fetch, pte_data=0)
            no_epoch_result(post); request(post, ROOT_ADDRESS)
            pre, _ = await step(start_data=0, start_fetch=0)
            request(pre, ROOT_ADDRESS)
            pre, _ = await step()
            no_epoch_result(pre); assert not pre['request_valid'], pre
            pre, _ = await step(pte_data=POINTER)
            no_epoch_result(pre); assert not pre['request_valid'], pre
            pre, _ = await step(pte_data=0)
            request(pre, LEAF_ADDRESS)
            pre, _ = await step()
            no_epoch_result(pre); assert not pre['request_valid'], pre
            _, post = await step(pte_data=FRESH_LEAF)
            no_epoch_result(post)
            _, post = await step(pte_data=0)  # the registered leaf answers
            fresh_result(post, fetch)
            for _ in range(2):
                _, post = await step(pte_data=0)
                fresh_result(post, fetch)
            await step(advance=1)
            dut._log.info('MMU epoch case fetch=%d level=%d cancel=%s stale=%08x fresh=80009000',
                          fetch, level, cancel, stale)
        # A response cycle only registers the PTE: no level-0 read is offered
        # there, so a redirect at a response boundary admits none
        assert harmless_reads == 0
        dut._log.info('MMU_EPOCH_PASS seed=102 cases=%d harmless_reads=%d cycles=%d limit=%d',
                      len(CASES), harmless_reads, cycles, limit)
