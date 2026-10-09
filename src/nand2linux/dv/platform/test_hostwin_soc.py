"""Shared host window and mailbox at SoC level (hostbridge/HAS.md "Shared window", "Mailbox").

The whole n2l_soc under the halt fixture, the CPU held in halt on a one-instruction loop, the external
host port driven directly: a host WRITE into the window lands and reads back through the same port
(byte lanes honoured), a host WRITE into RAM is still ERROR (the rule n2l_host_write_rejection pins),
a mailbox commit raises PLIC source 3 (read back through the PLIC pending word by the host) and the
mailbox registers read what the host wrote; the window's last word is reachable, the byte after the
window is unmapped (ERROR).
"""
import os
import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, ReadOnly, Timer
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source
from .linux_driver import initialize, load_words
from ..reset import rv32_words as rv

HOSTWIN, HOSTWIN_SIZE = 0x2001_0000, 0x1_0000
MAILBOX = 0x2000_0200
PLIC_PENDING = 0x0C00_1000
RAM = 0x8000_1000
READ, WRITE = 1, 2
DONE, ERROR = 1, 2


class Host:
    def __init__(self, dut):
        self.dut = dut
        self.cycles = 0

    async def edge(self):
        await FallingEdge(self.dut.clk)
        await Timer(1, unit='ns')
        await ReadOnly()
        await RisingEdge(self.dut.clk)
        await ReadOnly()
        self.cycles += 1
        assert self.cycles < 16000
        return int(self.dut.host_status.value), int(self.dut.host_read_data.value)

    async def drive(self, **values):
        if values.get('rst')==1:
            await Timer(1,unit='ps')
            self.dut.rst.value=1
        source={key:value for key,value in values.items() if key in
                ('halt','host_cmd','host_address','host_data','host_mask')}
        if source:await launch_cpu_source(self.dut,**source)
        other={key:value for key,value in values.items() if key not in source}
        if other:
            await Timer(1,unit='ns')
            for key,value in other.items():getattr(self.dut,key).value=value

    async def op(self, cmd, address, data=0, mask=15):
        """One host command held until its DONE/ERROR, then withdrawn; returns (status, word)."""
        await self.drive(host_cmd=cmd, host_address=address, host_data=data, host_mask=mask)
        for _ in range(200):
            status, value = await self.edge()
            if status:
                await self.drive(host_cmd=0)
                await self.edge()
                return status, value
        raise AssertionError(f'no host response to cmd {cmd} at {address:#x}')

    async def write(self, address, data, mask=15):
        return await self.op(WRITE, address, data, mask)

    async def read(self, address):
        return await self.op(READ, address)


@cocotb.test()
async def hostwin_soc_contract(dut):
    assert int(os.environ['DV_CLOCK_HZ']) == 25000000
    await initialize(dut)
    # The hart's program: wait for the mailbox commit, then exercise the core side of the window
    # and acknowledge (register numbers are x5..x10)
    program = [rv.lui(5, HOSTWIN >> 12), rv.lui(6, MAILBOX >> 12), rv.addi(6, 6, MAILBOX & 0xFFF),
               rv.lw(7, 6, 4), rv.beq(7, 0, -4),                 # spin on STATUS.pending
               rv.lui(8, 0x600D0), rv.addi(8, 8, 1),             # 0x600D0001
               rv.sw(8, 5, 0x80),                                 # core write into the window
               rv.lw(9, 5, 0x40), rv.sw(9, 5, 0x84),              # read the host's word, echo it
               rv.lw(10, 6, 8), rv.sw(10, 6, 0x10),               # SEQ; a core write to SIZE is ignored
               rv.sw(10, 6, 0xC),                                 # ACK the consumed SEQ
               rv.jal(0, 0)]
    await load_words(dut, program)
    await launch_cpu_source(dut,halt=1)
    host = Host(dut)
    for _ in range(20):
        await host.edge()

    # 1. Window: a full-word write lands, lanes are honoured, the last word is reachable, past it is unmapped
    assert await host.write(HOSTWIN + 0x40, 0xCAFEBABE) == (DONE, 0)
    assert await host.read(HOSTWIN + 0x40) == (DONE, 0xCAFEBABE)
    assert await host.write(HOSTWIN + 0x40, 0x00001234, mask=0x3) == (DONE, 0)
    assert await host.read(HOSTWIN + 0x40) == (DONE, 0xCAFE1234)
    assert await host.write(HOSTWIN + HOSTWIN_SIZE - 4, 0x55AA55AA) == (DONE, 0)
    assert await host.read(HOSTWIN + HOSTWIN_SIZE - 4) == (DONE, 0x55AA55AA)
    assert (await host.write(HOSTWIN + HOSTWIN_SIZE, 1))[0] == ERROR
    assert (await host.read(HOSTWIN + HOSTWIN_SIZE))[0] == ERROR

    # 2. RAM keeps refusing host writes (no host SDRAM writer), any mask
    for mask in (0xF, 0x1, 0x0):
        assert (await host.write(RAM, 0xDEADBEEF, mask))[0] == ERROR, mask

    # 3. Mailbox: capability, a described drop, the commit raises PLIC source 3
    assert await host.read(MAILBOX) == (DONE, 0x4D420100)
    assert await host.read(PLIC_PENDING) == (DONE, 0)
    for off, word in ((0x10, 0x100), (0x14, 0x40), (0x20, 0x6C6C6568), (0x24, 0x6F), (0x40, 0x01020304)):
        assert await host.write(MAILBOX + off, word) == (DONE, 0)
    assert await host.read(MAILBOX + 4) == (DONE, 0)                      # STATUS: nothing pending yet
    assert await host.write(MAILBOX + 8, 7) == (DONE, 0)                  # SEQ = 7: the commit
    assert await host.read(MAILBOX + 4) == (DONE, 1)
    assert await host.read(MAILBOX + 8) == (DONE, 7)
    assert await host.read(MAILBOX + 0x14) == (DONE, 0x40)
    assert await host.read(MAILBOX + 0x24) == (DONE, 0x6F)
    assert await host.read(MAILBOX + 0x40) == (DONE, 0x01020304)
    assert await host.read(PLIC_PENDING) == (DONE, 1 << 3), 'mailbox commit did not reach PLIC source 3'
    # The host cannot acknowledge (ACK is the core's word): a host ACK write changes nothing
    assert await host.write(MAILBOX + 0xC, 7) == (DONE, 0)
    assert await host.read(MAILBOX + 4) == (DONE, 1)

    # 4. Core side: release the hart; it writes the window, reads the host's word back, acks the
    #    commit; its write to SIZE is ignored
    await host.drive(halt=0)
    while host.cycles < 14000:                    # SDRAM initialisation and the first fetches take a few thousand cycles
        for _ in range(20):
            await host.edge()
        status, value = await host.read(MAILBOX + 4)
        if status == DONE and value == 0:
            break
    dut._log.info('after release: cycles=%d retire_count=%d halted=%d', host.cycles, int(dut.retire_count.value), int(dut.halted.value))
    assert await host.read(MAILBOX + 4) == (DONE, 0), 'core ACK did not clear pending'
    assert await host.read(PLIC_PENDING) == (DONE, 0), 'PLIC source 3 still pending after the core ACK'
    assert await host.read(HOSTWIN + 0x80) == (DONE, 0x600D0001), 'core write did not land'
    assert await host.read(HOSTWIN + 0x84) == (DONE, 0xCAFE1234), 'core did not read the host word'
    assert await host.read(MAILBOX + 0x10) == (DONE, 0x100), 'core write to SIZE was not ignored'
    assert await host.read(MAILBOX + 8) == (DONE, 7)
    dut._log.info('HOSTWIN_SOC PASS cycles=%d', host.cycles)
