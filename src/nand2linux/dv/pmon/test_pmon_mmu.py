"""Known Sv32 transaction sequences distinguish logical misses from retries."""
import cocotb
from cocotb.triggers import Timer
from src.nand2linux.dv.memory.mmu_epoch_oracle import POINTER, FRESH_LEAF


@cocotb.test()
async def pmon_mmu(dut):
    cycles = 0
    counts = {i: 0 for i in range(20, 27)}
    for name in ('clk', 'rst', 'data_slot', 'start_data', 'start_fetch', 'flush',
                 'redirect', 'advance', 'retry', 'pte_data'):
        getattr(dut, name).value = 0

    async def tick(**kw):
        nonlocal cycles
        dut.clk.value = 0
        for name, value in kw.items():
            getattr(dut, name).value = value
        await Timer(20, unit='ns')
        events = int(dut.pmon_events.value)
        if not int(dut.rst.value):
            for i in counts:
                counts[i] += (events >> (35-i)) & 1
        dut.clk.value = 1
        await Timer(20, unit='ns')
        cycles += 1
        assert cycles < 512
        return events

    async def reset(fetch):
        await tick(rst=1, data_slot=not fetch, start_data=0, start_fetch=0,
                   flush=0, redirect=0, advance=0, retry=0, pte_data=0)
        await tick(rst=0)
        for i in counts:
            counts[i] = 0

    async def start(fetch):
        await tick(start_data=not fetch, start_fetch=fetch)
        assert int(dut.request_valid.value)
        await tick(start_data=0, start_fetch=0)
        await tick()  # accepted root read E -> response after E+1

    for fetch in (False, True):
        access, miss = (20, 21) if fetch else (22, 23)
        await reset(fetch)
        await start(fetch)
        # First root PTE cache miss cancels physical attempt, same logical access.
        await tick(retry=1)
        await tick(retry=0)
        await start(fetch)
        await tick(pte_data=POINTER)  # registered
        await tick(pte_data=0)  # decoded: the level-zero read is issued
        await tick()  # level-zero response alignment
        # Second-level cache miss retries again; still the same logical miss.
        await tick(retry=1)
        await tick(retry=0, pte_data=0)
        await start(fetch)
        await tick(pte_data=POINTER)  # registered
        await tick(pte_data=0)  # decoded: the level-zero read is issued
        await tick()  # level-zero response alignment
        await tick(pte_data=FRESH_LEAF)
        await tick(pte_data=0)
        await tick(advance=1)
        await tick(advance=0)
        assert counts[miss] == counts[access] == 1, counts
        assert counts[24] == 3 and counts[26] == 2, counts
        # root retry 3 + leaf retry 6 + successful walk 7 (a decode cycle per PTE)
        assert counts[25] == 16, counts
        # A new access hits the filled entry; no new walk or miss.
        await tick(advance=1)
        await tick(advance=0)
        assert counts[access] == 2 and counts[miss] == 1, counts
        # Flush defines a new translation epoch even for the same virtual address.
        await tick(flush=1)
        await tick(flush=0)
        await start(fetch)
        await tick(pte_data=0)  # invalid root -> page fault, not a TLB fill
        await tick(advance=1)
        await tick(advance=0)
        assert counts[miss] == 2 and counts[24] == 4, counts
        # A denied matching leaf counts as an access rather than a miss; detailed
        # permission vectors remain owned by canonical trap/translation tests.
        if fetch:
            await tick(flush=1)
            await tick(flush=0)
            await start(True)
            await tick(redirect=1)
            await tick(redirect=0)
            await start(True)
            assert counts[miss] == 4, counts
    dut._log.info('PMON_MMU PASS cycles=%d logical misses/retries/flush/redirect', cycles)
