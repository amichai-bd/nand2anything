"""C6 relocation of the retained twelve-word RV32I architectural tuple."""
from dataclasses import replace
from .baremetal_model import baremetal_program,expected_baremetal,SIGNATURE

CODE=0x80000000
DATA=0x80001000
SIGNATURE_ADDRESS=DATA+4
GUARD=CODE+48
LUI_DATA=DATA | (7<<7) | 0x37
STARTUP=5000+1500  # owning SDRAM power-up plus initialization/miss allowance
EXECUTION=128+4*200  # retained bound plus three code lines and one data line
HALT=20+200
READ=200
MAX_CYCLES=16+STARTUP+EXECUTION+HALT+READ

def program():
    words=list(baremetal_program())
    assert len(words)==12
    words[0]=LUI_DATA
    words.append(0x0000006f)  # side-effect-free guard while acknowledged halt drains
    return words+[0]*((DATA-CODE+16)//4-len(words))

def expected():
    result=[]
    for old in expected_baremetal():
        fields=dict(pc=CODE+old.pc,next_pc=CODE+old.next_pc)
        if old.order==0:fields.update(instruction=LUI_DATA,rd_write_data=DATA)
        if old.memory_valid:fields['memory_address']=DATA+old.memory_address-0x100
        result.append(replace(old,**fields))
    return tuple(result)

def check_record(raw,event):
    checks=dict(pc=event.pc,instruction=event.instruction,rf_write_en=event.rd_write,
                mem_valid=event.memory_valid,trap=0,csr_valid=0,priv=3)
    if event.rd_write:checks.update(rf_rd=event.rd_address,rf_data=event.rd_write_data)
    if event.memory_valid:
        checks.update(mem_write=event.memory_write,mem_addr=event.memory_address,
                      mem_byte_en=event.memory_write_mask or event.memory_read_mask)
        checks['mem_wdata' if event.memory_write else 'mem_rdata']=(
            event.memory_write_data if event.memory_write else event.memory_read_data)
    assert all(raw[k]==v for k,v in checks.items()),(checks,raw)

def check(records,signature):
    wanted=expected()
    assert len(records)==len(wanted)==11
    for raw,event in zip(records,wanted):check_record(raw,event)
    assert sum(r['mem_valid'] for r in records)==3
    assert signature==(1,SIGNATURE),signature
    return dict(retirements=11,memory_effects=3,signature=SIGNATURE,
                poison_excluded=CODE+28 not in [r['pc'] for r in records])

def check_commit(before,after,tail_before,tail_after,raw):
    assert after==before+(raw is not None)
    want=tail_before
    if raw is not None:want=((want<<64)|(raw['pc']<<32)|raw['instruction'])&((1<<2048)-1)
    assert tail_after==want,'committed tail differs from pre-edge retirement'

def check_guard(raw):
    if raw is not None:
        assert (raw['pc'],raw['instruction'],raw['rf_write_en'],raw['mem_valid'],
                raw['csr_valid'],raw['trap'],raw['priv'])==(GUARD,0x6f,0,0,0,0,3)
