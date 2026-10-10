"""Literal Sv32 program for every sfence.vma form on the composed CPU
(platform/MAS.md "TLB invalidation", cpu-pipeline-dv.md "sfence.vma forms").

S-mode code runs through a global identity megapage. A non-global 4 KiB data
page and a non-global data megapage are read (their translation is then
cached), remapped by an S-mode PTE store, fenced with one form, and read
again: each reload must see the new frame. One fence takes its address from
a load in the instruction right before it (the load-use replay covers the
fence's rs1). Every loaded value is stored to the signature in order.
"""
from src.nand2linux.dv.reset.rv32_words import csrrw, jal, li32, lw, mret, sfence_vma, sw

BASE = 0x80000000
ROOT = BASE + 0x4000                  # satp root table
L0 = BASE + 0x5000                    # level-0 table of the data page
F1, F2 = BASE + 0x6000, BASE + 0x7000  # the data page's two frames
SIGNATURE = BASE + 0x3000
POINTER = BASE + 0x3100               # holds the data page's address
DATA_VA = 0x40000000                  # VPN1 0x100 -> L0[0]
MEGA_VA = 0x44000000                  # VPN1 0x110 -> data megapage
SATP = 0x80000000 | (ROOT >> 12)
DONE = 0x600d0323


def pte(pa, flags):
    return (pa >> 12) << 10 | flags


LEAF_G = 0xef        # D A G X W R V: code and tables, every privilege's S view
LEAF_DATA = 0xc7     # D A W R V: non-global data
POINTER_PTE = pte(L0, 0x01)
F1_PTE, F2_PTE = pte(F1, LEAF_DATA), pte(F2, LEAF_DATA)
MEGA_A, MEGA_B = pte(BASE, LEAF_DATA), pte(BASE + 0x400000, LEAF_DATA)
MEGA_OFFSET = 0x6004                  # F1+4 in region A, B_WORD's address in region B
F1_WORD, F2_WORD, A_WORD, B_WORD = 0x11, 0x22, 0x44, 0x55
EXPECTED = [F1_WORD, F2_WORD, F1_WORD, F2_WORD, F1_WORD, A_WORD, B_WORD, DONE]


def sfence_forms_program():
    names = dict(s_entry=BASE + 0x200, signature=SIGNATURE)
    main = (li32('t0', names['s_entry']) + [csrrw('zero', 'mepc', 't0')] +
            li32('t0', 0x800) + [csrrw('zero', 'mstatus', 't0')] +   # MPP = S
            li32('t0', SATP) + [csrrw('zero', 'satp', 't0'), sfence_vma(), mret()])
    words = main + [0] * ((names['s_entry'] - BASE) // 4 - len(main))
    s = []
    for seq in (li32('s0', DATA_VA), li32('s1', L0), li32('s2', F1_PTE), li32('s3', F2_PTE),
                li32('s4', SIGNATURE), li32('s6', POINTER), li32('t1', 5)):
        s += seq
    # 4 KiB page: cache F1, then remap and fence with each form
    s += [lw('a0', 's0', 0), sw('a0', 's4', 0), sw('s3', 's1', 0),
          lw('t0', 's6', 0), sfence_vma('t0', 'zero'),          # rs1 from the load
          lw('a0', 's0', 0), sw('a0', 's4', 4), sw('s2', 's1', 0),
          sfence_vma('zero', 't1'),                              # non-global
          lw('a0', 's0', 0), sw('a0', 's4', 8), sw('s3', 's1', 0),
          sfence_vma('s0', 't1'),                                # address, non-global
          lw('a0', 's0', 0), sw('a0', 's4', 12), sw('s2', 's1', 0),
          sfence_vma(),                                          # everything
          lw('a0', 's0', 0), sw('a0', 's4', 16)]
    # Megapage: cache region A, remap to B, fence by an address inside the
    # megapage but on another 4 KiB page than the one read
    for seq in (li32('t2', BASE + 0x400000 + MEGA_OFFSET), li32('t3', B_WORD),
                li32('s5', MEGA_VA + MEGA_OFFSET), li32('s7', ROOT + (MEGA_VA >> 22) * 4),
                li32('t4', MEGA_B), li32('t5', MEGA_VA + 0x123abc)):
        s += seq
    s += [sw('t3', 't2', 0), lw('a0', 's5', 0), sw('a0', 's4', 20), sw('t4', 's7', 0),
          sfence_vma('t5', 'zero'), lw('a0', 's5', 0), sw('a0', 's4', 24)]
    s += li32('t0', DONE) + [sw('t0', 's4', 28)]
    names['stop'] = names['s_entry'] + 4 * len(s)
    s += [jal('zero', 0)]
    words += s
    assert BASE + 4 * len(words) <= SIGNATURE

    image = dict(enumerate(words))
    def put(addr, value):
        image[(addr - BASE) // 4] = value
    put(POINTER, DATA_VA)
    put(ROOT + 0x200 * 4, pte(BASE, LEAF_G))             # code, tables, frames
    put(ROOT + 0x201 * 4, pte(BASE + 0x400000, LEAF_G))  # region B, for its setup store
    put(ROOT + (DATA_VA >> 22) * 4, POINTER_PTE)
    put(ROOT + (MEGA_VA >> 22) * 4, MEGA_A)
    put(L0, F1_PTE)
    put(F1, F1_WORD); put(F1 + 4, A_WORD); put(F2, F2_WORD)
    flat = [image.get(i, 0) for i in range(max(image) + 1)]
    names.update(pte=L0, mega_pte=ROOT + (MEGA_VA >> 22) * 4)
    return flat, names
