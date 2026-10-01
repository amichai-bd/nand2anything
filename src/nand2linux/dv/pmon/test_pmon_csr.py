"""Edge-level counter oracle driven only through the public CSR contract."""
import cocotb
from cocotb.triggers import Timer

MASK64 = (1 << 64) - 1


class Bench:
    def __init__(self, dut):
        self.d = dut
        self.count = [0] * 7
        self.select = [0] * 7
        self.inhibit = 0
        self.edge = 0

    async def tick(self, *, events=0, req=None, retire=None, trap=False, mret=False):
        d = self.d
        d.clk.value = 0
        d.events.value = events
        d.req_valid.value = req is not None
        d.req_write.value = req is not None and req[1] is not None
        d.addr.value = req[0] if req else 0
        d.wdata.value = req[1] if req and req[1] is not None else 0
        d.op.value = req[2] if req and len(req) == 3 else (1 if req and req[1] is not None else 2)
        d.retire_valid.value = retire is not None
        d.retire_trap.value = trap
        d.retire_write.value = retire is not None and retire[0] is not None
        d.retire_addr.value = retire[0] if retire and retire[0] is not None else 0
        d.retire_wdata.value = retire[1] if retire and retire[0] is not None else 0
        d.do_mret.value = mret
        await Timer(20, unit='ns')
        observed = (int(d.rdata.value), int(d.legal_wdata.value), int(d.illegal.value))
        old = self.count.copy()
        for i in (0, 2, 3, 4, 5, 6):
            occurrence = i == 0 or (i == 2 and retire is not None and not trap)
            if i >= 3:
                occurrence = self.select[i] != 0 and bool(events & (1 << (35-self.select[i])))
            if not (self.inhibit & (1 << i)) and occurrence:
                self.count[i] = (old[i] + 1) & MASK64
        if retire and retire[0] is not None:
            addr, value = retire
            if addr == 0x320:
                self.inhibit = value & 0x7d
            elif 0x323 <= addr <= 0x326:
                self.select[addr - 0x320] = value if value <= 35 else 0
            elif (addr & 0xf60) == 0xb00 and (addr & 31) in (0, 2, 3, 4, 5, 6):
                i = addr & 31
                shift = 32 if addr & 0x80 else 0
                mask = 0xffffffff << shift
                self.count[i] = (old[i] & ~mask) | (value << shift)
        d.clk.value = 1
        await Timer(20, unit='ns')
        d.clk.value = 0
        self.edge += 1
        assert self.edge < 10000
        return observed

    async def write(self, addr, value, *, events=0, op=1):
        _, legal, illegal = await self.tick(events=events, req=(addr, value, op))
        assert not illegal, (hex(addr), illegal)
        await self.tick(events=events, retire=(addr, legal))
        return legal

    async def read(self, addr, expected=None, denied=False):
        got, _, illegal = await self.tick(req=(addr, None))
        assert bool(illegal) == denied, (hex(addr), illegal, denied)
        if expected is not None:
            assert got == expected, (self.edge, hex(addr), got, expected)
        return got

    async def check(self):
        for i in (0, 2, 3, 4, 5, 6):
            for base, shift in ((0xb00, 0), (0xb80, 32), (0xc00, 0), (0xc80, 32)):
                expected = (self.count[i] >> shift) & 0xffffffff
                await self.read(base + i, expected)


@cocotb.test()
async def pmon_csr(dut):
    b = Bench(dut)
    dut.rst.value = 1
    await b.tick()
    dut.rst.value = 0
    b.count = [0] * 7
    await b.check()
    # Exact mask and direct four-counter OpenSBI width/discovery protocol.
    assert await b.write(0x320, 0xffffffff) == 0x7d
    await b.read(0x320, 0x7d)
    for i in range(3, 32):
        old = await b.read(0xb00+i)
        await b.write(0xb00+i, 1)
        probe = await b.read(0xb00+i)
        assert probe == (1 if i <= 6 else 0)
        await b.write(0xb00+i, old)
        await b.write(0xb00+i, 0xffffffff)
        await b.write(0xb80+i, 0xffffffff)
        await b.read(0xb00+i, 0xffffffff if i <= 6 else 0)
        await b.read(0xb80+i, 0xffffffff if i <= 6 else 0)
        await b.write(0x320+i, 35)
        await b.read(0x320+i, 35 if i <= 6 else 0)
    # All enum selections on all four slots; held/consecutive/overlapping inputs.
    for event in range(36):
        for i in range(3, 7):
            await b.write(0x320+i, event)
            await b.write(0xb00+i, 0xfffffffe)
            await b.write(0xb80+i, 0xffffffff)
        await b.write(0x320, 0)
        for events in (0, (1 << (35-event)) if event else 0,
                       1 << (35-(event % 35 + 1)), (1 << 35)-1,
                       (1 << 35)-1, 0, (1 << 35)-1):
            await b.tick(events=events, retire=(None, 0))
        # Stop edge counts using old enable; sustained events after stop do not.
        await b.write(0x320, 0x7d, events=(1 << 35)-1)
        await b.tick(events=(1 << 35)-1)
        await b.check()
    # Independent selectors and write precedence while counting.
    for i in range(3, 7):
        await b.write(0x320+i, i)
    await b.write(0x320, 0)
    for event in (3, 4, 4, 6, 5, 3):
        await b.tick(events=1 << (35-event), retire=(None, 0))
    await b.write(0x323, 5, events=1 << (35-3))
    await b.tick(events=1 << (35-5))
    await b.write(0xb03, 0xffffffff, events=(1 << 35)-1)
    await b.write(0xb83, 0xffffffff, events=(1 << 35)-1)
    await b.tick(events=(1 << 35)-1)
    await b.check()
    # Invalid selectors WARL zero, not a masked alias; set/clear operate read value.
    for value in (36, 63, 64, 0x80000001, 0xffffffff):
        assert await b.write(0x323, value) == 0
        await b.read(0x323, 0)
    await b.write(0x323, 3)
    await b.write(0x323, 4, op=2)
    await b.read(0x323, 7)
    await b.write(0x323, 2, op=3)
    await b.read(0x323, 5)
    # Fixed counter self-write priority, nontrap retirement and trap exclusion.
    await b.write(0xb02, 0xfffffffe)
    await b.write(0xb82, 0xffffffff)
    await b.tick(retire=(None, 0), trap=True)
    await b.tick(retire=(None, 0))
    await b.tick(retire=(None, 0))
    await b.check()
    # Permission bits are independent of inhibition; unimplemented bits RAZ/WI.
    assert await b.write(0x306, 0xffffffff) == 0x7f
    assert await b.write(0x106, 0xffffffff) == 0x7f
    await b.read(0x306, 0x7f)
    await b.read(0x106, 0x7f)
    # Encoded read-only aliases, missing selector-high extension.
    for addr in (0xc03, 0xc83, 0x723):
        _, _, illegal = await b.tick(req=(addr, 1))
        assert illegal
    # Illegal access traps to M; remain in M here before testing lower modes.
    for privilege in (1, 0):
        await b.write(0x300, privilege << 11)
        await b.tick(mret=True)
        assert int(dut.priv.value) == privilege
        await b.read(0xc03, b.count[3] & 0xffffffff)
        await b.read(0xc83, b.count[3] >> 32)
        await b.read(0xc07, denied=True)  # traps back to M
        assert int(dut.priv.value) == 3
    await b.write(0x306, 0)
    await b.write(0x300, 1 << 11)
    await b.tick(mret=True)
    await b.read(0xc03, denied=True)
    await b.write(0x306, 0x7f)
    await b.write(0x106, 0)
    await b.write(0x300, 0)
    await b.tick(mret=True)
    await b.read(0xc03, denied=True)
    dut._log.info('PMON_CSR PASS edges=%d selectors=36 slots=4', b.edge)
