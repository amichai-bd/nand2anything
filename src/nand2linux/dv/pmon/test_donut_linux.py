"""Run actual donut on an unchanged restored Linux image via public UART upload.

The launcher checks all input identities. This driver checks restore continuity,
upload digests, supported perf output, and denied CSR/unprivileged access. No
snapshot, kernel, firmware, image or system permission is patched.
"""
import base64
import gzip
import json
import os
from pathlib import Path
import re
import time

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from src.nand2linux.dv.performance import perf_snapshot
from src.nand2linux.dv.performance.test_perf_linux import Console, Run, configure, dump, restore
from src.nand2linux.tools.n2l_donut_check import (
    POLICY_COMMAND, command_completion, policy_values, startup_writes,
)
from src.nand2linux.dv.platform.linux_driver import initialize
from src.nand2linux.dv.platform.shell_oracle import verify_transcript


class Guest(Run):
    async def send(self, text):
        for byte in text.encode('ascii'):
            await FallingEdge(self.dut.clk)
            self.dut.rx_byte.value = byte
            self.dut.rx_valid.value = 1
            await FallingEdge(self.dut.clk)
            self.dut.rx_valid.value = 0
            await Timer(40_000, unit='ns')  # same public UART cadence as shell gate

    async def command(self, console, command):
        start = len(console.text)
        sequence = len(self.record.setdefault('commands', []))
        marker = f'N2L_DONE_{sequence}:'
        await self.send(command + f'; r=$?; printf "\\n{marker}%s\\n" "$r"\n')
        completed = command_completion(console.content()[start:], sequence)
        while completed is None and self.cycles() < self.limit:
            await Timer(40_000, unit='ns')
            completed = command_completion(console.content()[start:], sequence)
        assert completed is not None, f'guest command timed out: {command}: {console.content()[-600:]}'
        end, status = completed
        assert status == 0, f'guest command exited {status}: {command}: {console.content()[-600:]}'
        reply = console.content()[start:start+end].replace('\r', '')
        self.record['commands'].append({'command': command, 'cycle': self.cycles()})
        return reply

    async def upload(self, console, artifact, destination):
        data = Path(artifact['path']).read_bytes()
        assert perf_snapshot.sha256(Path(artifact['path'])) == artifact['sha256']
        payload = base64.b64encode(gzip.compress(data, mtime=0)).decode('ascii')
        # A quoted here-document keeps the transfer ordinary guest input. Its
        # short lines fit the pinned shell/tty input bounds. Echo is disabled.
        text = f"base64 -d > {destination}.gz <<'N2L_PAYLOAD'\n"
        text += '\n'.join(payload[i:i+240] for i in range(0, len(payload), 240))
        text += '\nN2L_PAYLOAD\n'
        await self.send(text)
        reply = await self.command(console, f'gunzip {destination}.gz && chmod 755 {destination} && sha256sum {destination}')
        assert artifact['sha256'] + '  ' + destination in reply, reply
        self.record.setdefault('uploads', []).append(dict(artifact, destination=destination,
                                                          compressed_base64_bytes=len(payload)))


@cocotb.test()
async def donut_linux(dut):
    spec = json.loads(Path(os.environ['N2L_PERF_SPEC']).read_text())
    started = time.monotonic()
    record = {'schema': 'n2l-donut-linux/1', 'stamps': [], 'captures': []}
    run = Guest(dut, spec, record)
    await initialize(dut)
    configure(dut, spec)
    prefix = Path(spec['console_prefix']).read_text(encoding='latin-1')
    console = Console(dut, Path('donut-linux.uart.log'), prefix)
    try:
        await restore(dut, spec)
        start = run.cycles()
        while not int(dut.restore_checked.value):
            await RisingEdge(dut.clk)
            await ReadOnly()
            assert run.cycles() - start < 1_000_000, 'restore boundary timeout'
        await FallingEdge(dut.clk)
        dut.restore_arm.value = 0
        original = perf_snapshot.parse_state(Path(spec['snapshot_state']))
        restored = perf_snapshot.parse_state(Path('restored.state'))
        ok, detail = perf_snapshot.compare_restored(original, restored)
        assert ok, detail
        record['continuity'] = detail
        # Finish the unchanged canonical shell oracle before injecting anything.
        complete = await run.workload(console, len(prefix), [], spec['next_command'], {}, oracle=True)
        assert complete
        verify_transcript(console.content())
        await run.command(console, 'stty -echo')
        before = await run.command(console, POLICY_COMMAND)
        record['policy_before'] = before
        before_values = policy_values(before)
        assert before_values['n2l_coherent'] == 1
        for name in ('donut', 'access'):
            await run.upload(console, spec['artifacts'][name], '/tmp/n2l-' + name)
        assert 'N2L_CSR_DENIED:6' in await run.command(console, '/tmp/n2l-access')
        await run.capture(240, 'before donut', console, 7)
        await run.command(console, '/tmp/n2l-donut 3 0 > /tmp/donut.out')
        reply = await run.command(console, "grep 'HW-wide render IPC:' /tmp/donut.out")
        readings = re.findall(r'HW-wide render IPC: ([0-9]+\.[0-9]{2}|N/A)', reply)
        assert len(readings) == 3 and readings[0] == 'N/A', readings
        assert all(x != 'N/A' and float(x) > 0 for x in readings[1:]), readings
        assert reply.count('(CPU0 perf; U+S+M; N/A if denied)') == 3
        record['render_ipc'] = readings
        await run.command(console, '/tmp/n2l-access /tmp/n2l-donut > /tmp/denied.out')
        denied = await run.command(console, "grep -E 'N2L_|HW-wide render IPC:' /tmp/denied.out")
        assert 'N2L_CSR_DENIED:6' in denied and 'N2L_UNPRIVILEGED_PERF_DENIED' in denied
        assert re.findall(r'HW-wide render IPC: ([0-9]+\.[0-9]{2}|N/A)', denied) == ['N/A', 'N/A']
        assert 'N2L_CSR_DENIED:6' in await run.command(console, '/tmp/n2l-access')
        await run.capture(241, 'after donut and permission checks', console, 7)
        states = [perf_snapshot.parse_state(Path(f'snap_{i}.state')) for i in (240, 241)]
        for state in states:
            assert state['csr.mcounteren'] == 0x7f and state['csr.scounteren'] == 2
            assert state['csr.mcountinhibit'] == 0x7d
        record['counter_policy'] = [{k: s[k] for k in ('csr.mcounteren', 'csr.scounteren', 'csr.mcountinhibit')} for s in states]
        after = await run.command(console, POLICY_COMMAND)
        after_values = policy_values(after)
        assert before_values == after_values and after_values['n2l_coherent'] == 1
        record['policy_values'] = after_values
        record.update(passed=True, cycles=run.cycles(), wall_seconds=round(time.monotonic()-started, 3))
        Path('donut-linux.json').write_text(json.dumps(record, indent=2) + '\n')
        dut._log.info('DONUT_LINUX PASS IPC=%s no permission widening cycles=%d', readings, run.cycles())
    finally:
        console.close()


@cocotb.test()
async def counter_startup(dut):
    """Observe Linux's actual scounteren write in a restored pre-PMU window."""
    spec = json.loads(Path(os.environ['N2L_PERF_SPEC']).read_text())
    record = {'stamps': [], 'captures': []}
    run = Run(dut, spec, record)
    await initialize(dut)
    configure(dut, spec)
    prefix = Path(spec['console_prefix']).read_text(encoding='latin-1')
    console = Console(dut, Path('counter-startup.uart.log'), prefix)
    try:
        await restore(dut, spec)
        start = run.cycles()
        while not int(dut.restore_checked.value):
            await RisingEdge(dut.clk)
            await ReadOnly()
            assert run.cycles() - start < 1_000_000
        await FallingEdge(dut.clk)
        dut.restore_arm.value = 0
        original = perf_snapshot.parse_state(Path(spec['snapshot_state']))
        ok, detail = perf_snapshot.compare_restored(original, perf_snapshot.parse_state('restored.state'))
        assert ok, detail
        assert original['csr.mcounteren'] == 0x7f and original['csr.scounteren'] == 7
        assert original['csr.mcountinhibit'] == 0x78
        dut.perf_en.value = 1
        await run.wait_cycle(run.cycles() + 3_200_000)
        await run.capture(242, 'after Linux PMU startup', console, 0)
        state = perf_snapshot.parse_state('snap_242.state')
        assert state['csr.mcounteren'] == 0x7f and state['csr.scounteren'] == 2
        assert state['csr.mcountinhibit'] == 0x7d
        await dump(dut)
        stream = re.search(r'^T retire (\d+) (\d+)$', Path('perf_counters.txt').read_text(), re.M)
        assert stream is not None and int(stream[2]) == 0, 'retire stream was truncated'
        writes = startup_writes(Path('retire.bin').read_bytes())
        # CSRWI scounteren,2, at the exact pinned Linux startup instruction.
        assert len(writes) == 1 and writes[0]['pc'] == 0xc01fc8a0 and writes[0]['privilege'] == 1, writes
        record.update(passed=True, continuity=detail, scounteren_writes=writes,
                      before={k: original[k] for k in ('csr.mcounteren', 'csr.scounteren', 'csr.mcountinhibit')},
                      after={k: state[k] for k in ('csr.mcounteren', 'csr.scounteren', 'csr.mcountinhibit')})
        Path('counter-startup.json').write_text(json.dumps(record, indent=2) + '\n')
    finally:
        console.close()
