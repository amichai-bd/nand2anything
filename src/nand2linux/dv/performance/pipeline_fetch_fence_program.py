"""Dirty instruction probe with a fence reached from a cold fetch line."""
from src.nand2linux.dv.reset.rv32_words import addi, jal, li32, lui, sw

BASE = 0x80000000


def dirty_fence_program():
    names = dict(landing=BASE+0x80,fence=BASE+0x88,target=BASE+0x200,signature=BASE+0x3000)
    replacement = addi('a0','zero',42)
    words = li32('s0',names['target'])+li32('t0',replacement)
    names['store'] = BASE+4*len(words)
    words += [sw('t0','s0',0)]
    pc = BASE+4*len(words)
    words += [jal('zero',names['landing']-pc)]
    names['main_end'] = BASE+4*len(words)
    words += [0]*((names['landing']-BASE)//4-len(words))
    # Consume the cold landing line before fence reaches Execute, so the
    # original memory-prefetch (not a dropped extra miss) is still owed.
    words += [addi('zero','zero',0),addi('zero','zero',0)]
    words += [0x0000100f,jal('zero',names['target']-names['fence']-4)]
    words += [0]*((names['target']-BASE)//4-len(words))
    # Keep the main branch at offset14, away from the line-ending fallthrough
    # demand. Signature setup runs only after the modified target instruction.
    words += [addi('a0','zero',1),lui('s1',names['signature'] >> 12),sw('a0','s1',0),jal('zero',0)]
    names['stop'] = names['target']+12
    expected_line = replacement | sum(words[(names['target']-BASE)//4+i] << (32*i) for i in range(1,4))
    words += [0]*((names['signature']-BASE)//4+4-len(words))
    return words,names,replacement,expected_line
