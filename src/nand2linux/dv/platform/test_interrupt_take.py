"""Directed interrupt acceptance on the cached SoC (platform DV.md "Interrupt acceptance").

Four compiled programs run on n2l_halt_fixture over the pin-level SDRAM
model, public ports only:

* edges: exact (pc, cause) of every trap for CLINT/PLIC/UART-raised
  interrupts, CSR enables (mstatus.MIE, mie), mip reads right after a CLINT
  store, interrupts on a faulting load, a misaligned store, a divide, the
  dependent branch after an II1 RAM store/load, a CSR write and a branch,
  an AMO and a wfi (never interrupted: their successor is), and wfi wake-up with MIE clear;
* m_storm: a machine kernel run twice (interrupts off, then a self-re-arming
  timer storm plus testbench MSIP writes at seeded random cycles) with equal
  checksums and fault counts;
* s_sv32: a supervisor Sv32 kernel thrashing the D-TLB (walks), delegated
  page faults and SSIP, SIE toggles, machine timer interrupts from S;
* plic_uart: UART RX bytes at seeded random gaps through PLIC source 1 with
  claim/drain/complete in the handler, every byte in order.

Every program must store the pass signature exactly once, and its retire
trace must satisfy interrupt_take_oracle.check_trace (deliverability in the
architectural state, no effect of the interrupted instruction, exact xRET
return, no AMO/wfi interrupted). Public ports only; the RTL-state coverage
(interrupt on a data-cache or translation wait, settle replays) is the core
target n2l_irq_core. A JSON summary with per-program cycles and per-trap
retire cycles is written to interrupt-take.json for base comparison.
"""
import json
import os
import random
from pathlib import Path

import cocotb
from cocotb.triggers import ClockCycles, FallingEdge, ReadOnly, RisingEdge

from .interrupt_take_oracle import (EDGE_LABELS, MSI, SSI, UART_BYTES, check_trace,
                                    edge_expectation, program_edges, program_m_storm,
                                    program_plic_uart, program_s_sv32, uart_byte)
from .linux_driver import host, initialize, load_words, retire, tail
from .test_linux_extensions import compile_program

SIGNATURE_ADDRESS = 0x80003000
PASS_SIGNATURE = 0x600d0060
CLINT_MSIP = 0x02000000
# Per-program bound: SDRAM power-up and start-up allowance plus the program
PROGRAM_BOUND = 400000
async def run_program(dut, name, body, symbols=(), *, msip_gaps=None, uart_gaps=None):
    words, stop, table = compile_program(body, ('pass',) + tuple(symbols))
    await load_words(dut, words)
    start = int(dut.cycles.value)
    done = False
    rng = random.Random(f"{os.environ.get('DV_SEED', '85')}:{name}")

    async def msip_injector():
        await ClockCycles(dut.clk, 3000)
        while not done:
            await ClockCycles(dut.clk, rng.randint(*msip_gaps))
            if not done:
                await host(dut, CLINT_MSIP, 1)

    async def uart_injector():
        await ClockCycles(dut.clk, 6000)
        for index in range(UART_BYTES):
            await ClockCycles(dut.clk, rng.randint(*uart_gaps))
            await FallingEdge(dut.clk)
            dut.rx_byte.value = uart_byte(index)
            dut.rx_valid.value = 1
            await FallingEdge(dut.clk)
            dut.rx_valid.value = 0

    tasks = []
    if msip_gaps:
        tasks.append(cocotb.start_soon(msip_injector()))
    if uart_gaps:
        tasks.append(cocotb.start_soon(uart_injector()))
    records, cycles = [], []
    for _ in range(PROGRAM_BOUND):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.retire_valid.value):
            record = retire(dut)
            records.append(record)
            cycles.append(int(dut.cycles.value) - start)
            if record['pc'] == stop:
                break
    else:
        raise AssertionError(f'{name}: timeout tail={tail(dut)}')
    done = True
    for task in tasks:
        task.cancel()
    await FallingEdge(dut.clk)
    dut.rx_valid.value = 0
    dut.host_cmd.value = 0
    stores = [r for r in records if r['mem_valid'] and r['mem_write'] and
              r['mem_addr'] == SIGNATURE_ADDRESS]
    assert len(stores) == 1 and stores[0]['mem_wdata'] == PASS_SIGNATURE, \
        (name, [hex(r['pc']) for r in records[-16:]])
    oracle = check_trace(records)
    if name == 'edges':
        # II1 e8: both accesses complete once, before MSI interrupts the
        # dependent branch. Pin effects as well as the revised trap PC.
        memory = [(i, r) for i, r in enumerate(records)
                  if r['pc'] in (table['e8'], table['e8l'])]
        assert len(memory) == 2, ('e8 access count', memory)
        store, load = (r for _, r in memory)
        assert [store['pc'], load['pc']] == [table['e8'], table['e8l']], memory
        assert all(r['mem_valid'] and not r['trap'] and r['mem_addr'] == 0x80010040
                   for _, r in memory), memory
        assert store['mem_write'] and store['mem_wdata'] == 0x5a5a, store
        assert not load['mem_write'] and load['mem_rdata'] == 0x5a5a, load
        branch_traps = [i for i, r in enumerate(records)
                        if r['pc'] == table['e8b'] and r['trap']]
        assert len(branch_traps) == 1 and memory[-1][0] < branch_traps[0], branch_traps
    trap_cycles = [(hex(r['pc']), hex(r['trap_cause']), c)
                   for r, c in zip(records, cycles) if r['trap']]
    return oracle, table, dict(name=name, cycles=cycles[-1], retired=len(records),
                               interrupts=len(oracle.interrupts), traps=trap_cycles)


@cocotb.test()
async def interrupt_take(dut):
    await initialize(dut)
    summary, kinds = [], {}
    try:
        oracle, table, record = await run_program(dut, 'edges', program_edges(), EDGE_LABELS)
        summary.append(record)
        got = list(oracle.traps)
        want = edge_expectation(table)
        assert got == want, ('edges', [(hex(p), hex(c)) for p, c in got],
                             [(hex(p), hex(c)) for p, c in want])

        oracle, table, record = await run_program(dut, 'm_storm', program_m_storm(),
                                                  msip_gaps=(60, 700))
        summary.append(record)
        causes = {cause for _, cause, _ in oracle.interrupts}
        assert MSI in causes and len(causes) >= 2, causes
        for _, _, kind in oracle.interrupts:
            kinds[kind] = kinds.get(kind, 0) + 1

        oracle, table, record = await run_program(dut, 's_sv32', program_s_sv32(), ('s_edge',))
        summary.append(record)
        assert (table['s_edge'], SSI) in oracle.traps, 'S edge: successor of csrsi sip not interrupted'
        assert any(cause == SSI for _, cause, _ in oracle.interrupts)
        for _, _, kind in oracle.interrupts:
            kinds[kind] = kinds.get(kind, 0) + 1

        oracle, table, record = await run_program(dut, 'plic_uart', program_plic_uart(),
                                                  uart_gaps=(300, 1500))
        summary.append(record)
        for _, _, kind in oracle.interrupts:
            kinds[kind] = kinds.get(kind, 0) + 1
    finally:
        Path('interrupt-take.json').write_text(json.dumps(dict(
            seed=int(os.environ.get('DV_SEED', '85')), programs=summary, kinds=kinds),
            indent=2) + '\n')
    for kind in ('load', 'store', 'muldiv', 'branch', 'alu', 'csr'):
        assert kinds.get(kind, 0) >= 1, (kind, kinds)
    dut._log.info('INTERRUPT_TAKE PASS programs=%s kinds=%s',
                  [(r['name'], r['cycles'], r['interrupts']) for r in summary], kinds)
