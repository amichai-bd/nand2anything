"""Older distinct-line stores, a younger illegal instruction and killed poison.

The SoC test must additionally witness an unreturned accepted store fill at
trap acceptance. Architectural interpretation alone cannot prove concurrency.
"""
from src.nand2linux.dv.reset.rv32_words import addi, csrrw, jal, li32, lw, sw
from .store_miss_program import BASE, DEST


def build():
    handler = BASE+0x100
    words = li32('s0',DEST)+li32('t4',handler)
    words += [csrrw('zero','mtvec','t4')]
    values = (101,202,303,404)
    registers = ('t0','t1','t2','t3')
    words += [addi(r,'zero',v) for r,v in zip(registers,values)]
    # Keep the last three stores and the fault in one instruction line.
    # An intervening I miss could otherwise drain every older store fill.
    while len(words) % 4 != 3:
        words += [addi('zero','zero',0)]
    store_pcs = [BASE+4*(len(words)+i) for i in range(4)]
    words += [sw(r,'s0',16*i) for i,r in enumerate(registers)]
    fault = BASE+4*len(words)
    words += [0xffffffff,sw('t3','s0',64)]
    words += [addi('zero','zero',0)]*((handler-BASE)//4-len(words))
    words += [lw('a'+str(i),'s0',16*i) for i in range(5)]
    stop = BASE+4*len(words)
    words += [jal('zero',0)]
    initial = {DEST+4*i:0xACDC0000+i for i in range(20)}
    expected = dict(initial)
    for i,value in enumerate(values):
        expected[DEST+16*i] = value
    return dict(words=words,initial=initial,expected=expected,handler=handler,
                store_pcs=store_pcs,fault=fault,poison=fault+4,stop=stop,values=values)


def check_readback(program, observed):
    """Post-drain coherent reads include untouched bytes in every affected line."""
    expected = [[address, value] for address, value in sorted(program['expected'].items())]
    assert observed == expected, ('post-drain line contents', observed, expected)
