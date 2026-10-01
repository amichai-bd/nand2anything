"""Canonical preloaded shell subgate; not ROM-to-Linux boot acceptance."""
import os
import json
from pathlib import Path
import cocotb
from cocotb.triggers import Timer, ReadOnly, RisingEdge, FallingEdge
from .linux_driver import retire
from .memset_probe import MemsetProbe, checked_code, next_probe_cycle, shadow_snapshot
from .shell_image import checked_image
from .test_linux_shell import shell_checks


def observation(dut):
    return retire(dut) if int(dut.retire_valid.value) else None


async def sample_memset(dut, probe, limit):
    """Bounded periodic search windows, independent of retire-valid phase."""
    # Start after image preload/reset, so the fixed cycle cadence has no reset
    # discontinuity or duplicate probe just before the first million-cycle edge.
    await FallingEdge(dut.rst)
    await ReadOnly()
    while True:
        cycle = int(dut.cycles.value)
        deadline = next_probe_cycle(cycle, limit, probe.pins['probe_period_cycles'],
                                    probe.pins['window_cycles'])
        if deadline is None:
            return
        await Timer((deadline - cycle) * 40, unit='ns')
        await ReadOnly()
        cycle, count = int(dut.cycles.value), int(dut.retire_count.value)
        r = observation(dut)
        probe.probe(cycle, count, r)
        # Search this fixed window even when its first edge has no retirement.
        # Starting capture later does not extend the window or invent registers.
        active = False
        for offset in range(min(probe.pins['window_cycles'], max(0, limit - 1 - cycle)) + 1):
            if offset:
                await RisingEdge(dut.clk)
                await ReadOnly()
                r = observation(dut)
            if r is None:
                continue
            if not active:
                if not probe.contains(r['pc']):
                    continue
                probe.begin(int(dut.cycles.value))
                active = True
            if not probe.observe(int(dut.cycles.value), int(dut.retire_count.value), r):
                break


@cocotb.test()
async def canonical_filesystem_shell(dut):
    images, manifest, pins = checked_image(os.environ.get('N2L_SHELL_IMAGES'))
    vmlinux = os.environ.get('N2L_SHELL_VMLINUX')
    probe_pins, words = checked_code(vmlinux, manifest)
    assert words[0] == 0x00050293, 'fixture entry instruction binding'
    probe = MemsetProbe(probe_pins, words)
    clock = int(os.environ['DV_CLOCK_HZ'])
    limit = int(os.environ['DV_MAX_CYCLES'])
    assert clock == pins['clock_hz'] == 25_000_000
    assert limit == pins['max_cycles']
    cocotb.log.info('canonical shell preload seed=%s max_cycles=%d clock_hz=%d image=%s; ROM handoff NOT covered',
                   os.environ['DV_SEED'], limit, clock, pins['memory_sha256'])
    def final_check():
        checked_image(images)
        checked_code(vmlinux, manifest)
    observer = cocotb.start_soon(sample_memset(dut, probe, limit))
    outcome = 'failed_or_cancelled'
    try:
        await shell_checks(dut, images, manifest, limit,
                           composition='canonical-preload-ROM-disabled', final_check=final_check)
        outcome = 'passed'
    finally:
        observer.cancel()
        cycle, count = int(dut.cycles.value), int(dut.retire_count.value)
        probe.begin(cycle, reason='terminal; no continuity with earlier window')
        r = observation(dut)
        if r is not None:
            probe.observe(cycle, count, r)
        report = probe.report()
        report.update(shell_outcome=outcome, terminal_cycle=cycle,
                      terminal_retire_count=count, memory_sha256=manifest['memory_sha256'])
        report['continuous_shadow'] = shadow_snapshot(dut, probe_pins)
        (Path.cwd() / 'linux-shell.memset.json').write_text(json.dumps(report, indent=2) + '\n')
