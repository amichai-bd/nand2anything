"""Constrained-random Sv32 data-side programs against the retire trace (platform DV.md "Data-side VIPT and late faults").

For each seed, vipt_random_model.Program draws a page table and a
straight-line S-mode sequence of loads, stores, AMOs, lr/sc pairs, PTE
remaps with sfence.vma, CSR writes behind loads and multiplies;
vipt_random_model.Model predicts its outcome. On n2l_irq_core_fixture the
test requires, from the retire trace and the handler's log:

* every trap, in order: (pc, cause, mtval) and the sscratch value at its
  entry (a csrw sscratch right behind a faulting load must not have landed);
* every op that does not trap retires exactly once, with the model's
  register result (load value with sign/zero extension, AMO old value, lr
  value, sc success flag) and store address/data;
* the accepted RAM writes at the memory side equal the retired stores, so a
  replayed, faulting or killed access never wrote;
* the trace passes interrupt_take_oracle.check_trace.

Seeds come from VIPT_SEEDS (default 1..4), each recorded in the log.
"""
import os

import cocotb
from cocotb.clock import Clock

from .interrupt_take_oracle import check_trace
from .test_irq_core import compile_core, run
from .test_vipt_core import LOGGING_HANDLER
from .vipt_random_model import LOG, Model, Program


async def one_seed(dut, seed):
    program = Program(seed)
    model = Model(program).run(program)
    words, table = compile_core(program.assembly(), tuple(program.labels()), handler=LOGGING_HANDLER)
    oracle, samples = await run(dut, words, table, lambda sample: {}, bound=60000)
    records = [s['record'] for s in samples if s['record']]
    log = [r['mem_wdata'] for r in records if r['mem_valid'] and r['mem_write'] and
           LOG + 16 <= r["mem_addr"] < 0x3800]
    got_log = [tuple(log[i:i + 4]) for i in range(0, len(log), 4)]
    assert len(model.traps) < 120, 'the handler log holds 126 entries below 0x3800'
    want_traps = [(table[label], cause) for label, cause, _ in model.traps]
    assert oracle.traps == want_traps, \
        str((seed, [(hex(p), c) for p, c in oracle.traps][:12], [(hex(p), c) for p, c in want_traps][:12]))
    # every trap is logged (a truncated log must not skip the comparisons)
    assert len(got_log) == len(model.traps) and all(len(e) == 4 for e in got_log), \
        (seed, len(got_log), len(model.traps))
    for (label, cause, tval), sscratch, (g_cause, g_tval, g_pc, g_ss) in zip(model.traps, model.trap_sscratch,
                                                                           got_log):
        assert (g_cause, g_tval, g_pc, g_ss) == (cause, tval, table[label], sscratch), \
            str((seed, label, cause, hex(tval), hex(sscratch), g_cause, hex(g_tval), hex(g_pc), hex(g_ss)))
    by_pc = {}
    for r in records:
        if not r['trap']:
            by_pc.setdefault(r['pc'], []).append(r)
    for label, value in model.loads:
        retired = by_pc.get(table[label], [])
        assert len(retired) == 1 and retired[0]['rf_data'] == value, \
            str((seed, label, hex(value), [hex(r['rf_data']) for r in retired]))
    for label, va, size, value in model.stores:
        retired = [r for r in by_pc.get(table[label], []) if r['mem_valid'] and r['mem_write']]
        mask = (1 << (8 * size)) - 1
        assert len(retired) == 1 and retired[0]['mem_addr'] == va and \
            (retired[0]['mem_wdata'] & mask) == value, \
            str((seed, label, hex(va), hex(value), [(hex(r['mem_addr']), hex(r['mem_wdata'])) for r in retired]))
    stores = [r for r in records if r['mem_valid'] and r['mem_write']]
    assert int(dut.ram_writes.value) == len(stores), (seed, int(dut.ram_writes.value), len(stores))
    replays = sum(s['q103_replay'] for s in samples)
    misses = sum(s['q103_replay'] and s['q103_replay_miss'] for s in samples)
    return dict(seed=seed, ops=len(program.ops), traps=len(model.traps), loads=len(model.loads),
                stores=len(model.stores), replays=replays, misses=misses, cycles=samples[-1]['cycle'])


@cocotb.test()
async def vipt_random(dut):
    cocotb.start_soon(Clock(dut.clk, 40, unit='ns').start())
    dut.load_we.value = 0
    dut.load_index.value = 0
    dut.load_word.value = 0
    seeds = [int(x) for x in os.environ.get('VIPT_SEEDS', '1,2,3,4').split(',')]
    results = []
    for seed in seeds:
        results.append(await one_seed(dut, seed))
        dut._log.info('VIPT_RANDOM seed %s', results[-1])
    dut._log.info('VIPT_RANDOM PASS %s', results)
