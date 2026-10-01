"""Literal image pair isolating architectural reset from other LR clear causes."""
from src.nand2linux.dv.reset.rv32_words import li32,addi,lr_w,sc_w,lw,jal
BASE,DATA=0x80000000,0x80006100

def images():
    before=li32('s0',DATA)+[lr_w('a0','s0'),jal('zero',0)]
    after=li32('s0',DATA)+[addi('t0','zero',27),sc_w('a1','t0','s0'),
            lr_w('a2','s0'),sc_w('a3','t0','s0'),lw('a4','s0',0),jal('zero',0)]
    names=dict(lr_before=BASE+8,sc_after=BASE+12,lr_fresh=BASE+16,
               sc_fresh=BASE+20,readback=BASE+24,stop=BASE+28)
    # Before second-image SC: only LUI and ADDI, no stores, LR, traps or CSR.
    assert [w&127 for w in after[:3]]==[0x37,0x13,0x13]
    assert before[-1]==after[-1]==0x0000006f
    pair=[]
    for code in (before,after):
        words=code+[0]*((DATA-BASE)//4+4-len(code))
        words[(DATA-BASE)//4]=7
        pair.append(words)
    return pair,names
