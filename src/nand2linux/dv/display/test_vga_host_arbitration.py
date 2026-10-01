"""Public bus/VGA contention: no false completion or held-word substitution."""
import cocotb
from cocotb.triggers import Timer
from .test_vga_bus import DEFAULTS

TEXT = 0x30001000
READ, WRITE = 1, 2


@cocotb.test()
async def vga_host_arbitration(dut):
    inputs = dict(DEFAULTS)
    cycles = 0

    async def edge(**changes):
        nonlocal cycles
        assert cycles < 2000
        inputs.update(changes)
        dut.clk.value = 0
        for key, value in inputs.items():
            getattr(dut, key).value = value
        await Timer(20, unit='ns')
        ready = int(dut.host_ready.value)
        dut.clk.value = 1
        await Timer(20, unit='ns')
        cycles += 1
        return ready, int(dut.host_status.value), int(dut.host_read_data.value), int(dut.read_data.value)

    await edge(rst=1)
    await edge(rst=0)
    previous, wanted, written = 0x444e4537, 0x7c383252, 0xdecafbad  # '7END', 'R28|'
    for offset, word in ((0, previous), (4, wanted), (8, 0)):
        await edge(valid=1, command=WRITE, address=TEXT+offset, write_data=word)
    assert (await edge(valid=0, host_command=READ, host_address=TEXT))[1:3] == (1, previous)
    await edge(host_command=0)
    dut._log.info('COLLISION witness: primed host word=0x%08x, request next=0x%08x while core writes third word', previous, wanted)
    # No host completion may be produced until the selected memory actually
    # accepts this address. The producer retains its request across not-ready.
    got = await edge(valid=1, command=WRITE, address=TEXT+8, write_data=written,
                     host_command=READ, host_address=TEXT+4)
    assert got[:3] == (0, 0, 0), ('false host completion on core-write collision', got)
    got = await edge(valid=0)
    assert got[:3] == (1, 1, wanted), ('stale previous word substituted', got)
    await edge(host_command=0)
    got = await edge(valid=1, command=READ, address=TEXT+8)
    held_response = got[3]  # read is in Q104; Q105 still owns older response
    # A Q104 core response held before Q105 alignment owns the VGA read latch even
    # when no current core request exists. Host must not overwrite that latch.
    for _ in range(3):
        got = await edge(valid=0, advance=0, host_command=READ, host_address=TEXT)
        assert got[:3] == (0, 0, 0) and got[3] == held_response, ('held core response changed', got)
    got = await edge(advance=1)
    assert got[:3] == (1, 1, previous) and got[3] == written, 'release lost Q104 read'
    await edge(host_command=0)
    # Same-address write/read contention returns the completed core write,
    # while a stalled core request cannot perform the write early.
    got = await edge(valid=1, advance=0, command=WRITE, address=TEXT+4,
                     write_data=0x11223344, host_command=READ, host_address=TEXT+4)
    assert got[:3] == (0, 0, 0)
    assert (await edge(advance=1))[:3] == (0, 0, 0)
    assert (await edge(valid=0))[:3] == (1, 1, 0x11223344)
    await edge(host_command=0)
    # Core VGA read also wins; the host gets its own different address later.
    got = await edge(valid=1, command=READ, address=TEXT,
                     host_command=READ, host_address=TEXT+4)
    assert got[:3] == (0, 0, 0)
    got = await edge(valid=0)
    assert got[:3] == (1, 1, 0x11223344) and got[3] == previous
    dut._log.info('VGA_HOST_ARBITRATION PASS cycles=%d core-write/core-read/stalled-response/same-address', cycles)
