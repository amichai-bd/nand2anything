"""Independent output multiplicity/count oracle, including the actual old gate."""
from collections import Counter
import json
from pathlib import Path
import cocotb
from cocotb.triggers import Timer, ReadOnly, RisingEdge
from cocotb.utils import get_sim_time


@cocotb.test()
async def dump_once_per_cpu_window(d):
    d.rst.value = 1
    d.en.value = d.dump.value = d.pin_busy.value = 0
    d.phase.value = 0
    edges = {n: [] for n in ('clk_cpu', 'clk_mc', 'clk_ctrl')}

    async def observe(name):
        while True:
            await RisingEdge(getattr(d, name))
            timestamp = int(get_sim_time(unit='ps'))
            if timestamp >= 22000:
                edges[name].append(timestamp)

    observers = [cocotb.start_soon(observe(name)) for name in edges]
    trace, windows = [], []
    time_ps = 0

    async def step():
        nonlocal time_ps
        await Timer(1, unit='ns')
        await ReadOnly()
        time_ps = int(get_sim_time(unit='ps'))
        row = {'ps': time_ps}
        for name in edges:
            row[name] = int(getattr(d, name).value)
        # Read settled phase levels one ns after the edges, then compare
        # their next-edge predictions independently against observed schedules.
        row.update({n: int(getattr(d, n).value) for n in
                    ('rst', 'mem_last', 'ctrl_mc_last', 'cpu_phase_valid', 'ctrl_phase_valid')})
        trace.append(row)
        return row

    async def after_cpu():
        before = len(edges['clk_cpu'])
        while len(edges['clk_cpu']) == before:
            await step()
        await Timer(1, unit='ps')
        # The callback observes a settled CPU rising edge; fields launch here
        # and hold through the next permitted CPU source launch.

    try:
        for _ in range(123):
            await step()
        await Timer(1, unit='ps')
        d.rst.value = 0   # explicitly asynchronous cold exception, off all edges
        for _ in range(160):
            await step()
        assert int(d.cpu_phase_valid.value) and int(d.ctrl_phase_valid.value)
        for phase in range(4):
            await after_cpu()
            d.phase.value = phase
            d.en.value = d.pin_busy.value = 1
            for _ in range(4):
                await after_cpu()
            d.en.value = d.pin_busy.value = 0
            await after_cpu()  # finish the controller busy burst before dump
            starts = [len(Path(f'dump-monitor-{i}.txt').read_text()) for i in range(2)]
            d.dump.value = 1
            await after_cpu()
            d.dump.value = 0
            for _ in range(12):
                await step()
            records = [Path(f'dump-monitor-{i}.txt').read_text()[starts[i]:].splitlines()
                       for i in range(2)]
            fixed, old = map(Counter, records)
            assert fixed and old
            cpu_mc = {line: n for line, n in fixed.items()
                      if not line.split()[1].startswith('sdram.')}
            old_cpu_mc = {line: n for line, n in old.items()
                          if not line.split()[1].startswith('sdram.')}
            assert cpu_mc == old_cpu_mc, ('MC/CPU records or values changed', phase, cpu_mc, old_cpu_mc)
            assert all(n == 1 for n in cpu_mc.values()), ('duplicated MC/CPU dump', phase, cpu_mc)
            pin = {line: n for line, n in fixed.items() if line.split()[1].startswith('sdram.')}
            old_pin = {line: n for line, n in old.items() if line.split()[1].startswith('sdram.')}
            assert pin and all(n == 1 for n in pin.values()), ('missing/duplicate fixed pin output', pin)
            assert set(old_pin) == set(pin) and all(n == 2 for n in old_pin.values()), ('old two-edge negative missing', old_pin, pin)
            assert f'C sdram.cmd.activate {phase} 16' in pin, ('pin event values changed', phase, pin)
            assert f'C mc.post.line_write {phase} 8' in cpu_mc, ('MC event units changed', phase, cpu_mc)
            assert f'C mc.inflight_read {phase} 4' in cpu_mc, ('CPU occupancy units changed', phase, cpu_mc)
            windows.append({'phase': phase, 'fixed_records': dict(fixed), 'old_records': dict(old),
                            'old_negative_rejected': old_pin != pin})
        # Async assertion and release straddle common-edge classes, without
        # pretending these are ordinary synchronous producer updates.
        await Timer(1, unit='ps')
        d.rst.value = 1
        await step()
        assert not int(d.mem_last.value) and not int(d.ctrl_mc_last.value)
        for _ in range(42):
            await step()
        await Timer(1, unit='ps')
        d.rst.value = 0
        for _ in range(160):
            await step()
        assert int(d.cpu_phase_valid.value) and int(d.ctrl_phase_valid.value)
        for name, period in [('clk_cpu', 40000), ('clk_mc', 20000), ('clk_ctrl', 10000)]:
            assert all(b-a == period for a, b in zip(edges[name], edges[name][1:])), (name, edges[name])
        # Actual phase levels are asserted in the interval before their next
        # shared rising edge, never inferred just from a Clock callback.
        for row in trace:
            if not row['rst'] and row['cpu_phase_valid']:
                assert bool(row['mem_last']) == ((row['ps'] - 2000) % 40000 < 20000), row
            if not row['rst'] and row['ctrl_phase_valid']:
                assert bool(row['ctrl_mc_last']) == ((row['ps'] - 2000) % 20000 >= 10000), row
    finally:
        for observer in observers:
            observer.cancel()
        Path('perf-dump-count-proof.json').write_text(json.dumps(
            {'windows': windows, 'edges_ps': edges, 'trace': trace}, indent=2)+'\n')
