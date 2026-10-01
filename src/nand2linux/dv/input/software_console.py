"""Literal CPU software consumer and specification-derived MMIO/ISA oracle."""
from src.nand2doom.dv.core.rv32im_model import load_immediate, encode_i, encode_s
from .ps2_model import Queue, decode_frame
from .ps2_bus_model import BASE, DATA, STATUS, CONTROL

CODE=0x80000000
TEXT,FONT=0x30001000,0x30002000
SIGNATURE=0x80001000
VALUE=0x600d0074
PRIORITY,ENABLE,THRESHOLD,CLAIM=0x0c000008,0x0c002000,0x0c200000,0x0c200004
BYTES=(0x1c,0xf0,0x1c,0xe0,0x75,0xf0)
HALF_BIT=1000
GAP=16
STARTUP,HALT,READ=6500,220,200
RUNWAY=16


def program():
    words=[]
    def li(rd,value): words.extend(load_immediate(rd,value))
    def sw(rs,base,off=0): words.append(encode_s(off,rs,base,2))
    def lw(rd,base,off=0): words.append(encode_i(off,base,2,rd,3))
    li(8,TEXT);li(9,FONT);li(10,BASE)
    li(11,PRIORITY);li(12,ENABLE);li(13,THRESHOLD);li(14,SIGNATURE)
    li(5,0x44332211);sw(5,8)
    li(5,0x55667788);sw(5,8,4)
    li(5,0xa55ac33c);sw(5,9)
    li(5,0x66);words.append(encode_s(1,5,8,0))
    lw(6,8);lw(7,9)
    li(5,7);sw(5,10,CONTROL)
    li(5,1);sw(5,11)
    li(5,4);sw(5,12)
    sw(0,13)
    marker=CODE+len(words)*4
    words.append(encode_i(0x74,0,0,31))
    words.extend([0x13]*RUNWAY)
    consume=CODE+len(words)*4
    lw(16,10,STATUS);lw(17,13,4)
    for rd in range(18,24): lw(rd,10,DATA)
    lw(16,10,STATUS)
    li(5,2);sw(5,13,4);lw(17,13,4)
    li(5,5);sw(5,10,CONTROL);lw(16,10,STATUS)
    words.append(encode_s(4,18,8,0));lw(24,8,4)
    li(5,VALUE);sw(5,14)
    stop=CODE+len(words)*4
    words.append(0x6f)
    return dict(words=words,marker=marker,consume=consume,stop=stop)


PLAN=program()
EXECUTION=4000+200*((len(PLAN['words'])+3)//4+1)
SERIAL=len(BYTES)*(22*HALF_BIT+GAP)
MAX_CYCLES=16+STARTUP+EXECUTION+2*HALT+SERIAL+READ+1


def frame(value):
    bits=[(value>>i)&1 for i in range(8)]
    return [0,*bits,1-(sum(bits)%2),1]


def expected():
    """Decode the image independently of its assembler helpers; no DUT input."""
    regs=[0]*32;memory={};queue=Queue();plic={PRIORITY:0,ENABLE:0,THRESHOLD:0}
    in_service=False;popped=[];rows=[]
    def read(address):
        nonlocal in_service
        if address==BASE+STATUS:return queue.status()
        if address==BASE+DATA:
            value=queue.step(pop=True);popped.append(value);return value
        if address==CLAIM:
            active=queue.pending() and plic[ENABLE]&4 and plic[PRIORITY]>plic[THRESHOLD] and not in_service
            if active:in_service=True
            return 2 if active else 0
        assert all(address+i in memory for i in range(4)),hex(address)
        return sum(memory[address+i]<<(8*i) for i in range(4))
    def write(address,value,width):
        nonlocal in_service
        if address==BASE+CONTROL:
            assert width==4;queue.step(control=value);return
        if address in plic:
            assert width==4;plic[address]=value;return
        if address==CLAIM:
            assert width==4 and value==2 and in_service;in_service=False;return
        assert TEXT<=address<TEXT+8 or FONT<=address<FONT+4 or address==SIGNATURE
        for i in range(width):memory[address+i]=(value>>(8*i))&255
    for index,insn in enumerate(PLAN['words'][:-1]):
        pc=CODE+4*index;op=insn&127;rd=(insn>>7)&31;rs=(insn>>15)&31;rt=(insn>>20)&31;f=(insn>>12)&7
        row=dict(pc=pc,instruction=insn,rf_write_en=0,mem_valid=0,csr_valid=0,csr_write=0,trap=0,priv=3)
        value=None
        if op==0x37:value=insn&0xfffff000
        elif op==0x13:
            assert f==0
            immediate=insn>>20;immediate-=4096 if immediate&2048 else 0
            value=(regs[rs]+immediate)&0xffffffff
        elif op in (3,0x23):
            immediate=insn>>20 if op==3 else ((insn>>25)<<5)|rd
            immediate-=4096 if immediate&2048 else 0
            address=(regs[rs]+immediate)&0xffffffff
            width={0:1,2:4}[f];assert op!=3 or width==4
            assert address%width==0
            row.update(mem_valid=1,mem_write=int(op==0x23),mem_addr=address,mem_byte_en=(1<<width)-1)
            if op==3:value=read(address);row['mem_rdata']=value
            else:write(address,regs[rt],width);row['mem_wdata']=regs[rt]
        else:raise AssertionError(hex(insn))
        if value is not None and rd:
            regs[rd]=value;row.update(rf_write_en=1,rf_rd=rd,rf_data=value)
        rows.append(row)
        if pc==PLAN['marker']:
            assert queue.enabled and not queue.items
            for byte in BYTES:queue.step(received=decode_frame(frame(byte)))
    assert popped==list(BYTES) and queue.status()==2 and not in_service
    assert read(TEXT)==0x44336611 and read(TEXT+4)==0x5566771c and read(FONT)==0xa55ac33c
    assert read(SIGNATURE)==VALUE
    return rows


def check_record(raw,wanted):
    assert all(raw[k]==v for k,v in wanted.items()),(wanted,raw)


def check_guard(raw):
    if raw is not None:check_record(raw,dict(pc=PLAN['stop'],instruction=0x6f,
        rf_write_en=0,mem_valid=0,csr_valid=0,csr_write=0,trap=0,priv=3))


def check(records,signature,paused_count):
    wanted=expected();assert len(records)==len(wanted)
    for raw,row in zip(records,wanted):check_record(raw,row)
    assert 0<paused_count<len(records)
    assert records[paused_count-1]['pc']>=PLAN['marker']
    assert all(r['pc']<PLAN['consume'] for r in records[:paused_count]),'consumer ran before injection'
    assert signature==(1,VALUE)
    data=[r['mem_rdata'] for r in records if r['mem_valid'] and not r['mem_write'] and r['mem_addr']==BASE+DATA]
    assert data==list(BYTES)
    return dict(retirements=len(records),data=data,signature=VALUE,paused_count=paused_count,
                memory_effects=sum(r['mem_valid'] for r in records),source=2)
