"""Maintenance, atomics, translation and debug halt behind pending store fills.

Each phase first issues cold stores to distinct lines, then executes the
operation whose ordering it must preserve. The SoC test additionally requires
an accepted, unreturned store fill while that operation is in execute; this
architectural program alone cannot prove the overlap.

- fence_i: patch a previously executed instruction line with a store that
  misses, FENCE.I, call the patched routine (must return the new value).
- atomic: AMOADD to a cold line, then LR/SC/LW on a line whose store fill is
  still pending.
- translate: rewrite a cached Sv32 leaf PTE and the new frame's data with
  missing stores, SFENCE.VMA, then load the same virtual address via MPRV.
- halt: three cold stores in the stop loop's instruction line; the test halts
  and reads every touched word through the coherent host port.
"""
from src.nand2linux.dv.platform.baremetal_model import Observation
from src.nand2linux.dv.platform.machine_model import Machine
from src.nand2linux.dv.reset.rv32_words import (
    addi, csrrw, jal, li32, lr_w, lw, r_type, sc_w, sfence_vma, sw)
from .store_miss_program import BASE, DEST

PATCH = BASE + 0x300           # called routine; its first word is rewritten
HANDLER = BASE + 0x380         # any trap is a failure: self loop
ROOT = BASE + 0x5000           # Sv32 root table, satp PPN 0x80005
LEVEL0 = BASE + 0x6000
FRAME_OLD, FRAME_NEW = BASE + 0x7000, BASE + 0x8000
VIRTUAL = 0x40401100           # VPN1 0x101, VPN0 0x001, offset 0x100
ROOT_PTE = ROOT + 4 * 0x101
LEAF_PTE = LEVEL0 + 4 * 1
SATP = (1 << 31) | (ROOT >> 12)
MPRV_S = (1 << 17) | (1 << 11)  # MPRV with MPP=S
FENCE_I = 0x0000100f


def pte(frame, leaf):
    return ((frame >> 12) << 10) | (0xc7 if leaf else 0x01)


def amoadd_w(rd, rs2, rs1):
    return r_type(0x2F, 2, 0, rd, rs1, rs2)


def build():
    words, marks, stores = [], {}, []

    def mark(name):
        marks[name] = BASE + 4 * len(words)

    def store(register, base_register, offset, address, value):
        mark(f'store_{len(stores)}')
        stores.append((address, value))
        words.append(sw(register, base_register, offset))

    def align():
        # Each phase's stores and ordered operation share one instruction
        # line: an intervening I miss would let every store fill return first.
        while len(words) % 4:
            words.append(addi('zero', 'zero', 0))

    words += li32('t4', HANDLER) + [csrrw('zero', 'mtvec', 't4')]
    # fence_i: execute the original routine first so its line is I-resident.
    mark('call_old'); words.append(jal('ra', PATCH - (BASE + 4 * len(words))))
    words += li32('s0', DEST) + li32('t2', PATCH) + li32('t3', addi('a5', 'zero', 77))
    words += [addi('t0', 'zero', 0x111), addi('t1', 'zero', 0x112)]
    align()
    store('t0', 's0', 0, DEST, 0x111)
    store('t1', 's0', 16, DEST + 16, 0x112)
    store('t3', 't2', 0, PATCH, addi('a5', 'zero', 77))
    mark('fence_i'); words.append(FENCE_I)
    mark('call_new'); words.append(jal('ra', PATCH - (BASE + 4 * len(words))))
    # atomic: two missing stores, AMO to a third cold line, then LR on a line
    # whose store fill is still owed, SC and a plain readback.
    words += li32('s1', DEST + 0x100) + li32('s2', DEST + 0x130)
    words += [addi('t0', 'zero', 0x221), addi('t1', 'zero', 0x222), addi('t2', 'zero', 9)]
    align()
    store('t0', 's1', 0, DEST + 0x100, 0x221)
    store('t1', 's1', 16, DEST + 0x110, 0x222)
    mark('amo'); words.append(amoadd_w('a0', 't2', 's2'))
    mark('lr'); words.append(lr_w('a1', 's1'))
    words += [addi('t1', 'zero', 0x2bb)]
    mark('sc'); words.append(sc_w('a2', 't1', 's1'))
    mark('atomic_load'); words.append(lw('a3', 's1', 0))
    # translate: warm the TLB with the old mapping, then remap behind misses.
    words += li32('t0', SATP) + [csrrw('zero', 'satp', 't0'), sfence_vma()]
    words += li32('s3', VIRTUAL) + li32('t3', MPRV_S)
    words += [csrrw('zero', 'mstatus', 't3')]
    mark('load_old'); words.append(lw('a4', 's3', 0))
    words += [csrrw('zero', 'mstatus', 'zero')]
    words += li32('s4', DEST + 0x200) + li32('t5', FRAME_NEW + 0x100) + li32('t6', 0x33333333)
    words += li32('s6', LEAF_PTE) + li32('a6', pte(FRAME_NEW, True)) + [addi('t0', 'zero', 0x331)]
    align()
    store('t0', 's4', 0, DEST + 0x200, 0x331)
    store('t6', 't5', 0, FRAME_NEW + 0x100, 0x33333333)
    store('a6', 's6', 0, LEAF_PTE, pte(FRAME_NEW, True))
    mark('sfence'); words.append(sfence_vma())
    words += [csrrw('zero', 'mstatus', 't3')]
    mark('load_new'); words.append(lw('a5', 's3', 0))
    words += [csrrw('zero', 'mstatus', 'zero')]
    # halt: three cold stores share the stop loop's instruction line.
    words += li32('s5', DEST + 0x300)
    words += [addi('t0', 'zero', 0x441), addi('t1', 'zero', 0x442), addi('t2', 'zero', 0x443)]
    align()
    for i, register in enumerate(('t0', 't1', 't2')):
        store(register, 's5', 16 * i, DEST + 0x300 + 16 * i, 0x441 + i)
    mark('stop'); words.append(jal('zero', 0))
    assert BASE + 4 * len(words) <= PATCH, hex(BASE + 4 * len(words))
    words += [addi('zero', 'zero', 0)] * ((PATCH - BASE) // 4 - len(words))
    words += [addi('a5', 'zero', 1), 0x00008067]               # a5=1; ret
    words += [addi('zero', 'zero', 0)] * ((HANDLER - BASE) // 4 - len(words))
    words += [jal('zero', 0)]
    initial = {}
    for line in (0x000, 0x010, 0x100, 0x110, 0x130, 0x200, 0x300, 0x310, 0x320):
        for word in range(4):
            initial[DEST + line + 4 * word] = 0xACD00000 | (line << 4) | word
    initial[DEST + 0x130] = 1000
    initial.update({ROOT_PTE: pte(LEVEL0, False), LEAF_PTE: pte(FRAME_OLD, True),
                    FRAME_OLD + 0x100: 0x11111111, FRAME_NEW + 0x100: 0x22222222})
    expected = dict(initial)
    expected.update(dict(stores))
    expected[DEST + 0x130] = 1009
    expected[DEST + 0x100] = 0x2bb
    expected[PATCH] = addi('a5', 'zero', 77)
    phases = dict(fence_i=('fence_i', [DEST >> 4, (DEST + 16) >> 4, PATCH >> 4]),
                  atomic=('amo', [(DEST + 0x100) >> 4, (DEST + 0x110) >> 4]),
                  translate=('sfence', [(DEST + 0x200) >> 4, (FRAME_NEW + 0x100) >> 4, LEAF_PTE >> 4]))
    marks['patch'] = PATCH
    # (mark, occurrence, destination register, value) of selected retirements.
    results = [('patch', 0, 15, 1), ('patch', 1, 15, 77), ('amo', 0, 10, 1000),
               ('lr', 0, 11, 0x221), ('sc', 0, 12, 0), ('atomic_load', 0, 13, 0x2bb),
               ('load_old', 0, 14, 0x11111111), ('load_new', 0, 15, 0x33333333)]
    return dict(words=words, marks=marks, stores=stores, initial=initial, expected=expected,
                phases=phases, results=results, halt_lines=[(DEST + 0x300 + 16 * i) >> 4 for i in range(3)])


class Oracle(Machine):
    """Machine plus the RV32A/Sv32/SFENCE subset this program uses."""
    def __init__(self, program):
        super().__init__(program['words'], base=BASE, size=0x10000)
        for address, value in program['initial'].items():
            self.memory[address // 4] = value
        self.csr[0x180] = 0
        self.reservation = None

    def translate(self, va):
        assert self.csr[0x180] >> 31, 'translated access without Sv32'
        root = (self.csr[0x180] & 0x3fffff) << 12
        entry = self.memory[(root + 4 * (va >> 22)) // 4]
        assert entry & 0xf == 1, ('root PTE', hex(entry))
        leaf = self.memory[(((entry >> 10) << 12) + 4 * ((va >> 12) & 0x3ff)) // 4]
        assert leaf & 0xc7 == 0xc7, ('leaf PTE', hex(leaf))
        return ((leaf >> 10) << 12) | (va & 0xfff)

    def step(self):
        pc = self.pc
        insn = self.memory[pc // 4]
        rd, rs1, rs2 = (insn >> 7) & 31, (insn >> 15) & 31, (insn >> 20) & 31
        a, b = self.reg[rs1], self.reg[rs2]
        status = self.csr[0x300]
        mprv = (insn & 127) == 0x03 and status >> 17 & 1 and (status >> 11) & 3 != 3
        if (insn & 127) == 0x2F or mprv or insn == 0x12000073 or (
                (insn & 127) == 0x73 and (insn >> 20) == 0x180):
            obs = dict(order=self.order, pc=pc, instruction=insn, next_pc=pc + 4)
            result = None
            if mprv:
                pa = self.translate(a + ((insn >> 20) if insn >> 31 == 0 else (insn >> 20) - 4096))
                result = self.memory[pa // 4]
                obs.update(memory_valid=1, memory_address=pa, memory_read_data=result, memory_read_mask=15)
            elif insn == 0x12000073:
                pass
            elif (insn & 127) == 0x73:
                assert (insn >> 12) & 7 == 1, 'only csrrw satp'
                result, self.csr[0x180] = self.csr[0x180], a
            else:
                op = insn >> 27
                old = self.memory[a // 4]
                if op == 0b00010:
                    self.reservation, result = a, old
                elif op == 0b00011:
                    result = int(self.reservation != a)
                    if not result:
                        self.memory[a // 4] = b
                    self.reservation = None
                else:
                    assert op == 0, hex(insn)
                    result = old
                    self.memory[a // 4] = (old + b) & 0xffffffff
            if result is not None and rd:
                self.reg[rd] = result & 0xffffffff
                obs.update(rd_address=rd, rd_write=1, rd_write_data=self.reg[rd])
            self.pc += 4
            self.order += 1
            self.instret += 1
            return Observation(**obs)
        return super().step()
