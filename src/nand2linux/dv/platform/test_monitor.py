"""Bare-metal bring-up monitor on the canonical SoC (#171, wiki/src/nand2linux/monitor/DV.md).

The committed build tool compiles `sw/monitor` at test time with the pinned toolchain (the same bytes
the board loader ships; digest recorded in the log and the witness), the halt fixture loads it at the
firmware base behind a four-word reset trampoline that reproduces the boot ROM's `G` contract, and
the test drives only public ports: it collects the 16550 report from `tx_valid/tx_byte`, feeds one
UART byte through `rx_valid/rx_byte` during the `uart` check, lands one host drop through the shared
window and mailbox before releasing the hart (the `mailbox` check verifies and ACKs it) and a second
one while the monitor idles (`DROP`/`ACK` lines, STATUS.pending back to 0). Oracle: the exact check
list in order, every line PASS, `SUMMARY pass=9 fail=0`, the REPORT digest recomputed from the lines,
the build digest in the banner equal to the one the tool recorded, and a cycle bound. The check list,
echo byte and digest rule come from `tools/n2l_monitor_report.py`, the same oracle the console loader
applies to the board's report, and the collected lines are also judged by its `parse`.
"""
import hashlib
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, ReadOnly, Timer

from src.nand2linux.tools import n2l_monitor_build as monitor_build
from src.nand2linux.tools import n2l_monitor_report as report_lib
from .linux_driver import initialize, load_hex

CHECKS = report_lib.CHECKS
HOSTWIN, MAILBOX = 0x2001_0000, 0x2000_0200
STATUS, SEQ, SIZE, OFFSET, NAME, SHA256 = 0x4, 0x8, 0x10, 0x14, 0x20, 0x40
READ, WRITE, DONE = 1, 2, 1
ECHO_BYTE, IDLE_BYTE = report_lib.ECHO_BYTE, ord('k')
DROPS = ({'name': 'hello.txt', 'offset': 0x0, 'seq': 1, 'data': b'hello from the host bridge\n'},
         {'name': 'second.bin', 'offset': 0x100, 'seq': 2, 'data': bytes(range(256)) * 3 + b'tail'})
POLL = 500   # clocks between line-buffer polls


class Console:
    """Collect every console byte the SoC emits (FAST TX may emit on consecutive clocks)."""
    def __init__(self, dut):
        self.dut, self.raw, self.lines, self.partial = dut, bytearray(), [], bytearray()
        self.stamps = []   # (cycle, line) at each line end, for the witness

    def text_lines(self):
        """Non-empty lines: the monitor opens with CR LF so the banner starts on a fresh console line."""
        return [line for line in self.lines if line]

    async def run(self):
        d = self.dut
        while True:
            await RisingEdge(d.tx_valid)
            while True:
                await ReadOnly()
                if not int(d.tx_valid.value):
                    break
                byte = int(d.tx_byte.value)
                self.raw.append(byte)
                if byte == 0x0a:
                    self.lines.append(self.partial.decode('ascii', 'replace').rstrip('\r'))
                    self.stamps.append((int(d.cycles.value), self.lines[-1]))
                    self.partial = bytearray()
                else:
                    self.partial.append(byte)
                await RisingEdge(d.clk)


class Host:
    """External host port: one command held until DONE/ERROR, then withdrawn."""
    def __init__(self, dut):
        self.dut = dut

    async def op(self, cmd, address, data=0, mask=15):
        d = self.dut
        await FallingEdge(d.clk)
        d.host_cmd.value, d.host_address.value, d.host_data.value, d.host_mask.value = cmd, address, data, mask
        for _ in range(400):
            await RisingEdge(d.clk)
            await ReadOnly()
            status, value = int(d.host_status.value), int(d.host_read_data.value)
            if status:
                await FallingEdge(d.clk)
                d.host_cmd.value = 0
                await RisingEdge(d.clk)
                assert status == DONE, f'host cmd {cmd} at {address:#x}: status {status}'
                return value
        raise AssertionError(f'no host response to cmd {cmd} at {address:#x}')

    async def write(self, address, data, mask=15):
        await self.op(WRITE, address, data, mask)

    async def read(self, address):
        return await self.op(READ, address)

    async def drop(self, spec):
        """Write the file into the window, describe it, commit SEQ (hostbridge/HAS.md "Mailbox")."""
        data = spec['data']
        for i in range(0, len(data), 4):
            chunk = data[i:i + 4].ljust(4, b'\0')
            await self.write(HOSTWIN + spec['offset'] + i, int.from_bytes(chunk, 'little'))
        digest = hashlib.sha256(data).digest()
        await self.write(MAILBOX + SIZE, len(data))
        await self.write(MAILBOX + OFFSET, spec['offset'])
        name = spec['name'].encode().ljust(32, b'\0')
        for w in range(8):
            await self.write(MAILBOX + NAME + 4 * w, int.from_bytes(name[4 * w:4 * w + 4], 'little'))
            await self.write(MAILBOX + SHA256 + 4 * w, int.from_bytes(digest[4 * w:4 * w + 4], 'little'))
        assert await self.read(MAILBOX + STATUS) == 0
        await self.write(MAILBOX + SEQ, spec['seq'])
        assert await self.read(MAILBOX + STATUS) == 1


async def send_byte(dut, byte):
    await FallingEdge(dut.clk)
    dut.rx_byte.value = byte
    dut.rx_valid.value = 1
    await FallingEdge(dut.clk)
    dut.rx_valid.value = 0


async def wait_for(dut, console, predicate, limit, what):
    while not predicate():
        assert int(dut.cycles.value) < limit, f'cycle bound {limit} before {what}; lines so far: {console.lines}'
        await ClockCycles(dut.clk, POLL)


report_digest = report_lib.report_digest   # every report line (banner, checks, SUMMARY) with a bare LF; echo lines excluded


@cocotb.test(timeout_time=30_000_000 * 40, timeout_unit='ns')
async def monitor_smoke(dut):
    assert (int(os.environ['DV_CLOCK_HZ']), int(os.environ['DV_SEED'])) == (25000000, 171)
    limit = int(os.environ['DV_MAX_CYCLES'])
    # A fresh build directory per run; earlier runs' artifacts stay for comparison
    out = next(p for p in (Path.cwd() / f'monitor-build-{i:03d}' for i in range(1000)) if not p.exists())
    result = monitor_build.build(out)
    fixture_hex = out / 'monitor_fixture.hex'
    monitor_build.hex_image(result['artifacts']['bin'], fixture_hex, trampoline=True)
    image = Path(result['artifacts']['bin']).read_bytes()
    assert monitor_build.build_digest_of(image) == result['build_digest']
    assert len(image) <= monitor_build.IMAGE_BUDGET
    dut._log.info('MONITOR image %d bytes build_digest=%s sha256=%s', result['bytes'], result['build_digest'], result['sha256'])

    console, host = Console(dut), Host(dut)
    witness = {'seed': 171, 'build': {k: result[k] for k in ('bytes', 'build_digest', 'sha256', 'hex_sha256', 'entry')}}
    try:
        await initialize(dut)
        await load_hex(dut, fixture_hex)
        await FallingEdge(dut.clk)
        dut.halt.value = 1                       # hold the hart while the first drop is prepared
        cocotb.start_soon(console.run())
        for _ in range(20):
            await RisingEdge(dut.clk)
        await host.drop(DROPS[0])
        await FallingEdge(dut.clk)
        dut.halt.value = 0
        released = int(dut.cycles.value)

        # Banner, then the one UART byte the `uart` check echoes (CR LF terminated)
        await wait_for(dut, console, lambda: len(console.text_lines()) >= 1, limit, 'the banner')
        banner = console.text_lines()[0]
        assert banner == f'MONITOR 1 {result["build_digest"][:8]}', banner
        await send_byte(dut, ECHO_BYTE)
        await wait_for(dut, console, lambda: any(l.startswith('REPORT ') for l in console.lines), limit, 'REPORT')
        report_cycle = int(dut.cycles.value)

        lines = console.text_lines()
        echo, checks, summary, report = lines[1], lines[2:2 + len(CHECKS)], lines[2 + len(CHECKS)], lines[3 + len(CHECKS)]
        assert echo == chr(ECHO_BYTE), lines
        assert [l.split()[0] for l in checks] == list(CHECKS), checks
        assert all(l.split()[1] == 'PASS' for l in checks), checks
        assert summary == f'SUMMARY pass={len(CHECKS)} fail=0', summary
        assert report.split()[1] == report_digest([banner] + checks + [summary]), report
        # The console's oracle judges the same lines the same way (one parser for Verilator and the board)
        judged = report_lib.parse(lines[:4 + len(CHECKS)], expected_digest8=result['build_digest'][:8])
        assert judged['ok'] and judged['echo'] and judged['report_sha256'] == report.split()[1], judged
        details = {l.split()[0]: l.split(' ', 2)[2] for l in checks}
        assert f'echo={ECHO_BYTE:02x}' in details['uart'], details['uart']
        assert f"name={DROPS[0]['name']} size={len(DROPS[0]['data'])} sha=ok seq=1 ack=clear" in details['mailbox'], details['mailbox']
        assert 'plic=1' in details['mailbox'], details['mailbox']
        assert details['sdram'].endswith('errors=0') and 'bytes=1048576' in details['sdram'], details['sdram']
        assert 'irq=1' in details['clint'] and 'advance=ok' in details['clint'], details['clint']
        assert await host.read(MAILBOX + STATUS) == 0, 'first drop still pending after the mailbox check'

        # Idle: raw echo of a typed byte, then a second drop lands with DROP/ACK lines
        raw_before = len(console.raw)
        await send_byte(dut, IDLE_BYTE)
        await wait_for(dut, console, lambda: IDLE_BYTE in console.raw[raw_before:], limit, 'the idle echo')
        line_count = len(console.text_lines())
        await host.drop(DROPS[1])
        await wait_for(dut, console, lambda: len(console.text_lines()) >= line_count + 3, limit, 'DROP/ACK')
        # The echoed byte is closed with CR LF before the first idle line, so it is a line of its own
        idle_lines = console.text_lines()[line_count:]
        assert idle_lines == [chr(IDLE_BYTE), f"DROP {DROPS[1]['name']} {len(DROPS[1]['data'])} ok", 'ACK 2'], idle_lines
        assert await host.read(MAILBOX + STATUS) == 0, 'second drop still pending after ACK'
        assert await host.read(MAILBOX + SEQ) == 2
        end = int(dut.cycles.value)
        assert end < limit
        assert int(dut.console_count.value) == len(console.raw), 'collector missed console bytes'
        witness.update(released=released, report_cycle=report_cycle, cycles=end, lines=lines, idle_lines=idle_lines)
        dut._log.info('MONITOR_SMOKE PASS seed=171 checks=%d cycles=%d report_cycle=%d build_digest=%s',
                      len(CHECKS), end, report_cycle, result['build_digest'][:8])
    finally:
        witness.setdefault('lines', list(console.lines))
        witness['raw_bytes'] = len(console.raw)
        witness['stamps'] = console.stamps
        Path('monitor-smoke.json').write_text(json.dumps(witness, indent=2) + '\n')
