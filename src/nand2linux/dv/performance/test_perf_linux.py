"""Performance-analysis run driver for n2l_perf_fixture (wiki/src/nand2linux/perf/HAS.md).

The run specification is the JSON file named by N2L_PERF_SPEC, written by
src/nand2linux/tools/n2l_perf.py.

boot      Reset on the pinned preloaded shell image; phases enter at symbol
          triggers and UART markers; the unchanged shell commands are typed
          after each prompt exactly as the shell gate types them. Optional
          captures write architectural snapshots at the first clean boundary
          after (phase entry + offset) or right after prompt n.
snapshot  Restore one snapshot (perf_snapshot.py): the records image plus the
          boot-window stub, released from reset; the first clean restored
          boundary is dumped for the continuity check. Then a cold-cache
          warmup of N retired instructions in phase 15 and a measured window
          of M retired instructions (exact, switched by the fixture), or, for
          the restore gate, the rest of the workload to completion.

Telemetry is dumped once at the end; raw facts go to perf-run.json and the
UART text to perf.uart.log.
"""
import hashlib
import json
import os
import time
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer, ValueChange
from src.nand2linux.dv.platform.cpu_source import launch as launch_cpu_source

from src.nand2linux.dv.platform.linux_driver import initialize, load_hex, tail
from src.nand2linux.dv.platform.shell_oracle import COMMANDS, PROMPT, verify_reply, verify_transcript

CYCLE_NS = 40
POLL_CYCLES = 1000
WARMUP_PHASE = 15


def _sha(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as source:
        for chunk in iter(lambda: source.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


class Console:
    """Event-driven UART capture; the text is the only stimulus feedback."""

    def __init__(self, dut, log, prefix=''):
        self.dut = dut
        self.text = list(prefix)
        self.base = len(prefix)
        self.stream = log.open('w', buffering=1)
        self.task = cocotb.start_soon(self._collect())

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

    def content(self):
        return ''.join(self.text)

    def close(self):
        self.task.cancel()
        self.stream.close()


class Run:
    def __init__(self, dut, spec, record):
        self.dut = dut
        self.spec = spec
        self.record = record
        self.limit = int(spec['max_cycles'])

    async def pulse(self, name, value=1):
        if name in ('halt','host_cmd','host_address','host_data','host_mask'):
            await launch_cpu_source(self.dut,**{name:value})
            await launch_cpu_source(self.dut,**{name:0})
            return
        await FallingEdge(self.dut.clk)
        getattr(self.dut, name).value = value
        await FallingEdge(self.dut.clk)
        getattr(self.dut, name).value = 0

    async def set_phase(self, phase):
        await FallingEdge(self.dut.clk)
        self.dut.perf_phase_set.value = 1
        self.dut.perf_phase_value.value = phase
        await FallingEdge(self.dut.clk)
        self.dut.perf_phase_set.value = 0

    def cycles(self):
        return int(self.dut.cycles.value)

    async def wait_cycle(self, target):
        while True:
            await ReadOnly()
            now = self.cycles()
            if now >= target or now >= self.limit:
                return now
            await Timer(min(POLL_CYCLES, target - now) * CYCLE_NS, unit='ns')

    async def capture(self, index, reason, console, next_command):
        dut = self.dut
        await FallingEdge(dut.clk)
        dut.snap_index.value = index
        dut.snap_req.value = 1
        requested = self.cycles()
        while True:
            await RisingEdge(dut.clk)
            await ReadOnly()
            if int(dut.snap_done.value):
                break
            assert self.cycles() - requested < 4_000_000, f'no clean boundary for snapshot {index}'
        at = int(dut.snap_cycle.value)
        await FallingEdge(dut.clk)
        dut.snap_req.value = 0
        # The UART is idle at a clean boundary: the console text is complete.
        Path(f'snap_{index}.console').write_text(console.content(), encoding='latin-1')
        self.record['captures'].append({
            'index': index, 'reason': reason, 'requested_cycle': requested, 'cycle': at,
            'phase': int(dut.perf_phase.value), 'next_command': next_command,
            'console_bytes': len(console.text)})

    async def expect(self, console, marker, start):
        while True:
            content = console.content()
            pos = content.find(marker, start)
            if pos >= 0:
                self.record['stamps'].append({'marker': marker, 'cycle': self.cycles(), 'offset': pos})
                return pos + len(marker)
            if self.cycles() >= self.limit:
                return None
            await Timer(POLL_CYCLES * CYCLE_NS, unit='ns')

    async def enter_marker_phase(self, phase):
        # The fixture keeps a warmup in bank 15 and applies this on its switch.
        if phase >= 0:
            await self.set_phase(phase)

    async def workload(self, console, cursor, markers, first_command, prompt_captures, oracle):
        """Markers in order, then the shell commands from first_command."""
        for marker, phase in markers:
            end = await self.expect(console, marker, cursor)
            if end is None:
                self.record['end_reason'] = f'cycle limit before {marker!r}'
                return False
            await self.enter_marker_phase(phase)
            cursor = end
        commands = int(self.spec.get('commands', len(COMMANDS)))
        for index in range(first_command, commands):
            if index in prompt_captures:
                await self.capture(prompt_captures[index], f'after prompt {index}', console, index)
            for byte in (COMMANDS[index] + '\n').encode():
                await FallingEdge(self.dut.clk)
                self.dut.rx_byte.value = byte
                self.dut.rx_valid.value = 1
                await FallingEdge(self.dut.clk)
                self.dut.rx_valid.value = 0
                await Timer(POLL_CYCLES * CYCLE_NS, unit='ns')
            end = await self.expect(console, PROMPT, cursor)
            if end is None:
                self.record['end_reason'] = f'cycle limit in command {index}'
                return False
            if oracle:
                verify_reply(index, console.content()[cursor:end])
            cursor = end
        self.record['end_reason'] = 'workload complete'
        return True

    async def phase_captures(self, console, captures):
        """Capture at the first clean boundary after (phase entry + offset)."""
        pending = list(captures)
        entered = {}
        while pending:
            await ReadOnly()
            phase = int(self.dut.perf_phase.value)
            if phase >= 7:
                return                  # shell input is prompt-driven: prompt captures only
            entered.setdefault(phase, self.cycles())
            due = [c for c in pending if c['phase'] in entered and
                   self.cycles() >= entered[c['phase']] + c['offset']]
            if due:
                item = min(due, key=lambda c: entered[c['phase']] + c['offset'])
                await self.capture(item['index'], f"phase {item['phase']} + {item['offset']}", console, 0)
                pending.remove(item)
                continue
            if self.cycles() >= self.limit:
                return
            await Timer(POLL_CYCLES * CYCLE_NS, unit='ns')


def configure(dut, spec):
    dut.perf_en.value = 0
    dut.perf_phase_set.value = 0
    dut.perf_phase_value.value = 0
    dut.perf_dump.value = 0
    dut.snap_req.value = 0
    dut.snap_index.value = 0
    dut.snap_load.value = 0
    dut.restore_arm.value = 0
    dut.restore_priv.value = 0
    dut.perf_sched_valid.value = 0
    dut.perf_sched_instret.value = 0
    dut.perf_sched_phase.value = 0
    dut.perf_stop_instret.value = 0
    dut.trace_events.value = int(bool(spec.get('trace_events')))
    dut.trace_retire.value = int(bool(spec.get('trace_retire')))
    dut.trace_limit.value = int(spec.get('trace_limit', 0))
    packed = 0
    mask = 0
    for phase, pc in spec.get('triggers', {}).items():
        phase = int(phase)
        assert 0 < phase < WARMUP_PHASE, f'bad trigger phase {phase}'
        packed |= (int(pc) & 0xffffffff) << (32 * phase)
        mask |= 1 << phase
    dut.perf_trigger_pc.value = packed
    dut.perf_trigger_mask.value = mask


async def restore(dut, spec):
    """Apply the snapshot records and the stub under reset, then release."""
    for path in (spec['snapshot_mem'], spec['stub_records']):
        path = str(Path(path).resolve())
        assert len(path.encode()) <= 512
        await FallingEdge(dut.clk)
        dut.image_path.value = int.from_bytes(path.encode(), 'big')
        dut.snap_load.value = 1
        await FallingEdge(dut.clk)
        dut.snap_load.value = 0
    await RisingEdge(dut.clk)
    await launch_cpu_source(dut,halt=0)
    await FallingEdge(dut.clk)
    dut.restore_priv.value = int(spec['priv'])
    dut.restore_arm.value = 1
    dut.rst.value = 0


async def dump(dut):
    await FallingEdge(dut.clk)
    dut.perf_dump.value = 1
    await FallingEdge(dut.clk)
    dut.perf_dump.value = 0
    for _ in range(8):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.perf_dumped.value):
            return
    raise AssertionError('telemetry dump did not complete')


@cocotb.test()
async def perf_run(dut):
    assert int(os.environ['DV_CLOCK_HZ']) == 25_000_000
    spec = json.loads(Path(os.environ['N2L_PERF_SPEC']).read_text())
    wall = time.monotonic()
    record = {'schema': 'n2l-perf-run/1', 'kind': spec['kind'], 'stamps': [], 'captures': [],
              'seed': int(os.environ.get('DV_SEED', '0'))}
    run = Run(dut, spec, record)
    await initialize(dut)
    configure(dut, spec)
    markers = [(m['marker'], int(m['phase'])) for m in spec.get('marker_phases', [])]
    log = Path.cwd() / 'perf.uart.log'
    prefix = ''
    if spec['kind'] == 'snapshot' and spec.get('console_prefix'):
        prefix = Path(spec['console_prefix']).read_text(encoding='latin-1')
    console = Console(dut, log, prefix)
    complete = False
    try:
        if spec['kind'] == 'boot':
            await load_hex(dut, spec['memory_hex'])
            await FallingEdge(dut.clk)
            dut.perf_en.value = 1
            prompt_captures = {int(c['after_prompt']): int(c['index'])
                               for c in spec.get('captures', []) if 'after_prompt' in c}
            phase_capture_list = [c for c in spec.get('captures', []) if 'phase' in c]
            capturer = cocotb.start_soon(run.phase_captures(console, phase_capture_list))
            complete = await run.workload(console, 0, markers, 0, prompt_captures, oracle=True)
            capturer.cancel()
        else:
            await restore(dut, spec)
            start = run.cycles()
            while not int(dut.restore_checked.value):
                await RisingEdge(dut.clk)
                await ReadOnly()
                assert run.cycles() - start < 1_000_000, 'restore never reached a clean restored boundary'
            await FallingEdge(dut.clk)
            dut.restore_arm.value = 0
            record['restore_cycles'] = run.cycles() - start
            # Markers already seen before the snapshot are skipped by the prefix.
            remaining = [(m, p) for m, p in markers if m not in prefix]
            first_command = int(spec.get('next_command', 0))
            if spec.get('mode') == 'gate':
                await run.set_phase(int(spec['phase']))
                dut.perf_en.value = 1
                complete = await run.workload(console, len(prefix), remaining, first_command, {},
                                              oracle=True)
            else:
                # Instruction-defined windows: the fixture switches from the
                # warmup bank to the snapshot phase and stops counting at
                # exact retirement counts, independent of Python polling.
                await run.set_phase(int(spec['phase']))
                await run.set_phase(WARMUP_PHASE)
                dut.perf_en.value = 1     # counting starts in the warmup bank
                await ReadOnly()
                base = int(dut.retire_count.value)
                await FallingEdge(dut.clk)
                dut.perf_sched_instret.value = base + int(spec['warmup_instret'])
                dut.perf_sched_phase.value = int(spec['phase'])
                dut.perf_stop_instret.value = base + int(spec['warmup_instret']) + int(spec['window_instret'])
                dut.perf_sched_valid.value = 1
                driver = cocotb.start_soon(run.workload(console, len(prefix), remaining, first_command,
                                                        {}, oracle=False))
                while True:
                    await Timer(POLL_CYCLES * CYCLE_NS, unit='ns')
                    await ReadOnly()
                    if 'window_start_cycle' not in record and int(dut.perf_phase.value) != WARMUP_PHASE:
                        record['window_start_cycle'] = run.cycles()
                    if int(dut.perf_stopped.value):
                        break
                    assert run.cycles() < run.limit, 'window did not complete within max_cycles'
                driver.cancel()
                record['window_instret'] = int(spec['window_instret'])
                record['end_reason'] = 'window complete'
        await dump(dut)
        record.update(cycles=run.cycles(), retired=int(dut.retire_count.value),
                      tracker_mismatches=int(dut.perf_mismatches.value),
                      uart_bytes=len(console.text) - console.base, retire_tail=tail(dut))
        if complete:
            record['transcript_checkpoints'] = verify_transcript(console.content())
    finally:
        console.close()
    record['uart_sha256'] = _sha(log)
    record['sim_wall_seconds'] = round(time.monotonic() - wall, 3)
    (Path.cwd() / 'perf-run.json').write_text(json.dumps(record, indent=2) + '\n')
    assert record['tracker_mismatches'] == 0, 'CPI tracker diverged from the RTL slot valid bits'
    if spec.get('require_complete'):
        assert complete, f"workload incomplete: {record['end_reason']}"
    cocotb.log.info('perf run %s: %s cycles=%d retired=%d', spec['kind'], record['end_reason'],
                    record['cycles'], record['retired'])
