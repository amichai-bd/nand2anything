"""Selective TLB invalidation on n2l_tlb's public ports (platform/MAS.md
"TLB invalidation", platform/DV.md "Selective TLB invalidation").

Directed cases state their expected hits explicitly; a seeded random stream
is then scoreboarded every cycle against tlb_model.TlbModel (hit, PPN,
megapage, flags). The same stream must expose both rejected mutations of
the model (no address match, no G filter), so the stimulus can see them.
"""
import os
import random

from src.nand2linux.dv.ls.tlb_model import ENTRIES, Entry, Inval, TlbModel

try:
    import cocotb
except ImportError:
    cocotb = None

V, R, W, X, G, A, D = 1, 2, 4, 8, 32, 64, 128
LEAF = V | R | W | X | A | D
MEGA_SPAN = 1 << 10

# sfence.vma forms by register index, and the satp write (MAS.md table)
ALL = Inval(by_addr=False, nonglobal_only=False)
ASID = Inval(by_addr=False, nonglobal_only=True)        # x0, rs2 and satp write


def addr(vpn):
    return Inval(by_addr=True, nonglobal_only=False, vpn=vpn)


def addr_asid(vpn):
    return Inval(by_addr=True, nonglobal_only=True, vpn=vpn)


def page(vpn, ppn, g=False):
    return Entry(vpn, ppn, False, LEAF | (G if g else 0))


def mega(vpn1, ppn1, g=False):
    return Entry(vpn1 << 10, ppn1 << 10, True, LEAF | (G if g else 0))


def random_stream(rng, cycles):
    """(inval, fill, lookup_vpn) per cycle over a small VPN space, so fills
    overlap, megapages cover pages, and requests hit live entries."""
    ops = []
    for _ in range(cycles):
        vpn = rng.randrange(4) << 10 | rng.randrange(32)
        inval = fill = None
        if rng.random() < 0.04:
            inval = Inval(rng.random() < 0.6, rng.random() < 0.5,
                          rng.randrange(4) << 10 | rng.randrange(32))
        if rng.random() < 0.40:
            m = rng.random() < 0.2
            fvpn = rng.randrange(4) << 10 | (0 if m else rng.randrange(32))
            fill = Entry(fvpn, rng.getrandbits(20) & ~(0x3ff if m else 0), m,
                         LEAF | (G if rng.random() < 0.4 else 0))
        ops.append((inval, fill, vpn))
    return ops


def replay(model, ops):
    out = []
    for inval, fill, vpn in ops:
        out.append(model.lookup(vpn, inval))
        model.step(inval, fill)
    return out


if cocotb is not None:
    @cocotb.test()
    async def tlb_selective_inval(dut):
        from cocotb.triggers import Timer
        assert int(os.environ['DV_CLOCK_HZ']) == 25000000
        limit = int(os.environ['DV_MAX_CYCLES'])
        seed = int(os.environ['DV_SEED'])
        cycles = 0
        model = TlbModel()

        def drive(inval=None, fill=None, vpn=0):
            dut.inval_valid.value = inval is not None
            dut.inval_by_addr.value = bool(inval and inval.by_addr)
            dut.inval_nonglobal.value = bool(inval and inval.nonglobal_only)
            dut.inval_vpn.value = inval.vpn if inval else 0
            dut.fill_valid.value = fill is not None
            dut.fill_vpn.value = fill.vpn if fill else 0
            dut.fill_ppn.value = fill.ppn if fill else 0
            dut.fill_megapage.value = bool(fill and fill.megapage)
            dut.fill_flags.value = fill.flags if fill else 0
            dut.lookup_vpn.value = vpn
            dut.lookup_event.value = 1

        async def cycle(inval=None, fill=None, vpn=0):
            """Drive one cycle, check its answer against the model, take the edge."""
            nonlocal cycles
            dut.clk.value = 0
            drive(inval, fill, vpn)
            await Timer(20, unit='ns')
            got = (bool(int(dut.match.value)),)
            if got[0]:
                got += (int(dut.ppn.value), bool(int(dut.megapage.value)), int(dut.flags.value))
            else:
                got += (None, None, None)
            want = model.lookup(vpn, inval)
            assert got == want, (cycles, vpn, inval, fill, got, want)
            dut.clk.value = 1
            await Timer(20, unit='ns')
            model.step(inval, fill)
            cycles += 1
            assert cycles <= limit, cycles
            return got[0]

        async def reset():
            dut.rst.value = 1
            drive()
            await Timer(1, unit='ns')
            dut.clk.value = 0
            await Timer(20, unit='ns')
            dut.clk.value = 1
            await Timer(20, unit='ns')
            dut.rst.value = 0
            model.reset()

        async def hits(*vpns):
            return tuple([await cycle(vpn=v) for v in vpns])

        async def load(*entries):
            for e in entries:
                await cycle(fill=e)

        dut.clk.value = 0
        await reset()

        # Probe pages: P (4 KiB, non-G), Q (4 KiB, G), and a non-G megapage M
        # whose region holds the probed page C; other regions stay untouched
        P, Q, C = 0x00001, 0x00002, (3 << 10) | 7
        set1 = (page(P, 0x11111), page(Q, 0x22222, g=True), mega(3, 0x155))

        async def fresh():
            await reset()
            await load(*set1)
            assert await hits(P, Q, C) == (True, True, True)

        # sfence.vma x0, x0: everything, global included
        await fresh()
        assert not await cycle(inval=ALL, vpn=Q)            # request cycle: miss
        assert await hits(P, Q, C) == (False, False, False)
        # sfence.vma rs1, x0: only the mapping covering rs1, G or not; a
        # megapage covering the address goes, a 4 KiB neighbour stays
        await fresh()
        await cycle(inval=addr(C))
        assert await hits(P, Q, C, (3 << 10) | 1) == (True, True, False, False)
        await fresh()
        await cycle(inval=addr(Q))
        assert await hits(P, Q, C) == (True, False, True)
        await fresh()
        await cycle(inval=addr(0x00003))                    # unmapped page: nothing
        assert await hits(P, Q, C) == (True, True, True)
        # sfence.vma x0, rs2 (and a satp write): every non-global entry
        await fresh()
        await cycle(inval=ASID)
        assert await hits(P, Q, C) == (False, True, False)
        # sfence.vma rs1, rs2: the covering mapping only if it is not global
        await fresh()
        await cycle(inval=addr_asid(Q))
        assert await hits(P, Q, C) == (True, True, True)
        await cycle(inval=addr_asid(P))
        assert await hits(P, Q, C) == (False, True, True)
        await cycle(inval=addr_asid(C))
        assert await hits(P, Q, C) == (False, True, False)
        # Global megapage across a satp write survives; a 4 KiB global page
        # inside a non-global megapage region is a separate mapping
        await reset()
        await load(mega(1, 0x0aa, g=True), page(P, 0x33333))
        await cycle(inval=ASID)
        assert await hits((1 << 10) | 5, P) == (True, False)
        # The request cycle answers a miss even for an entry it keeps (the
        # registered request's T+1: no stale hit before the kill lands), and
        # the next cycle answers the kept entries again
        await fresh()
        assert not await cycle(inval=addr(P), vpn=P)
        assert not await cycle(vpn=P)
        await fresh()
        assert not await cycle(inval=addr(P), vpn=Q)
        assert await cycle(vpn=Q)
        # A request in the cycle a fill lands wins: the fill is lost, the
        # form drops what it selects, and the next lookup misses the page
        await fresh()
        await cycle(inval=addr(0x00005), fill=page(0x00005, 0x44444))
        assert await hits(0x00005, P, Q, C) == (False, True, True, True)
        await fresh()
        await cycle(inval=addr(P), fill=page(0x00006, 0x55555))
        assert await hits(0x00006, P, Q) == (False, False, True)
        # Capacity: ENTRIES distinct pages all hit; each further fill evicts
        # the round-robin victim in entry order (0, 1, ...), never a page
        # filled later
        await reset()
        pages = [0x00100 + i for i in range(ENTRIES + 2)]
        await load(*[page(v, 0x10000 + v) for v in pages[:ENTRIES]])
        assert await hits(*pages[:ENTRIES]) == (True,) * ENTRIES
        await load(page(pages[ENTRIES], 0x20000))
        assert await hits(pages[0], *pages[1:ENTRIES + 1]) == (False,) + (True,) * ENTRIES
        await load(page(pages[ENTRIES + 1], 0x20001))
        assert await hits(pages[1], *pages[2:ENTRIES + 2]) == (False,) + (True,) * ENTRIES
        # An invalidated slot is refilled before the round-robin victim
        await cycle(inval=addr(pages[5]))
        await load(page(pages[0], 0x20002))
        assert await hits(pages[0], pages[2], pages[ENTRIES + 1]) == (True, True, True)
        directed = cycles

        # Seeded random stream, scoreboarded every cycle
        await reset()
        rng = random.Random(seed)
        ops = random_stream(rng, limit - cycles - 8)
        for inval, fill, vpn in ops:
            await cycle(inval, fill, vpn)
        # The same stream separates both rejected mutations from the reference
        good = replay(TlbModel(), ops)
        for mutation in ({'address_match': False}, {'global_filter': False}):
            assert replay(TlbModel(**mutation), ops) != good, mutation
        dut._log.info('TLB_INVAL_PASS entries=%d seed=%d directed_cycles=%d random_cycles=%d '
                      'requests=%d fills=%d limit=%d', ENTRIES, seed, directed, len(ops),
                      sum(i is not None for i, _, _ in ops),
                      sum(f is not None for _, f, _ in ops), limit)
