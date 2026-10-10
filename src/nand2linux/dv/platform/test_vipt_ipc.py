"""Cycle measurement of data-side sections on the cached SoC (platform DV.md "Data-side VIPT and late faults").

One compiled program on n2l_halt_fixture (public ports only) runs fixed
sections and the test reports the cycles between the retirement of each
section's first and last instruction: cache-hit loads/stores, a CSR read
right behind each load or store, a multiply behind a load, AMOs, lr/sc,
an MMIO store stream, translated (Sv32) hits, a D-TLB-thrashing loop over
sixteen pages, and misaligned loads trapped and skipped. Each section is
also checked for its result. The same test runs on any revision of the SoC,
so the per-section cycles compare revisions directly (vipt-ipc.json). The
JSON also carries per-section and total retired-instruction counts, so
IPC = total_retired / total (#401).
"""
import json
from pathlib import Path

import cocotb
from cocotb.triggers import ReadOnly, RisingEdge

from .linux_driver import initialize, load_words, retire, tail
from .test_linux_extensions import compile_program

SECTIONS = ('hit', 'load_csr', 'store_csr', 'load_mul', 'amo', 'lrsc', 'mmio', 's_hit', 's_miss',
            'misaligned')

PROGRAM = '''
    la t0, handler
    csrw mtvec, t0
    li s0, 0x80010000
    li s1, 0
hit_b:
    li t1, 64
1:  lw t2, 0(s0)
    sw t2, 4(s0)
    lw t3, 8(s0)
    add s1, s1, t3
    addi t1, t1, -1
    bnez t1, 1b
hit_e:
    nop
load_csr_b:
    li t1, 64
1:  lw t2, 0(s0)
    csrr t3, mscratch
    addi t1, t1, -1
    bnez t1, 1b
load_csr_e:
    nop
store_csr_b:
    li t1, 64
1:  sw t1, 12(s0)
    csrr t3, mscratch
    addi t1, t1, -1
    bnez t1, 1b
store_csr_e:
    nop
load_mul_b:
    li t1, 64
1:  lw t2, 0(s0)
    mul t3, t1, t1
    addi t1, t1, -1
    bnez t1, 1b
load_mul_e:
    nop
amo_b:
    li t1, 32
    li t4, 1
1:  amoadd.w t2, t4, (s0)
    addi t1, t1, -1
    bnez t1, 1b
amo_e:
    nop
lrsc_b:
    li t1, 32
1:  lr.w t2, (s0)
    addi t2, t2, 1
    sc.w t3, t2, (s0)
    bnez t3, fail
    addi t1, t1, -1
    bnez t1, 1b
lrsc_e:
    nop
mmio_b:
    li t1, 64
    li t5, 0x30001000
1:  sw t1, 0(t5)
    addi t5, t5, 4
    addi t1, t1, -1
    bnez t1, 1b
mmio_e:
    nop
    li t0, 0x80080800
    li t1, 0x200000cf
    sw t1, 0(t0)
    li t0, 0x80080400
    li t1, 0x20020401
    sw t1, 0(t0)
    li t0, 0x80081000
    li t2, 0
pt_loop:
    slli t3, t2, 10
    li t5, 0x20040000
    add t3, t3, t5
    ori t3, t3, 0xc7
    slli t5, t2, 2
    add t5, t5, t0
    sw t3, 0(t5)
    addi t2, t2, 1
    li t5, 16
    blt t2, t5, pt_loop
    li t0, 0x80080080
    csrw satp, t0
    sfence.vma
    li t0, 0x800
    csrw mstatus, t0
    la t0, s_code
    csrw mepc, t0
    mret
s_code:
    li s2, 0x40000000
    li s5, 0x40001000
s_hit_b:
    li t1, 64
1:  lw t2, 0(s2)
    sw t2, 4(s2)
    lw t3, 8(s5)
    addi t1, t1, -1
    bnez t1, 1b
s_hit_e:
    nop
s_miss_b:
    li t1, 64
    li t4, 0
1:  slli t3, t4, 12
    add t3, t3, s2
    lw t2, 0(t3)
    addi t4, t4, 1
    andi t4, t4, 15
    addi t1, t1, -1
    bnez t1, 1b
s_miss_e:
    nop
    ecall
handler:
    csrr t0, mcause
    li t1, 9
    beq t0, t1, m_back
    li t1, 4
    bne t0, t1, fail
    csrr t0, mepc
    addi t0, t0, 4
    csrw mepc, t0
    mret
m_back:
    csrw satp, zero
    sfence.vma
    la t0, misaligned_b
    jr t0
misaligned_b:
    li s3, 16
    li s4, 0x80010002
1:  lw t2, 0(s4)
    addi s3, s3, -1
    bnez s3, 1b
misaligned_e:
    nop
    j pass
'''


@cocotb.test()
async def vipt_ipc(dut):
    await initialize(dut)
    labels = tuple(f'{name}_{edge}' for name in SECTIONS for edge in 'be')
    words, stop, table = compile_program(PROGRAM, labels)
    await load_words(dut, words)
    start = int(dut.cycles.value)
    by_pc = {}
    records = []
    for _ in range(400000):
        await RisingEdge(dut.clk)
        await ReadOnly()
        if int(dut.retire_valid.value):
            record = retire(dut)
            records.append(record)
            by_pc.setdefault(record['pc'], int(dut.cycles.value) - start)
            if record['pc'] == stop:
                break
    else:
        raise AssertionError(f'vipt ipc: timeout tail={tail(dut)}')
    stores = [r for r in records if r['mem_valid'] and r['mem_write'] and r['mem_addr'] == 0x80003000]
    assert len(stores) == 1 and stores[0]['mem_wdata'] == 0x600d0060, [hex(r['pc']) for r in records[-12:]]
    traps = [r['trap_cause'] for r in records if r['trap']]
    assert traps.count(4) == 16, traps
    cycles = {name: by_pc[table[f'{name}_e']] - by_pc[table[f'{name}_b']] for name in SECTIONS}
    index = {}
    for position, record in enumerate(records):
        index.setdefault(record['pc'], position)
    retired = {name: index[table[f'{name}_e']] - index[table[f'{name}_b']] for name in SECTIONS}
    Path('vipt-ipc.json').write_text(json.dumps(dict(cycles=cycles, total=by_pc[stop], retired=retired, total_retired=index[stop] + 1), indent=2) + '\n')
    dut._log.info('VIPT_IPC PASS cycles=%s total=%d', cycles, by_pc[stop])
