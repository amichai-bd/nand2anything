"""Run actual donut on an unchanged restored Linux image via public UART upload.

The launcher checks all input identities. This driver checks restore continuity,
upload digests, supported perf output, and denied CSR/unprivileged access. No
snapshot, kernel, firmware, image or system permission is patched.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import random
import re
import time

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer, ValueChange

from src.nand2linux.dv.performance import perf_snapshot
from src.nand2linux.dv.performance.test_perf_linux import Console, Run, configure, dump, restore
from src.nand2linux.tools.n2l_donut_check import (
    POLICY_COMMAND, UARTFlow, check_upload_sha, command_completion, policy_values, startup_writes,
    stream_payload, stream_receiver, uart_character_cycles, check_uart_diagnostic, guest_sha_command,
)
from src.nand2linux.dv.platform.linux_driver import host, initialize
from src.nand2linux.dv.platform.shell_oracle import verify_transcript


class UARTConsole(Console):
    """Capture flow-control bytes with their modeled arrival cycle."""
    def __init__(self, dut, path, prefix, record):
        self.record = record
        record['flow_events'] = []
        super().__init__(dut, path, prefix)

    async def _collect(self):
        previous = int(self.dut.console_count.value)
        while True:
            await ValueChange(self.dut.console_count)
            await ReadOnly()
            count = int(self.dut.console_count.value)
            assert count == previous + 1, f'lost console event: {previous}->{count}'
            previous = count
            char = chr(int(self.dut.console_byte.value))
            self.text.append(char)
            self.stream.write(char)
            if char in ('\x11', '\x13'):
                cycle = int(self.dut.cycles.value)
                self.record['flow_events'].append(dict(cycle=cycle, byte=ord(char)))
                self.dut._log.info('DONUT_FLOW byte=%02x cycles=%d', ord(char), cycle)


class Guest(Run):
    def __init__(self, dut, spec, record):
        super().__init__(dut, spec, record)
        self.flow = UARTFlow()
        self.flow_position = None
        self.byte_cycles = None
        self.diagnostic_baseline = None
        record.update(sent_bytes=0, uart_boundaries=[], transmissions=[])

    async def setup_uart(self, state):
        programmed = uart_character_cycles(state, int(self.dut.unused_console_bit_clks.value))
        self.record['uart_programmed'] = programmed
        self.byte_cycles = programmed['character_cycles']
        await self.diagnostic()

    async def diagnostic(self):
        # Documented read-only diagnostic, not an RBR/LSR read or a payload write.
        status, value = await host(self.dut, 0x10000008)
        assert status == 1, 'UART diagnostic MMIO failed'
        if self.diagnostic_baseline is None:
            self.diagnostic_baseline = value
            self.record['uart_before'] = check_uart_diagnostic(value, value)
        self.record['uart_last'] = dict(cycle=self.cycles(), raw=value)
        self.record['uart_after'] = check_uart_diagnostic(value, self.diagnostic_baseline)

    async def send(self, console, text):
        if self.flow_position is None:
            self.flow_position = console.base
        assert self.byte_cycles is not None, 'UART pacing has not been verified'
        data = text.encode('ascii')
        transmission = dict(bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                            start_cycle=self.cycles(), sent=0)
        self.record['transmissions'].append(transmission)
        for byte in data:
            while True:
                now = self.cycles()
                assert now < self.limit, 'cycle limit during UART send'
                self.flow.feed(''.join(console.text[self.flow_position:]), now)
                self.flow_position = len(console.text)
                if self.flow.can_send(now, 20_000_000):
                    break
                await Timer(40_000, unit='ns')
            await FallingEdge(self.dut.clk)
            self.dut.rx_byte.value = byte
            self.dut.rx_valid.value = 1
            await FallingEdge(self.dut.clk)
            self.dut.rx_valid.value = 0
            self.record['sent_bytes'] += 1
            transmission['sent'] += 1
            # The helper bypasses the serial PHY. Respect at least one complete
            # programmed character time; host read overhead only lengthens it.
            await Timer(self.byte_cycles * 40, unit='ns')
            await self.diagnostic()  # fail after the first lost/error byte
            if transmission['sent'] % 1024 == 0 or transmission['sent'] == len(data):
                self.dut._log.info('DONUT_UART sent=%d/%d cycles=%d',
                                  transmission['sent'], len(data), self.cycles())
            if byte in (10, 4):
                self.record['uart_boundaries'].append(dict(cycle=self.cycles(),
                    sent=self.record['sent_bytes'], byte=byte))
        transmission['end_cycle'] = self.cycles()

    async def command(self, console, command, payload=None):
        start = len(console.text)
        sequence = len(self.record.setdefault('commands', []))
        marker = f'N2L_DONE_{sequence}:'
        await self.send(console, command + f'; r=$?; printf "\\n{marker}%s\\n" "$r"\n')
        if payload is not None:
            ready = rf'^N2L_RX_READY_{sequence}\r?\n'
            while re.search(ready, console.content()[start:], re.M) is None:
                assert self.cycles() < self.limit, 'decoder ready timeout'
                await Timer(40_000, unit='ns')
            await self.send(console, payload + '\x04')
        completed = command_completion(console.content()[start:], sequence)
        next_progress = self.cycles() + 5_000_000
        while completed is None and self.cycles() < self.limit:
            await Timer(40_000, unit='ns')
            completed = command_completion(console.content()[start:], sequence)
            if self.cycles() >= next_progress:
                self.dut._log.info('DONUT_WAIT command=%d cycles=%d', sequence, self.cycles())
                next_progress = self.cycles() + 5_000_000
        assert completed is not None, f'guest command timed out: {command}: {console.content()[-600:]}'
        end, status = completed
        assert status == 0, f'guest command exited {status}: {command}: {console.content()[-600:]}'
        reply = console.content()[start:start+end].replace('\r', '')
        self.record['commands'].append({'command': command, 'cycle': self.cycles()})
        self.dut._log.info('DONUT_COMMAND %d complete cycles=%d', sequence, self.cycles())
        return reply

    async def upload(self, console, artifact, destination):
        data = Path(artifact['path']).read_bytes()
        assert perf_snapshot.sha256(Path(artifact['path'])) == artifact['sha256']
        payload = stream_payload(data)
        compressed = base64.b64decode(payload)
        upload = dict(artifact, destination=destination, verified=False,
                      binary_bytes=len(data), compressed_bytes=len(compressed),
                      compressed_sha256=hashlib.sha256(compressed).hexdigest(),
                      payload_bytes=len(payload), payload_sha256=hashlib.sha256(payload.encode()).hexdigest(),
                      encoded_uart_bytes=len(payload) + 1)
        self.record.setdefault('uploads', []).append(upload)
        sequence = len(self.record.get('commands', []))
        await self.command(console, stream_receiver(destination, sequence), payload)
        reply = await self.command(console, f'gunzip {destination}.gz && chmod 755 {destination} && '
                                   + guest_sha_command((destination,)))
        check_upload_sha(reply, destination, artifact['sha256'])
        upload.update(verified=True, xoff=self.flow.pauses, xon=self.flow.resumes)
        dut = self.dut
        dut._log.info('DONUT_UPLOAD verified %s bytes=%d cycles=%d XOFF=%d XON=%d',
                      destination, len(data), self.cycles(), self.flow.pauses, self.flow.resumes)


@cocotb.test()
async def donut_linux(dut):
    spec = json.loads(Path(os.environ['N2L_PERF_SPEC']).read_text())
    started = time.monotonic()
    record = {'schema': 'n2l-donut-linux/1', 'passed': False, 'stamps': [], 'captures': []}
    run = Guest(dut, spec, record)
    await initialize(dut)
    configure(dut, spec)
    prefix = Path(spec['console_prefix']).read_text(encoding='latin-1')
    console = UARTConsole(dut, Path('donut-linux.uart.log'), prefix, record)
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
        await run.setup_uart(restored)
        # Finish the unchanged canonical shell oracle before injecting anything.
        complete = await run.workload(console, len(prefix), [], spec['next_command'], {}, oracle=True)
        assert complete
        verify_transcript(console.content())
        await run.command(console, "n2l_tty=$(stty -g); stty icanon -echo -echonl eof '^D' ixoff")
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
        await run.command(console, 'stty "$n2l_tty"')
        record.update(passed=True, cycles=run.cycles(), wall_seconds=round(time.monotonic()-started, 3))
        dut._log.info('DONUT_LINUX PASS IPC=%s no permission widening cycles=%d', readings, run.cycles())
    except BaseException as exc:
        record['failure'] = repr(exc)
        raise
    finally:
        record.update(cycles=run.cycles(), wall_seconds=round(time.monotonic()-started, 3))
        Path('donut-linux.json').write_text(json.dumps(record, indent=2) + '\n')
        console.close()


@cocotb.test()
async def uart_transport(dut):
    """Bounded raw/base64 transport control using the actual Donut sender.

    This checks restored-shell continuity but does not claim completion of the
    canonical shell workload or any ELF/privilege acceptance assertion.
    """
    spec = json.loads(Path(os.environ['N2L_PERF_SPEC']).read_text())
    size = spec['payload_size']
    assert 1 <= size <= 8192, 'diagnostic payload outside bounded scope'
    record = dict(schema='n2l-uart-diagnostic/2', passed=False, stamps=[], captures=[])
    started = time.monotonic()
    run = Guest(dut, spec, record)
    await initialize(dut)
    configure(dut, spec)
    prefix = Path(spec['console_prefix']).read_text(encoding='latin-1')
    console = UARTConsole(dut, Path('uart.log'), prefix, record)
    try:
        await restore(dut, spec)
        start = run.cycles()
        while not int(dut.restore_checked.value):
            await RisingEdge(dut.clk)
            await ReadOnly()
            assert run.cycles() - start < 1_000_000, 'restore boundary timeout'
        await FallingEdge(dut.clk)
        dut.restore_arm.value = 0
        state = perf_snapshot.parse_state('restored.state')
        original = perf_snapshot.parse_state(Path(spec['snapshot_state']))
        ok, detail = perf_snapshot.compare_restored(original, state)
        assert ok, detail
        record['continuity'] = detail
        await run.setup_uart(state)
        await run.command(console, "n2l_tty=$(stty -g); stty icanon -echo -echonl eof '^D' ixoff")
        data = random.Random(212).randbytes(size)
        payload = stream_payload(data)
        compressed = base64.b64decode(payload)
        record['payload'] = dict(source_bytes=len(data), source_sha256=hashlib.sha256(data).hexdigest(),
            encoded_bytes=len(payload), encoded_sha256=hashlib.sha256(payload.encode()).hexdigest(),
            compressed_bytes=len(compressed), compressed_sha256=hashlib.sha256(compressed).hexdigest())
        for mode, expected in (('cat', payload.encode()), ('base64 -d', compressed)):
            destination = '/tmp/uart-data'
            sequence = len(record['commands'])
            first = record['sent_bytes']
            await run.command(console, f"printf '\\nN2L_RX_READY_{sequence}\\n'; {mode} > {destination}", payload)
            reply = await run.command(console, f"printf '\\n'; wc -c {destination}; sha256sum {destination}")
            record.setdefault('raw_replies', []).append(reply)
            counts = re.findall(rf'^\s*(\d+) {re.escape(destination)}$', reply, re.M)
            assert counts == [str(len(expected))], reply
            digest = hashlib.sha256(expected).hexdigest()
            check_upload_sha(reply, destination, digest)
            record.setdefault('controls', []).append(dict(mode=mode, expected_bytes=len(expected),
                expected_sha256=digest, transmitted=record['sent_bytes']-first, cycle=run.cycles()))
            dut._log.info('UART_CONTROL PASS mode=%s bytes=%d cycle=%d', mode, len(expected), run.cycles())
        await run.command(console, 'stty "$n2l_tty"')
        record['passed'] = True
    except BaseException as exc:
        record['failure'] = repr(exc)
        raise
    finally:
        record.update(cycles=run.cycles(), wall_seconds=round(time.monotonic()-started, 3))
        Path('diagnostic.json').write_text(json.dumps(record, indent=2) + '\n')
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
