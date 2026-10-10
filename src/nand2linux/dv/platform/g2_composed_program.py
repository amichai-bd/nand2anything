"""One literal RV32IMA image: ISA effects, no compiler or product-derived oracle."""
from src.nand2linux.dv.reset.rv32_words import li32, addi, lw, sw, beq, jal, lr_w, sc_w, r_type

BASE, DATA, STORES, SIGNATURE = 0x80000000, 0x80006100, 0x80006400, 0x80003000
STORE_VALUE = 0x13579bdf

def program():
    words=[];names={}
    def emit(name,value):
        if name:names[name]=BASE+4*len(words)
        words.extend(value if isinstance(value,list) else [value])
    emit(None,li32('s0',DATA));emit(None,addi('t0','zero',9))
    emit('cold_amo',r_type(0x2f,2,0,'a0','s0','t0'))  # AMOADD.W
    emit('atomic_readback',lw('a1','s0',0))
    emit(None,li32('s1',STORES));emit(None,li32('t1',STORE_VALUE))
    emit('store_a',sw('t1','s1',0))
    emit('separator',addi('a2','zero',1))
    # A taken conditional branch resolves and redirects in Q102H while store_a
    # holds the data cache busy. Not a jal: the decode stage predicts jal
    # (MAS "Branch prediction"), so it never redirects in Q102H. The cold BTB
    # and the absent static rule for conditional branches leave this one
    # unpredicted.
    emit('redirect',beq('zero','zero',8))
    emit('poison',sw('zero','s1',0))
    emit('store_b',sw('t1','s1',0))  # byte-identical instruction and request
    emit('stores_readback',lw('a3','s1',0))
    emit('lr',lr_w('a4','s0'))
    emit('clear_store',sw('t1','s1',4))
    emit('sc_after_store',sc_w('a5','t0','s0'))
    emit('after_failed_sc',lw('a6','s0',0))
    emit(None,li32('t2',SIGNATURE));emit(None,li32('t3',0x600d0060))
    emit('signature',sw('t3','t2',0))
    emit('stop',jal('zero',0))
    assert words[(names['store_a']-BASE)//4]==words[(names['store_b']-BASE)//4]
    words += [0]*((STORES-BASE)//4+4-len(words))
    words[(DATA-BASE)//4]=7
    words[(STORES-BASE)//4:(STORES-BASE)//4+4]=[0x11111111,0x22222222,0x33333333,0x44444444]
    return words,names
