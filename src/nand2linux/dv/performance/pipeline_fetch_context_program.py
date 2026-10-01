"""Literal Sv32 permission-revocation program; no generated product state."""
from src.nand2linux.dv.reset.rv32_words import addi, csrrw, li32, mret, sfence_vma, sw, jal

BASE = 0x80000000
PTE = BASE+0x4c00  # root VPN1=0x300 maps C0000000 to physical 80000000
SIGNATURE = BASE+0x3000


def warm_permission_program():
    names = dict(warm=BASE+0x180, virtual=0xc0000180, handler=BASE+0x100,
                 fault_handler=BASE+0x140, pte=PTE, signature=SIGNATURE)
    words = []
    for seq in (li32('s0',PTE),li32('s1',0x200000cf),[sw('s1','s0',0)],
                li32('s5',0x200000c7),li32('s2',names['virtual']),
                li32('s3',names['fault_handler']),li32('t0',names['handler']),
                [csrrw('zero','mtvec','t0')],li32('t0',0x80080004),
                [csrrw('zero','satp','t0'),sfence_vma(),csrrw('zero','mepc','s2')],
                li32('t0',0x800),[csrrw('zero','mstatus','t0'),mret()]):
        words.extend(seq)
    names['main_end'] = BASE+4*len(words)
    words += [0]*((names['handler']-BASE)//4-len(words))
    # The short M handler preserves the already warm physical line. sfence
    # flushes translation state without an instruction-cache invalidation.
    words += [sw('s5','s0',0),sfence_vma(),csrrw('zero','mepc','s2'),
              csrrw('zero','mtvec','s3'),mret()]
    words += [0]*((names['fault_handler']-BASE)//4-len(words))
    # Architectural CSR readback, not an internal fault signal, checks mcause,
    # mtval and mepc after the denied revisit. a0 must remain the first result.
    words += [(0x342<<20)|(2<<12)|(11<<7)|0x73,
              (0x343<<20)|(2<<12)|(12<<7)|0x73,
              (0x341<<20)|(2<<12)|(13<<7)|0x73]
    words += li32('t0',0x600d0060)+li32('t1',SIGNATURE)+[sw('t0','t1',0)]
    names['stop'] = BASE+4*len(words)
    words += [jal('zero',0)]
    assert len(words)*4 <= 0x180
    words += [0]*((names['warm']-BASE)//4-len(words))
    words += [addi('a0','zero',42),0x00000073]
    words += [0]*((PTE-BASE)//4+4-len(words))
    return words,names
