"""Boot programs that keep one memory-side activity alive while a warm reset is
requested from the host arm (reset DV "Composed stall cases").

Each program runs from the reset vector forever; the bounded placement helper
requires the named live phase at acceptance (UART is byte-interface traffic,
not a physical shifter). The programs are hand-assembled with
rv32_words (no toolchain); their purpose is to make the drain terms
non-trivial, not to compute a result. Observable per case (public ports):
completion without fault, the functional-reset pulse, CKE never low,
readiness and STATUS accepting again, retirement from the reset vector.
"""
from dataclasses import dataclass

try:
    import rv32_words as rv                     # unittest discover -s src/nand2linux/dv/reset
except ImportError:                             # cocotb: repository root on sys.path
    from src.nand2linux.dv.reset import rv32_words as rv

RESET_PC = 0x8000_0000
RAM_SCRATCH = 0x8001_0000       # above the program, below the page table
PAGE_TABLE = 0x8010_0000        # 4 KiB aligned root table for the Sv32 walk program
UART_BASE = 0x1000_0000         # 16550 window: THR +0, LSR +5 (THRE bit 5)


@dataclass(frozen=True)
class Program:
    name: str
    words: tuple
    settle_cycles: int          # maximum phase-search cycles; absence is a failure
    description: str


def _eviction_stream():
    # a0 = RAM_SCRATCH; a1 = counter; a3 = 4 KiB stride, a multiple of the
    # way size in both cache geometries (1 KiB at 64 sets, 4 KiB at 256), so
    # every store is one set with a new tag: four ways fill and every further
    # store evicts a dirty line; a2 wraps the window after 32 lines (128 KiB,
    # below the page table)
    return rv.assemble([
        rv.li32("a0", RAM_SCRATCH),
        rv.addi("a1", "x0", 0),
        rv.addi("a2", "x0", 0),
        rv.lui("a3", 1),
        # loop (word 5):
        rv.sw("a1", "a0", 0),
        rv.add("a0", "a0", "a3"),
        rv.addi("a1", "a1", 1),
        rv.addi("a2", "a2", 1),
        rv.andi("a2", "a2", 31),
        rv.bne("a2", "x0", -20),          # back to the store while a2 != 0
        rv.li32("a0", RAM_SCRATCH),       # wrap the window (words 11, 12)
        rv.jal("x0", -32),                # word 13: back to the store (word 5)
    ])


def _lr_sc_loop():
    # a1 = RAM_SCRATCH: lr.w / increment / sc.w forever (a reservation is
    # live between the two most of the time)
    return rv.assemble([
        rv.li32("a1", RAM_SCRATCH),
        # loop (word 2):
        rv.lr_w("a0", "a1"),
        rv.addi("a0", "a0", 1),
        rv.sc_w("a2", "a0", "a1"),
        rv.jal("x0", -12),
    ])


def _uart_tx_loop():
    # a1 = UART: wait for THRE, write 'A', repeat. This fixture observes the
    # byte interface only; actual serial PHY reset remains a separate gate.
    return rv.assemble([
        rv.li32("a1", UART_BASE),
        rv.addi("a2", "x0", 0x41),
        # loop (word 3):
        rv.lbu("a0", "a1", 5),
        rv.andi("a0", "a0", 0x20),
        rv.beq("a0", "x0", -8),
        rv.sb("a2", "a1", 0),
        rv.jal("x0", -16),
    ])


def _sv32_walk_loop():
    # Root table at PAGE_TABLE: two 4 MiB megapages mapping 0x8000_0000 and
    # 0x8040_0000 to themselves (V R W X A D); satp = MODE_SV32 | PPN(table);
    # enter S-mode at s_loop, which alternates loads from both megapages with
    # sfence.vma before each so every access walks the table.
    pte0 = ((RESET_PC >> 12) << 10) | 0xCF
    pte1 = (((RESET_PC + 0x40_0000) >> 12) << 10) | 0xCF
    satp = (1 << 31) | (PAGE_TABLE >> 12)
    m_part = [
        rv.li32("a0", PAGE_TABLE + 0x800),  # 0,1: entries 0x200/0x201 (VA 0x8000_0000/0x8040_0000)
        rv.li32("a1", pte0),              # 2,3
        rv.sw("a1", "a0", 0),             # 4
        rv.li32("a1", pte1),              # 5,6
        rv.sw("a1", "a0", 4),             # 7
        rv.li32("a1", satp),              # 8,9
        rv.csrrw("x0", "satp", "a1"),     # 10
        rv.sfence_vma(),                  # 11
        rv.lui("t1", 2),                  # 12: t1 = 0x2000
        rv.addi("t1", "t1", -0x800),      # 13: t1 = 0x1800 = mstatus.MPP mask
        rv.csrrc("x0", "mstatus", "t1"),  # 14: MPP = U
        rv.lui("t1", 1),                  # 15: t1 = 0x1000
        rv.srli("t1", "t1", 1),           # 16: t1 = 0x800 = MPP[0]
        rv.csrrs("x0", "mstatus", "t1"),  # 17: MPP = S
        rv.auipc("t2", 0),                # 18: t2 = pc of this word
        rv.addi("t2", "t2", 16),          # 19: s_loop = word 22 = pc(18) + 16
        rv.csrrw("x0", "mepc", "t2"),     # 20
        rv.mret(),                        # 21
    ]
    s_loop = [
        rv.li32("a2", RESET_PC + 0x1_0000),           # 22,23
        rv.li32("a3", RESET_PC + 0x40_0000 + 0x1_0000),  # 24,25
        # loop (word 26):
        rv.sfence_vma(),                  # 26
        rv.lw("a4", "a2", 0),             # 27
        rv.sfence_vma(),                  # 28
        rv.lw("a5", "a3", 0),             # 29
        rv.jal("x0", -16),                # 30: back to word 26
    ]
    words = rv.assemble(m_part + s_loop)
    assert len(rv.assemble(m_part)) == 22
    return words


PROGRAMS = {
    "dirty_eviction": Program("dirty_eviction", tuple(_eviction_stream()), 400,
                              "a store stream evicting dirty lines while the request arrives"),
    "lr_sc": Program("lr_sc", tuple(_lr_sc_loop()), 300,
                     "an lr.w/sc.w loop with a live reservation"),
    "uart_tx": Program("uart_tx", tuple(_uart_tx_loop()), 300,
                       "16550 THR byte-interface traffic; physical PHY reset remains pending"),
    "sv32_walk": Program("sv32_walk", tuple(_sv32_walk_loop()), 600,
                         "S-mode loads with sfence.vma forcing page-table walks"),
}
