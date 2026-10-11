"""Focused interrupt acceptance on the real core (platform DV.md "Interrupt acceptance").

n2l_irq_core_fixture runs compiled programs on n2l_cpu over an ideal memory;
the test drives the data-cache readiness and the interrupt lines cycle by
cycle and samples read-only control taps. Each scenario checks the retire
trace (interrupt_take_oracle.check_trace plus exact trap pcs) and the cycle
of acceptance:

* dmem_wait: a timer interrupt raised while a load waits for the data cache
  (ready held low) is accepted while the slot still waits; no lookup is
  presented in that cycle; the load re-executes after mret.
* tlb_first_cycle: an S-level SSIP made deliverable by `csrsi sstatus` is
  accepted on the next load in Q102H (its D-TLB lookup, which would miss,
  happens only in Q103H); no walk request is presented; after sret the load
  misses in Q103H, is replayed, walks as a held slot, and hits.
* walk_in_flight: a timer interrupt raised while the replayed load's walk is
  in flight is not accepted until the walk ends.
* settle: a CLINT-style write-through MSIP store interrupts the second
  instruction after it (none is taken while the store is unverified in
  Q103H), a registered device-line store also the second, and mip reads
  right after an MSIP store see it (the CSR read waits); both waits occur.
* memory_chain: 1/2/8 back-to-back stores plus a dependent load/branch;
  exact request spacing and the first eligible branch cycle, no extra delay.
* latency: a line raised in an ALU stream is accepted one edge after it is
  sampled into mip (one edge later than with the live lines).
* cone: the static-timing proxy. In every cycle of an S-mode Sv32 kernel
  whose loads take their address from the previous load's data (forwarded
  from Q105H into the Q102H address), with timer interrupts raised every few
  cycles, the test perturbs between clock edges the Q105H load word (page,
  megapage and misalignment bits of the Q102H address), the platform access
  check (which now decides the Q103H late verdict), the data-cache
  readiness and the interrupt lines. irq_take and the redirect into the
  fetch must not change under any perturbation, nor the Q101H/Q102H stall
  under any but the cache readiness, while the taps show the perturbations
  do reach the Q102H address, the Q103H verdict and the cache wait.
  Perturbations are undone before the next edge.
"""
import os
from pathlib import Path
import subprocess

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer

from .interrupt_take_oracle import MEI, MSI, MTI, SSI, check_trace
from .linux_driver import retire
from src.nand2linux.tools.linux_software import check_tool

FLAG = 0x900
ACK = 0x904
PASS, FAIL = 0x600d, 0xbad
TAPS = ('irq_take', 'dmem_wait', 'mmu_wait', 'mmu_data_walk', 'settle_ctrl', 'settle_source',
        'replay', 'data_lookup', 'walk_request', 'valid_Q102H', 'pc_Q102H', 'redirect',
        'ready_Q101H', 'q103_replay', 'q103_replay_miss', 'replay_kill', 'q103_issue',
        'debug_halted', 'muldiv_start', 'muldiv_busy', 'muldiv_valid', 'muldiv_result')

TAIL = f'''
pass_end:
    li t3, {FLAG}
    li t4, {PASS}
    sw t4, 0(t3)
stop:
    j stop
fail:
    li t3, {FLAG}
    li t4, {FAIL}
    sw t4, 0(t3)
    j stop
'''

# Machine handler: acknowledge to the testbench, clear the device sources
M_HANDLER = f'''
mhandler:
    csrrw t0, mscratch, t0
    li t0, {ACK}
    sw t0, 0(t0)
    li t0, 0x02000000
    sw zero, 0(t0)
    li t0, 0x10000000
    sw zero, 0(t0)
    csrrw t0, mscratch, t0
    mret
'''


def compile_core(body, symbols, handler=M_HANDLER):
    """Assemble at address 0 for the fixture memory; returns (words, table)."""
    out = Path.cwd() / 'irq_core'
    out.mkdir(exist_ok=True)
    source, elf, binary = out / 'test.S', out / 'test.elf', out / 'test.bin'
    source.write_text('.section .text\n.global _start\n_start:\n' + body + TAIL + handler)
    gcc = 'riscv64-unknown-elf-gcc'
    check_tool(gcc, '13.2.0')
    subprocess.run([gcc, '-march=rv32ima_zicsr_zifencei', '-mabi=ilp32', '-nostdlib',
                    '-nostartfiles', '-mno-relax', '-Wl,--build-id=none', '-Wl,-Ttext=0',
                    str(source), '-o', str(elf)], check=True, timeout=20)
    subprocess.run(['riscv64-unknown-elf-objcopy', '-O', 'binary', str(elf), str(binary)],
                   check=True, timeout=10)
    nm = subprocess.run(['riscv64-unknown-elf-nm', str(elf)], check=True, timeout=10,
                        capture_output=True, text=True).stdout
    table = {line.split()[-1]: int(line.split()[0], 16)
             for line in nm.splitlines() if len(line.split()) == 3}
    data = binary.read_bytes()
    words = [int.from_bytes(data[i:i + 4], 'little') for i in range(0, len(data), 4)]
    return words, {name: table[name] for name in ('stop',) + tuple(symbols)}


M_ENTRY = '''
    la t0, mhandler
    csrw mtvec, t0
'''


async def run(dut, words, table, driver, bound=3000):
    """Load under reset, run until `stop` retires; the driver sees every
    cycle's taps and retire record and returns the inputs for the next cycle."""
    dut.rst.value = 1
    dut.data_ready.value = 1
    dut.debug_halt.value = 0
    dut.timer_irq.value = 0
    dut.ext_irq.value = 0
    dut.rdata_flip.value = 0
    dut.fault_force.value = 0
    for index, word in enumerate(words):
        await FallingEdge(dut.clk)
        dut.load_we.value = 1
        dut.load_index.value = index
        dut.load_word.value = word
    await FallingEdge(dut.clk)
    dut.load_we.value = 0
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    records, samples = [], []
    for cycle in range(bound):
        await RisingEdge(dut.clk)
        await ReadOnly()
        sample = {name: int(getattr(dut, name).value) for name in TAPS}
        sample['cycle'] = cycle
        record = retire(dut) if int(dut.retire_valid.value) else None
        sample['record'] = record
        samples.append(sample)
        if record:
            records.append(record)
        inputs = driver(sample)
        await FallingEdge(dut.clk)
        for name, value in inputs.items():
            getattr(dut, name).value = value
        if record and record['pc'] == table['stop']:
            break
    else:
        raise AssertionError(('irq core: program bound', len(records),
                              [(hex(r['pc']), r['trap'], hex(r['trap_cause'])) for r in records[-12:]]))
    flags = [r['mem_wdata'] for r in records if r['mem_valid'] and r['mem_write'] and
             r['mem_addr'] == FLAG]
    assert flags == [PASS], [hex(f) for f in flags]
    return check_trace(records), samples


def takes(samples):
    return [s for s in samples if s['irq_take']]


async def scenario_dmem_wait(dut):
    words, table = compile_core(M_ENTRY + '''
    li t0, 0x80
    csrw mie, t0
    csrsi mstatus, 8
    li s0, 0x800
    li t1, 0x1234
    sw t1, 0(s0)
    nop
    nop
    nop
    nop
target:
    lw a0, 0(s0)
    li t2, 0x1234
    bne a0, t2, fail
    j pass_end
''', ('target',))
    state = dict(phase='run', wait_cycles=0, raised=None)

    def driver(sample):
        record = sample['record']
        if record and record['mem_valid'] and record['mem_write'] and record['mem_addr'] == ACK:
            state['phase'] = 'acked'
        if state['phase'] == 'run' and sample['valid_Q102H'] and sample['pc_Q102H'] == table['target']:
            state['phase'] = 'held'
            state['raised'] = sample['cycle']
        if state['phase'] == 'held':
            state['wait_cycles'] += 1
            assert state['wait_cycles'] < 8, 'interrupt not accepted while the load waits'
            if sample['irq_take']:
                state['phase'] = 'taken'
        return dict(data_ready=int(state['phase'] != 'held'),
                    timer_irq=int(state['phase'] in ('held', 'taken')))

    oracle, samples = await run(dut, words, table, driver)
    accepted = takes(samples)
    assert len(accepted) == 1, accepted
    take = accepted[0]
    assert take['dmem_wait'] and not take['data_lookup'] and take['pc_Q102H'] == table['target'], take
    assert oracle.traps == [(table['target'], MTI)], oracle.traps
    loads = [r for r in (s['record'] for s in samples) if r and r['pc'] == table['target'] and not r['trap']]
    assert len(loads) == 1 and loads[0]['mem_rdata'] == 0x1234, loads
    return dict(take_on_dmem_wait=1, latency=take['cycle'] - state['raised'])


async def scenario_tlb(dut):
    words, table = compile_core(M_ENTRY + '''
    la t0, shandler
    csrw stvec, t0
    li t0, 0x4000
    li t1, 0xcf
    sw t1, 0(t0)
    li t1, 0x1401
    sw t1, 0x400(t0)
    li t0, 0x5000
    li t1, 0x18c7
    sw t1, 0(t0)
    li t1, 0x1cc7
    sw t1, 4(t0)
    li t0, 0x6000
    li t1, 0x1111
    sw t1, 0(t0)
    li t0, 0x7000
    li t1, 0x2222
    sw t1, 0(t0)
    li t0, 0x80000004
    csrw satp, t0
    sfence.vma
    li t0, 2
    csrw mideleg, t0
    li t0, 0x82
    csrw mie, t0
    li t0, 0x800
    csrw mstatus, t0
    la t0, s_code
    csrw mepc, t0
    mret
s_code:
    li s0, 0x40000000
    li s1, 0x40001000
    csrsi sip, 2
    csrsi sstatus, 2
target1:
    lw a0, 0(s0)
    li t2, 0x1111
    bne a0, t2, fail
    nop
    nop
target2:
    lw a1, 0(s1)
after2:
    li t2, 0x2222
    bne a1, t2, fail
    j pass_end
shandler:
    csrci sip, 2
    sret
''', ('target1', 'target2', 'after2'))
    state = dict(phase='run', walk_seen=False)

    def driver(sample):
        record = sample['record']
        if record and record['mem_valid'] and record['mem_write'] and record['mem_addr'] == ACK:
            state['phase'] = 'acked'
        if (state['phase'] == 'run' and sample['mmu_data_walk'] and sample['valid_Q102H'] and
                sample['pc_Q102H'] == table['target2']):
            state['phase'] = 'raised'
            state['walk_seen'] = True
        return dict(timer_irq=int(state['phase'] == 'raised'))

    oracle, samples = await run(dut, words, table, driver, bound=4000)
    first = [s for s in takes(samples) if s['pc_Q102H'] == table['target1']]
    assert len(first) == 1, first
    assert not first[0]['mmu_data_walk'] and not first[0]['walk_request'], first
    assert state['walk_seen']
    assert not any(s['irq_take'] and s['mmu_data_walk'] for s in samples)
    # The first execution of each load misses in Q103H and is replayed once
    # (the replay sample shows the younger slot in Q102H; the final flag
    # store also misses once, on the identity megapage)
    missed = {s['pc_Q102H'] - 4 for s in samples if s['q103_replay'] and s['q103_replay_miss']}
    assert {table['target1'], table['target2']} <= missed, sorted(hex(p) for p in missed)
    misses = len(missed)
    # The timer lands on the walked load once its walk has ended (its
    # registered answer) or on its successor
    assert oracle.traps[0] == (table['target1'], SSI), oracle.traps
    assert len(oracle.traps) == 2 and oracle.traps[1][1] == MTI and \
        oracle.traps[1][0] in (table['target2'], table['after2']), \
        [(hex(p), hex(c)) for p, c in oracle.traps]
    return dict(take_before_q103_miss=1, q103_misses=misses)


async def scenario_settle(dut):
    words, table = compile_core(M_ENTRY + '''
    li a0, 0x02000000
    li a1, 1
    li a2, 0x10000000
    li t0, 8
    csrw mie, t0
    csrsi mstatus, 8
    sw a1, 0(a0)
e1:
    addi s0, s0, 1
e1n:
    li t0, 0x800
    csrw mie, t0
    sw a1, 0(a2)
e2a:
    addi s0, s0, 1
e2b:
    addi s0, s0, 1
    csrci mstatus, 8
    sw a1, 0(a0)
    csrr t1, mip
    andi t1, t1, 8
    beqz t1, fail
    sw zero, 0(a0)
    csrr t1, mip
    andi t1, t1, 8
    bnez t1, fail
    j pass_end
''', ('e1n', 'e2b'))
    oracle, samples = await run(dut, words, table, lambda sample: {})
    # The CLINT-style store's MSIP reaches mip while the store is in Q104H:
    # its successor ran ahead (no interrupt is taken while the store is still
    # unverified in Q103H), the next instruction takes it. The device-line
    # store's interrupt lands on the second instruction after it, as before
    assert oracle.traps == [(table['e1n'], MSI), (table['e2b'], MEI)], \
        [(hex(p), hex(c)) for p, c in oracle.traps]
    ctrl = sum(s['settle_ctrl'] for s in samples)
    source = sum(s['settle_source'] for s in samples)
    assert ctrl >= 3 and source >= 1, (ctrl, source)
    assert not any(s['irq_take'] and s['replay'] for s in samples)
    return dict(settle_replay_ctrl=ctrl, settle_replay_source=source)


async def scenario_memory_chain(dut):
    """A known finite II1 burst may defer MSI, but adds no acceptance slack.

    The ideal-memory fixture accepts one request per cycle. For each burst,
    the CLINT store and every following RAM access occupy Q103 in order.
    A dependent branch then waits exactly two load-use cycles (the final
    load in Q103 and Q104); its next cycle is the first eligible one.
    These timings come from the pipeline/guard contract, not irq_take.
    """
    results = []
    for count in (1, 2, 8):
        stores = ''.join(f'    sw a1, {4 * index}(a2)\n' for index in range(count))
        words, table = compile_core(M_ENTRY + '''
    li a0, 0x02000000
    li a1, 1
    li a2, 0x800
    li t0, 8
    csrw mie, t0
    csrsi mstatus, 8
raise:
    sw a1, 0(a0)
first:
''' + stores + f'''
load:
    lw t1, {4 * (count - 1)}(a2)
branch:
    bne t1, a1, fail
    j pass_end
''', ('raise', 'first', 'load', 'branch'))
        oracle, samples = await run(dut, words, table, lambda sample: {})
        assert oracle.traps == [(table['branch'], MSI)], oracle.traps
        accepted = takes(samples)
        assert len(accepted) == 1, accepted
        take = accepted[0]
        # The initial (pre-handler) execution's last memory issue is the
        # named load. Count/spacing pin the entire finite unverified chain.
        issued = [s for s in samples if s['cycle'] < take['cycle'] and s['q103_issue']
                  and s['pc_Q102H'] >= table['first']]
        assert len(issued) == count + 2, (count, issued)
        assert [s['cycle'] - issued[0]['cycle'] for s in issued] == list(range(count + 2)), issued
        assert issued[-1]['pc_Q102H'] == table['branch'], issued[-1]
        eligible_cycle = issued[-1]['cycle'] + 2
        assert take['cycle'] == eligible_cycle, ('first eligible cycle', take, eligible_cycle)
        before = [s for s in samples if issued[-1]['cycle'] <= s['cycle'] < eligible_cycle]
        assert len(before) == 2 and all(s['replay'] and not s['irq_take'] for s in before), before
        accesses = [s['record'] for s in samples if s['record'] and
                    table['first'] <= s['record']['pc'] <= table['load']]
        assert len(accesses) == count + 1 and all(r['mem_valid'] and not r['trap'] for r in accesses), accesses
        assert accesses[-1]['mem_rdata'] == 1, accesses[-1]
        results.append(dict(stores=count, unverified_accesses=count + 2,
                            load_issue_to_take=take['cycle'] - issued[-1]['cycle']))
    return results


async def scenario_latency(dut):
    sled = 'addi s0, s0, 1\n' * 64
    words, table = compile_core(M_ENTRY + '''
    li t0, 0x80
    csrw mie, t0
    csrsi mstatus, 8
sled:
''' + sled + '''
    j pass_end
''', ('sled',))
    state = dict(phase='run', raised=None)

    def driver(sample):
        record = sample['record']
        if record and record['mem_valid'] and record['mem_write'] and record['mem_addr'] == ACK:
            state['phase'] = 'acked'
        if state['phase'] == 'run' and sample['valid_Q102H'] and \
                sample['pc_Q102H'] == table['sled'] + 4 * 20:
            state['phase'] = 'raised'
            state['raised'] = sample['cycle']
        return dict(timer_irq=int(state['phase'] == 'raised'))

    oracle, samples = await run(dut, words, table, driver)
    accepted = takes(samples)
    assert len(accepted) == 1 and len(oracle.traps) == 1, accepted
    # The line is driven after the falling edge of the raise cycle and
    # sampled into mip at the next rising edge; the decision is visible right
    # after that edge and the trap redirect lands one edge later (with the
    # live lines of the base design it landed on that same first edge)
    latency = accepted[0]['cycle'] - state['raised']
    assert latency == 1, latency
    return dict(line_to_take_cycles=latency)


PAGE_SETUP = """
    li t0, 0x4000
    li t1, 0xcf
    sw t1, 0(t0)
    li t1, 0x1401
    sw t1, 0x400(t0)
    li t0, 0x5000
    li t1, 0x18c7
    sw t1, 0(t0)
    li t1, 0x1cc7
    sw t1, 4(t0)
"""

# (knob, perturbed value) applied between edges; the quiet value is 0 except
# for data_ready (1)
KNOBS = (('rdata_flip', 0x0000f000), ('rdata_flip', 0x80000000), ('rdata_flip', 0x00000002),
         ('fault_force', 1), ('data_ready', 0), ('timer_irq', None), ('ext_irq', None))


async def scenario_cone(dut):
    words, table = compile_core(M_ENTRY + PAGE_SETUP + """
    li t0, 0x6000
    li t1, 0x40001000
    li t2, 16
cone_init:
    sw t1, 0(t0)
    addi t0, t0, 4
    addi t1, t1, 8
    addi t2, t2, -1
    bnez t2, cone_init
    li t0, 0x80000004
    csrw satp, t0
    sfence.vma
    li t0, 0x80
    csrw mie, t0
    li t0, 0x800
    csrw mstatus, t0
    la t0, cone_s
    csrw mepc, t0
    mret
cone_s:
    li s0, 0x40000000
    li s2, 96
cone_loop:
    andi t1, s2, 15
    slli t1, t1, 2
    add t1, t1, s0
    lw a0, 0(t1)
    lw a1, 0(a0)
    sw s2, 4(a0)
    addi s2, s2, -1
    bnez s2, cone_loop
    j pass_end
""", ())
    dut.rst.value = 1
    for name, value in (('debug_halt', 0), ('data_ready', 1), ('timer_irq', 0), ('ext_irq', 0), ('rdata_flip', 0),
                        ('fault_force', 0)):
        getattr(dut, name).value = value
    for index, word in enumerate(words):
        await FallingEdge(dut.clk)
        dut.load_we.value = 1
        dut.load_index.value = index
        dut.load_word.value = word
    await FallingEdge(dut.clk)
    dut.load_we.value = 0
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    records = []
    stats = dict(cycles=0, take_cycles=0, sensitive=0, sensitive_ready=0, reach_address=0,
                 reach_verdict=0, reach_ready=0, q103_cycles=0)
    timer = 0
    for cycle in range(12000):
        await RisingEdge(dut.clk)
        await ReadOnly()
        record = retire(dut) if int(dut.retire_valid.value) else None
        if record:
            records.append(record)
            if record['mem_valid'] and record['mem_write'] and record['mem_addr'] == ACK:
                timer = 0
        await FallingEdge(dut.clk)
        if record and record['pc'] == table['stop']:
            break
        if timer == 0 and cycle % 41 == 0:
            timer = 1
        dut.timer_irq.value = timer
        await Timer(1, unit='ns')
        quiet = (int(dut.irq_take.value), int(dut.redirect.value))
        quiet_ready = int(dut.ready_Q101H.value)
        quiet_va, quiet_dmem = int(dut.vaddr_Q102H.value), int(dut.dmem_wait.value)
        quiet_verdict = int(dut.q103_replay.value)
        stats['cycles'] += 1
        stats['take_cycles'] += quiet[0]
        stats['q103_cycles'] += int(dut.q103_issue.value) or quiet_verdict
        for name, value in KNOBS:
            knob = getattr(dut, name)
            rest = int(knob.value)
            knob.value = (1 - rest) if value is None else value
            await Timer(1, unit='ns')
            if (int(dut.irq_take.value), int(dut.redirect.value)) != quiet:
                stats['sensitive'] += 1
                stats.setdefault('sensitive_knobs', []).append(
                    (name, value, quiet, int(dut.irq_take.value), int(dut.redirect.value),
                     hex(int(dut.pc_Q102H.value))))
            # the data cache's admission is a legitimate (address-free) input
            # of the Q102H stall; nothing else may move it
            if name != 'data_ready' and int(dut.ready_Q101H.value) != quiet_ready:
                stats['sensitive_ready'] += 1
            if name == 'rdata_flip' and int(dut.vaddr_Q102H.value) != quiet_va:
                stats['reach_address'] += 1
            if name == 'fault_force' and int(dut.q103_replay.value) != quiet_verdict:
                stats['reach_verdict'] += 1
            if name == 'data_ready' and int(dut.dmem_wait.value) != quiet_dmem:
                stats['reach_ready'] += 1
            knob.value = rest
            await Timer(1, unit='ns')
    else:
        raise AssertionError(('irq core: cone program bound', len(records),
                              [(hex(r['pc']), r['trap']) for r in records[-12:]]))
    flags = [r['mem_wdata'] for r in records if r['mem_valid'] and r['mem_write'] and
             r['mem_addr'] == FLAG]
    assert flags == [PASS], [hex(f) for f in flags]
    check_trace(records)
    if os.environ.get('IRQ_CORE_EXPECT_SENSITIVE'):
        return stats
    assert stats['sensitive'] == 0 and stats['sensitive_ready'] == 0, str(stats)
    assert (stats['take_cycles'] >= 8 and stats['reach_address'] >= 8 and
            stats['reach_verdict'] >= 8 and stats['reach_ready'] >= 8), stats
    return stats


@cocotb.test()
async def irq_core(dut):
    cocotb.start_soon(Clock(dut.clk, 40, unit='ns').start())
    dut.load_we.value = 0
    dut.load_index.value = 0
    dut.load_word.value = 0
    results = {}
    scenarios = (scenario_dmem_wait, scenario_tlb, scenario_settle, scenario_memory_chain, scenario_latency,
                 scenario_cone, scenario_divider_control)
    selected = os.environ.get('IRQ_CORE_SCENARIOS')
    for scenario in scenarios:
        if selected and scenario.__name__ not in selected.split(','):
            continue
        results[scenario.__name__] = await scenario(dut)
    dut._log.info('IRQ_CORE PASS %s', results)


async def scenario_divider_control(dut):
    """A live divider across architectural trap, late replay and debug hold."""
    counts = {}
    arithmetic = '''
    li s0, -1
    li s1, 3
target:
    divu a0, s0, s1
    remu a1, s0, s1
    li t2, 0x55555555
    bne a0, t2, fail
    bnez a1, fail
    j pass_end
'''
    words, table = compile_core(M_ENTRY + '''
    li t0, 0x80
    csrw mie, t0
    csrsi mstatus, 8
''' + arithmetic, ('target',))
    state = dict(raised=False, acked=False)

    def interrupt_driver(sample):
        if sample['pc_Q102H'] == table['target'] and sample['muldiv_busy'] and not sample['muldiv_valid']:
            state['raised'] = True
        record = sample['record']
        if record and record['mem_valid'] and record['mem_write'] and record['mem_addr'] == ACK:
            state['acked'] = True
        return dict(timer_irq=int(state['raised'] and not state['acked']))

    oracle, samples = await run(dut, words, table, interrupt_driver)
    assert state['raised'] and state['acked']
    assert oracle.traps == [(table['target'], MTI)], oracle.traps
    assert all(s['muldiv_valid'] for s in takes(samples)), takes(samples)
    target_records = [s['record'] for s in samples if s['record'] and s['record']['pc'] == table['target']]
    assert len(target_records) == 2 and [r['trap'] for r in target_records] == [1, 0]
    assert target_records[1]['rf_data'] == 0x55555555
    counts['interrupt_suppressed_result'] = 1

    words, table = compile_core(M_ENTRY + arithmetic, ('target',))
    state = dict(started=False, held=0)

    def debug_driver(sample):
        if not state['started'] and sample['pc_Q102H'] == table['target'] and sample['muldiv_busy']:
            state['started'] = True
        if state['started'] and state['held'] < 40:
            state['held'] += 1
            return dict(debug_halt=1)
        return dict(debug_halt=0)

    oracle, samples = await run(dut, words, table, debug_driver)
    held_done = [s for s in samples if s['debug_halted'] and s['muldiv_valid']]
    assert len(held_done) >= 5 and all(s['record'] is None and s['muldiv_result'] == 0x55555555 for s in held_done)
    assert not oracle.traps
    counts['debug_held_done_cycles'] = len(held_done)

    # A first-touch S-mode load's Q103 D-TLB miss replays and kills its
    # independent younger divide. The restarted pair must retire exactly once.
    words, table = compile_core(M_ENTRY + '''
    li t0, 0x4000
    li t1, 0xcf
    sw t1, 0(t0)
    li t1, 0x1401
    sw t1, 0x400(t0)
    li t0, 0x5000
    li t1, 0x18c7
    sw t1, 0(t0)
    li t0, 0x6000
    li t1, 0x1234
    sw t1, 0(t0)
    li s0, -1
    li s1, 3
    li s2, 0x40000000
    li t0, 0x80000004
    csrw satp, t0
    sfence.vma
    li t0, 0x800
    csrw mstatus, t0
    la t0, s_code
    csrw mepc, t0
    mret
s_code:
    lw a2, 0(s2)
target:
    divu a0, s0, s1
    remu a1, s0, s1
    li t2, 0x55555555
    bne a0, t2, fail
    bnez a1, fail
    li t2, 0x1234
    bne a2, t2, fail
    j pass_end
''', ('target',))
    oracle, samples = await run(dut, words, table, lambda sample: {}, bound=4000)
    killed = [s for s in samples if s['replay_kill'] and s['muldiv_busy']]
    assert killed and not oracle.traps, (killed, oracle.traps)
    retired = [s['record'] for s in samples if s['record'] and s['record']['pc'] == table['target']]
    assert len(retired) == 1 and retired[0]['rf_data'] == 0x55555555
    assert sum(s['muldiv_start'] and s['pc_Q102H'] == table['target'] for s in samples) == 2
    counts['late_replay_kills'] = len(killed)
    return counts
