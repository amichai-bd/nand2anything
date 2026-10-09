"""Directed SoC-level exactness of the performance telemetry on n2l_perf_fixture.

Owner: wiki/src/nand2linux/perf/DV.md "SoC-level checks". The two G2 programs
(dv/platform/g2_programs.py) run on the full composition with telemetry on.
Expectations are derived from the programs' ISA-level structure and from an
independent Python oracle that decodes the public SDRAM pins every cycle
(command, bank, row at ACTIVATE, column at READ/WRITE) into line addresses;
the monitor's counters must match exactly, with no replacement-policy
assumption.

Program A: a cold read of DATA, byte/halfword stores and loads that then hit,
four dirty stores to never-touched lines of one set (four write misses), a
fifth line allocated into that set, four reloads, and the signature store of
the shared tail (a fifth write miss). Every D-cache miss is exactly one SDRAM
read of a data line and every dirty writeback exactly one SDRAM write.
Program B: three atomics on one warmed line (its warm-up miss refills without a
core read miss), an satp write plus sfence.vma (two serializing refetches),
then two MPRV/S translated loads: one logical D-TLB miss whose two-level walk
ends in a 4 KiB leaf, re-walking once per PTE read that misses the D-cache,
then a D-TLB hit.
"""
import os
import json
from collections import Counter
from pathlib import Path

import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from src.nand2linux.dv.platform.g2_programs import (ALLOCATE, ATOMIC, DATA, DIRTY, LEAF_PTE, ROOT_PTE,
                                                     TRANSLATED, program_a, program_b)
from src.nand2linux.dv.platform.linux_driver import initialize, load_words, retire
from src.nand2linux.dv.platform.cpu_source import install
from src.nand2linux.dv.platform.mc_edge import observe as observe_mc_edges
from src.nand2linux.dv.platform.test_linux_extensions import compile_program
from src.nand2linux.tools.n2l_perf_report import consistency, parse_counters

RAM = 0x8000_0000
SIGNATURE = 0x8000_3000   # the shared pass/fail tail's signature store
# The programs' data lines (absolute line addresses); every other read is code.
DATA_LINES = {
    'cache': {a >> 4 for a in (DATA, ALLOCATE, SIGNATURE, *DIRTY)},
    'translation': {a >> 4 for a in (ATOMIC, ROOT_PTE, LEAF_PTE, TRANSLATED, SIGNATURE)},
}
COMMANDS = {0b011: 'activate', 0b101: 'read', 0b100: 'write', 0b010: 'precharge', 0b001: 'refresh',
            0b000: 'mode'}


def configure(dut):
    for name in ('perf_en', 'perf_phase_set', 'perf_phase_value', 'perf_trigger_pc', 'perf_trigger_mask',
                 'perf_sched_valid', 'perf_sched_instret', 'perf_sched_phase', 'perf_stop_instret',
                 'perf_dump', 'snap_req', 'snap_index', 'snap_load', 'restore_arm', 'restore_priv',
                 'trace_events', 'trace_retire', 'trace_limit'):
        getattr(dut, name).value = 0


async def run_program(dut, words, stop, cycles, phase, data_lines):
    """Count SDRAM pin commands independently while the monitor counts in
    its own phase bank (the image load resets the SoC, not the counters)."""
    await load_words(dut, words)
    await FallingEdge(dut.clk)
    dut.perf_phase_set.value = 1
    dut.perf_phase_value.value = phase
    await FallingEdge(dut.clk)
    dut.perf_phase_set.value = 0
    pins = Counter()
    rows = {}
    async def observe_pins():
        while True:
            await FallingEdge(dut.clk_mem)
            await Timer(4999,unit='ps')
            if not int(dut.perf_en.value):continue
            packed=int(dut.sdram_pins.value)
            if packed >> 18:continue
            command,bank,address=(packed >> 15)&7,(packed >> 13)&3,packed&0x1fff
            if command in COMMANDS:pins[COMMANDS[command]]+=1
            if command==0b011:rows[bank]=address
            elif command in (0b101,0b100):
                # #239 geometry, independently decoded from physical pins.
                byte=(bank<<24)|(rows[bank]<<12)|((address&0x3ff)<<2)
                region='data' if (RAM+byte)>>4 in data_lines else 'code'
                pins[f'{COMMANDS[command]}_{region}']+=1
    observer=cocotb.start_soon(observe_pins())
    stopped = None
    for cycle in range(cycles):
        await FallingEdge(dut.clk)
        dut.perf_en.value = 1
        await Timer(1, unit='ns')
        await ReadOnly()
        if stopped is None and int(dut.retire_valid.value) and retire(dut)['pc'] == stop:
            stopped = cycle
    await FallingEdge(dut.clk)
    dut.perf_en.value = 0
    observer.cancel()
    assert stopped is not None, 'program did not reach its stop loop'
    await FallingEdge(dut.clk)
    dut.perf_dump.value = 1
    await FallingEdge(dut.clk)
    dut.perf_dump.value = 0
    for _ in range(8):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.perf_dumped.value):
            break
    raw = parse_counters(Path('perf_counters.txt').read_text())
    return raw, pins


PHASE = {'cache': 1, 'translation': 2}


def total(raw, name, phase):
    return raw.counters.get(name, {}).get(phase, 0)


def check_pins(raw, pins, phase):
    for name in ('activate', 'read', 'write', 'precharge', 'refresh', 'mode'):
        got = total(raw, f'sdram.cmd.{name}', phase)
        assert got == pins[name], f'sdram {name}: {got} != {pins[name]}'
    grants = sum(total(raw, f'mc.grant.{k}', phase) for k in ('fetch', 'fill', 'data', 'write'))
    assert grants == pins['read'] + pins['write'] == pins['activate'], 'MC grants vs closed-row commands'


@cocotb.test()
async def perf_directed(dut):
    assert int(os.environ['DV_CLOCK_HZ']) == 25_000_000
    await initialize(dut)
    source_model=install(dut)
    source_model.mc_observer=cocotb.start_soon(observe_mc_edges(dut,source_model))
    configure(dut)
    original = Path.cwd()
    try:
        for label in ('cache', 'translation'):
            directory = original / label
            directory.mkdir(exist_ok=True)
            os.chdir(directory)
            source, names = (program_a()[:2] if label == 'cache' else program_b())
            words, stop, _symbols = compile_program(source, names, strict_log=directory / 'compiler.log')
            phase = PHASE[label]
            raw, pins = await run_program(dut, words, stop, 30_000, phase, DATA_LINES[label])
            check = consistency(raw, from_reset=False, burst_beats=4)
            assert check['pass'], [c for c in check['checks'] if not c['pass']]
            check_pins(raw, pins, phase)
            if label == 'cache':
                # ISA-level expectations (program A, 4-way sets).
                merged = total(raw, 'dc.read_miss_merged', phase) + total(raw, 'dc.write_miss_merged', phase)
                misses = total(raw, 'dc.core_read_miss', phase) + total(raw, 'dc.write_miss', phase) - merged
                assert total(raw, 'dc.write_miss', phase) == 5, total(raw, 'dc.write_miss', phase)
                assert total(raw, 'dc.core_read_miss', phase) >= 2, 'cold DATA and ALLOCATE must miss'
                assert misses == pins['read_data'] == total(raw, 'mc.grant.fill', phase), (misses, pins)
                assert total(raw, 'dc.writeback', phase) == pins['write'] == pins['write_data'] >= 1, pins
                assert total(raw, 'mc.post.line_write', phase) == total(raw, 'dc.writeback', phase)
                assert total(raw, 'ic.far_read', phase) == pins['read_code'] == total(raw, 'mc.grant.fetch', phase)
                assert total(raw, 'pmon.DTLB_ACCESS', phase) == 0, 'bare accesses are not TLB accesses'
            else:
                assert total(raw, 'pmon.DTLB_MISS', phase) == 1 and total(raw, 'pmon.DTLB_ACCESS', phase) == 2
                pte_misses = total(raw, 'dc.pte_read_miss', phase)
                # Atomic warm-up misses refill without a core read miss (PMON HAS);
                # a read miss merged into a fill in flight requests none.
                assert total(raw, 'dc.read_miss', phase) - total(raw, 'dc.read_miss_merged', phase) + \
                    total(raw, 'dc.write_miss', phase) - total(raw, 'dc.write_miss_merged', phase) + \
                    total(raw, 'dc.warm_miss', phase) == pins['read_data'] == total(raw, 'mc.grant.fill', phase), pins
                assert total(raw, 'ic.far_read', phase) == pins['read_code'] == total(raw, 'mc.grant.fetch', phase)
                assert total(raw, 'dc.pte_read', phase) >= 2 and pte_misses <= 2
                # One logical D-TLB miss; each PTE read that misses the D-cache
                # drops the attempt and walks again (PMON WALK_ATTEMPT/PTE_RETRY).
                retries = total(raw, 'pmon.PTE_RETRY', phase)
                assert retries == pte_misses, (retries, pte_misses)
                assert total(raw, 'mmu.walk.data', phase) == total(raw, 'pmon.WALK_ATTEMPT', phase) == 1 + retries
                assert total(raw, 'mmu.walk.fetch', phase) == 0 and total(raw, 'mmu.walk.drop', phase) == retries
                assert total(raw, 'mmu.eval0.leaf_page', phase) == 1, '4 KiB leaf at the second level'
                assert total(raw, 'mmu.eval1.leaf_megapage', phase) == 0
                assert total(raw, 'mmu.eval1.pointer', phase) >= 1
                walks = raw.hist_stats['mmu.walk_latency.data'][phase][0]
                assert walks == 1 + retries, walks
                assert total(raw, 'core.refetch', phase) == 2, total(raw, 'core.refetch', phase)
                # The satp write and the sfence.vma are each one invalidation
                # request (#323), counted by form; no satp read occurs
                assert total(raw, 'xlate.flush.satp_write', phase) == 1
                assert total(raw, 'xlate.flush.sfence_all', phase) == 1
                assert total(raw, 'xlate.flush.satp_read', phase) == 0
                assert total(raw, 'cpi.CPI_ATOMIC', phase) > 0 and total(raw, 'pmon.ATOMIC_HOLD', phase) > 0
            cocotb.log.info('%s: counters exact; SDRAM pins %s', label, dict(pins))
        assert source_model.mc_edges.read_counts[2]>0, 'no actual fill/TQ enqueue coverage'
        assert source_model.mc_edges.write_counts[1]>0, 'no actual eviction-line post coverage'
        (original/'mc-preedge-directed.json').write_text(json.dumps(dict(
            reads=source_model.mc_edges.read_counts,writes=source_model.mc_edges.write_counts,
            held=source_model.mc_edges.held_counts,
            preedge_rows=source_model.mc_edges.rows),indent=2)+'\n')
    finally:
        os.chdir(original)
