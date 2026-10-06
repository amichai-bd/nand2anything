"""Directed data-side VIPT checks on the real core (platform DV.md "Data-side VIPT and late faults").

n2l_irq_core_fixture runs one S-mode Sv32 program over an ideal 64 KiB
memory. Every load/store is translated in Q103H (the D-TLB answers the
registered virtual address); a miss or fault there is replayed and the
re-execution walks or traps. The program exercises, with exact expected
(pc, cause, mtval) for every trap:

* synonyms: two virtual pages on one physical page (store through one,
  load through the other, back to back);
* load/store page faults (invalid PTE, read-only page, U page from S),
  load/store access faults (a frame outside the fixture's memory, and a
  level-0 table outside it: the walker's own PTE address check),
  misaligned load/store and a misaligned jalr target (carried to Q103H);
* the guard: a csrw right behind a faulting load must not commit before the
  trap (the handler logs sscratch at entry);
* MMIO gating: a store through a read-only mapping of the MSIP word must not
  write it; source-word reads pop exactly once per retired load, including
  after a D-TLB miss replay and never for a misaligned (faulting) load;
* a D-TLB-thrashing loop over twelve pages (replays, walks) with a checksum;
* SFENCE.VMA ordering after a PTE update, and an older load right before an
  sfence.vma;
* atomics: amoadd and lr/sc on a page first touched by the atomic (held-slot
  walk), an AMO on a read-only page (15), a misaligned AMO (6), lr on an
  invalid page (13);
* Bare/M atomics (amoadd, lr, sc, amoswap) to an unmapped address directly
  behind an ordinary RAM load/store must take their own access fault (5/7,
  mtval = their address) and issue nothing, and a RAM amoadd directly
  behind a faulting load must succeed: the atomic's platform check never
  takes the verdict of the older access in Q103H.

Side-effect counters of the fixture are compared with the retire trace:
accepted RAM writes, MSIP writes and source-word pops equal the retired
stores/loads that name them, so nothing replayed or faulting reached the
memory side. The trace also passes interrupt_take_oracle.check_trace.
"""
import os

import cocotb
from cocotb.clock import Clock

from .interrupt_take_oracle import check_trace
from .test_irq_core import compile_core, run

VA = 0x40000000
LOG = 0x3000
PAGE_ROOT, PAGE_L0 = 0x4000, 0x5000
PTE_RW, PTE_RO, PTE_URW = 0xc7, 0xc3, 0xd7


def leaf(pa, flags):
    return ((pa >> 12) << 10) | flags


# L0 index -> PTE (VA = 0x40000000 + index * 4 KiB)
MAP = {0: leaf(0x6000, PTE_RW), 1: leaf(0x6000, PTE_RW), 2: leaf(0x7000, PTE_RW),
       5: leaf(0x02000000, PTE_RW), 6: leaf(0x02000000, PTE_RO), 7: leaf(0x10000000, PTE_RW),
       8: 0, 9: leaf(0x8000, PTE_RO), 10: leaf(0x8000, PTE_URW), 11: leaf(0x20000, PTE_RW),
       24: leaf(0xe000, PTE_RW), 25: leaf(0xf000, PTE_RW)}
for index in range(12, 24):
    MAP[index] = leaf(0x9000 + (index % 5) * 0x1000, PTE_RW)

LOGGING_HANDLER = f'''
mhandler:
    csrrw t0, mscratch, t0
    li t0, 0x3800
    sw t1, 0(t0)
    sw t2, 4(t0)
    sw t3, 8(t0)
    li t1, {LOG}
    lw t2, 0(t1)
    slli t3, t2, 4
    add t3, t3, t1
    csrr t1, mcause
    sw t1, 16(t3)
    csrr t1, mtval
    sw t1, 20(t3)
    csrr t1, mepc
    sw t1, 24(t3)
    csrr t1, sscratch
    sw t1, 28(t3)
    addi t2, t2, 1
    li t1, {LOG}
    sw t2, 0(t1)
    csrr t1, mepc
    addi t1, t1, 4
    csrw mepc, t1
    lw t1, 0(t0)
    lw t2, 4(t0)
    lw t3, 8(t0)
    csrrw t0, mscratch, t0
    mret
'''


# Bare/M atomics directly behind an ordinary access (review of the Q103H
# platform check sharing): each atomic must be checked at its own address,
# never with the verdict of the older load/store still in Q103H. 0x20000 is
# outside the fixture's memory (access fault), 0x6000 is RAM.
M_ATOMICS = '''
    li s0, 0x6000
    li s1, 0x20000
    li t1, 42
    sw t1, 0(s0)
    nop
    nop
    nop
    lw t2, 0(s0)
ma_amo:
    amoadd.w t3, t1, (s1)
    lw t2, 0(s0)
ma_lr:
    lr.w t2, (s1)
    sw t1, 4(s0)
ma_sc:
    sc.w t3, t1, (s1)
    lw t2, 0(s0)
ma_swap:
    amoswap.w t3, t1, (s1)
ma_load_af:
    lw t2, 0(s1)
    amoadd.w t3, t1, (s0)
    li t2, 42
    bne t3, t2, fail
    lw t3, 0(s0)
    li t2, 84
    bne t3, t2, fail
'''


def setup():
    lines = ['    la t0, mhandler', '    csrw mtvec, t0', f'    li t0, {LOG}', '    sw zero, 0(t0)',
             f'    li t0, {PAGE_ROOT}', '    li t1, 0xcf', '    sw t1, 0(t0)',
             f'    li t1, {((PAGE_L0 >> 12) << 10) | 1:#x}', '    sw t1, 0x400(t0)',
             # VA 0x40400000: a level-1 pointer to a level-0 table outside
             # memory (the walker's own PTE check: access fault)
             f'    li t1, {((0x20000 >> 12) << 10) | 1:#x}', '    sw t1, 0x404(t0)',
             f'    li t0, {PAGE_L0}', '    li t2, 1024', '    mv t3, t0', 'clear_l0:',
             '    sw zero, 0(t3)', '    addi t3, t3, 4', '    addi t2, t2, -1', '    bnez t2, clear_l0']
    for index, pte in sorted(MAP.items()):
        if pte:
            lines += [f'    li t1, {pte:#x}', f'    sw t1, {4 * index}(t0)']
    lines += M_ATOMICS.splitlines()
    lines += [f'    li t0, {0x80000000 | (PAGE_ROOT >> 12):#x}', '    csrw satp, t0', '    sfence.vma',
              '    li t0, 0x800', '    csrw mstatus, t0', '    la t0, s_code', '    csrw mepc, t0',
              '    mret']
    return '\n'.join(lines) + '\n'


PROGRAM = setup() + f'''
s_code:
    li s0, {VA:#x}
    li s1, {VA + 0x1000:#x}
    li t1, 0x1234
    sw t1, 16(s0)
    lw t2, 16(s1)
    bne t2, t1, fail
    li t1, 0x5678
    sw t1, 20(s1)
    lw t2, 20(s0)
    bne t2, t1, fail
    li s8, {VA + 0x8000:#x}
    li s9, {VA + 0x9000:#x}
    li s10, {VA + 0xa000:#x}
    li s11, {VA + 0xb000:#x}
pf_load:
    lw t2, 0(s8)
pf_store:
    sw t1, 4(s9)
pf_user:
    lw t2, 8(s10)
af_load:
    lw t2, 8(s11)
af_store:
    sw t1, 12(s11)
    li t3, 0x40400000
af_pte_load:
    lw t2, 0(t3)
af_pte_store:
    sw t1, 4(t3)
mis_load:
    lw t2, 2(s0)
mis_store:
    sh t1, 1(s0)
    la t3, jump_target
    addi t3, t3, 2
mis_jump:
    jalr x0, 0(t3)
    j jump_done
jump_target:
    nop
    nop
jump_done:
    li t1, 0x111
    csrw sscratch, t1
    li t1, 0x222
gd_load:
    lw t2, 0(s8)
    csrw sscratch, t1
    csrr t2, sscratch
    bne t2, t1, fail
    li s2, {VA + 0x5000:#x}
    li s3, {VA + 0x6000:#x}
    li s4, {VA + 0x7000:#x}
    li t1, 1
    sw t1, 0(s2)
mm_ro_store:
    sw zero, 0(s3)
    lw t2, 0(s2)
    bne t2, t1, fail
    sw zero, 0(s2)
    sw t1, 0(s4)
    lw t2, 0(s4)
    bne t2, t1, fail
    lw t2, 0(s4)
    bnez t2, fail
    sw t1, 0(s4)
    sfence.vma
mm_mis_load:
    lw t2, 2(s4)
    lw t2, 0(s4)
    bne t2, t1, fail
    li t4, 3
    li s5, 0
miss_round:
    li t5, 12
    li t6, {VA + 0xc000:#x}
miss_store:
    sw t5, 32(t6)
    lw t3, 32(t6)
    add s5, s5, t3
    li t3, 0x1000
    add t6, t6, t3
    addi t5, t5, -1
    bnez t5, miss_store
    addi t4, t4, -1
    bnez t4, miss_round
    li t3, 234
    bne s5, t3, fail
    li s6, {VA + 0x18000:#x}
    li s7, {VA + 0x19000:#x}
    li t1, 0xaaaa
    sw t1, 0(s6)
    li t1, 0xbbbb
    sw t1, 0(s7)
    li t3, {PAGE_L0 + 4 * 24:#x}
    li t1, {leaf(0xf000, PTE_RW):#x}
    sw t1, 0(t3)
    lw t2, 0(s6)
    sfence.vma
    li t1, 0xaaaa
    bne t2, t1, fail
    lw t2, 0(s6)
    li t1, 0xbbbb
    bne t2, t1, fail
    li s6, {VA + 0x2000:#x}
    sw zero, 0(s6)
    li t1, 5
    amoadd.w t2, t1, (s6)
    lw t3, 0(s6)
    bne t3, t1, fail
    lr.w t2, (s6)
    li t1, 9
    sc.w t3, t1, (s6)
    bnez t3, fail
    lw t3, 0(s6)
    bne t3, t1, fail
amo_ro:
    amoadd.w t2, t1, (s9)
    addi t3, s6, 2
amo_mis:
    amoadd.w t2, t1, (t3)
lr_invalid:
    lr.w t2, (s8)
    j pass_end
'''

LABELS = ('ma_amo', 'ma_lr', 'ma_sc', 'ma_swap', 'ma_load_af', 'pf_load', 'pf_store', 'pf_user', 'af_load', 'af_store',
          'af_pte_load', 'af_pte_store', 'mis_load', 'mis_store',
          'mis_jump', 'jump_target', 'gd_load', 'mm_ro_store', 'mm_mis_load', 'amo_ro', 'amo_mis',
          'lr_invalid')


def expected(t):
    """(pc, cause, mtval, sscratch-or-None) of every trap, in order."""
    return [(t['ma_amo'], 7, 0x20000, None), (t['ma_lr'], 5, 0x20000, None),
            (t['ma_sc'], 7, 0x20000, None), (t['ma_swap'], 7, 0x20000, None),
            (t['ma_load_af'], 5, 0x20000, None),
            (t['pf_load'], 13, VA + 0x8000, None), (t['pf_store'], 15, VA + 0x9004, None),
            (t['pf_user'], 13, VA + 0xa008, None), (t['af_load'], 5, VA + 0xb008, None),
            (t['af_store'], 7, VA + 0xb00c, None),
            (t['af_pte_load'], 5, 0x40400000, None), (t['af_pte_store'], 7, 0x40400004, None), (t['mis_load'], 4, VA + 2, None),
            (t['mis_store'], 6, VA + 1, None), (t['mis_jump'], 0, t['jump_target'] + 2, None),
            (t['gd_load'], 13, VA + 0x8000, 0x111), (t['mm_ro_store'], 15, VA + 0x6000, None),
            (t['mm_mis_load'], 4, VA + 0x7002, None), (t['amo_ro'], 15, VA + 0x9000, None),
            (t['amo_mis'], 6, VA + 0x2002, None), (t['lr_invalid'], 13, VA + 0x8000, None)]


@cocotb.test()
async def vipt_core(dut):
    cocotb.start_soon(Clock(dut.clk, 40, unit='ns').start())
    dut.load_we.value = 0
    dut.load_index.value = 0
    dut.load_word.value = 0
    words, table = compile_core(PROGRAM, LABELS, handler=LOGGING_HANDLER)
    oracle, samples = await run(dut, words, table, lambda sample: {}, bound=int(os.environ.get('VIPT_BOUND', '20000')))
    records = [s['record'] for s in samples if s['record']]
    # The handler's log stores: (cause, tval, epc, sscratch) per trap
    log = [r['mem_wdata'] for r in records if r['mem_valid'] and r['mem_write'] and
           LOG + 16 <= r['mem_addr'] < LOG + 16 + 16 * 64]
    got = [tuple(log[i:i + 4]) for i in range(0, len(log), 4)]
    want = expected(table)
    assert [(p, c) for p, c, _, _ in want] == oracle.traps, \
        str(([(hex(p), c) for p, c in oracle.traps], [(hex(p), c) for p, c, _, _ in want]))
    for (pc, cause, value, sscratch), (g_cause, g_value, g_pc, g_sscratch) in zip(want, got):
        assert (g_cause, g_value, g_pc) == (cause, value, pc), \
            str((hex(pc), cause, hex(value), hex(g_cause), hex(g_value), hex(g_pc)))
        if sscratch is not None:
            assert g_sscratch == sscratch, hex(g_sscratch)
    assert len(got) == len(want), (len(got), len(want))
    # Side effects reached the memory side exactly as often as they retired
    stores = [r for r in records if r['mem_valid'] and r['mem_write']]
    device = {VA + 0x5000, VA + 0x7000}
    final = samples[-1]
    ram_writes = int(dut.ram_writes.value)
    msip_writes = int(dut.msip_writes.value)
    source_reads = int(dut.source_reads.value)
    assert ram_writes == len([r for r in stores if r['mem_addr'] not in device]), \
        (ram_writes, len(stores))
    assert msip_writes == len([r for r in stores if r['mem_addr'] == VA + 0x5000]) == 2, msip_writes
    pops = [r for r in records if r['mem_valid'] and not r['mem_write'] and r['mem_addr'] == VA + 0x7000]
    assert source_reads == len(pops) == 3, (source_reads, len(pops))
    replays = sum(s['q103_replay'] for s in samples)
    misses = sum(s['q103_replay'] and s['q103_replay_miss'] for s in samples)
    guard_waits = sum(s['settle_ctrl'] for s in samples)
    # (a fault on a page the D-TLB does not hold is found by the replayed
    # walk; a fault on a held entry, a misalignment or an access fault is a
    # fault replay in Q103H)
    assert misses >= 12 and replays - misses >= 5 and guard_waits >= 1, (replays, misses, guard_waits)
    del final
    dut._log.info('VIPT_CORE PASS traps=%d replays=%d misses=%d guard_waits=%d cycles=%d',
                  len(got), replays, misses, guard_waits, samples[-1]['cycle'])
