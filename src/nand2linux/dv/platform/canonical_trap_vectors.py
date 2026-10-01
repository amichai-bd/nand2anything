"""Canonical addresses for the retained twenty-five trap/MRET/FENCE images."""
from .machine_model import Machine
from src.nand2doom.dv.core.rv32im_model import (
    encode_csr as CSR, encode_i, encode_s, encode_j, encode_b, load_immediate,
)

CODE, SIZE = 0x80000000, 0x04000000
HANDLER, MODIFIED, DATA, INVALID = CODE + 0x200, CODE + 0x100, CODE + 0x1000, 0x40000000
SEED, STARTUP, HALT = 85, 6500, 220


def trap_program(instruction, prefix=(), *, fetch_fault=False, mie=8):
    words = load_immediate(1, HANDLER + 3) + [CSR(0x305, 1, 1, 0),
        encode_i(mie, 0, 0, 1), CSR(0x300, 1, 1, 0)] + list(prefix)
    fault = INVALID if fetch_fault else CODE + 4 * len(words)
    resume = CODE + 4 * (len(words) + 1)
    words += [instruction, CSR(0x300, 0, 2, 9), 0x6f]
    assert len(words) < (HANDLER - CODE) // 4
    words += [0x13] * ((HANDLER - CODE) // 4 - len(words))
    words += [CSR(0x300, 0, 2, 20), CSR(0x341, 0, 2, 21),
              CSR(0x342, 0, 2, 22), CSR(0x343, 0, 2, 23)]
    words += load_immediate(21, resume) if fetch_fault else [encode_i(4, 21, 0, 21)]
    words += [CSR(0x341, 21, 1, 0), 0x30200073]
    return dict(words=words, stop=resume, guard=resume+4, fault=fault,
                status=0x88 if mie else 0x80, traps=1)


def cases():
    result = []
    illegal = [0, 0xffffffff, 0x73, 0x100073, CSR(0x777, 0, 2, 4),
        CSR(0xf11, 1, 2, 4), CSR(0xf11, 1, 3, 4), CSR(0xf11, 0, 1, 0),
        CSR(0xf11, 0, 5, 0), CSR(0x340, 0, 4, 4), 0x30208073, 0x10508073, 0x0000200f]
    for index, insn in enumerate(illegal):
        result.append(dict(name=f'trap{index}', **trap_program(insn, [encode_i(0,0,0,1)])))
    for name, base, offset, store in [('load-misaligned',DATA,2,False),
            ('store-misaligned',DATA,2,True), ('load-access',INVALID,0,False),
            ('store-access',INVALID,0,True)]:
        insn = encode_s(offset,4,10,2) if store else encode_i(offset,10,2,4,3)
        result.append(dict(name=name, **trap_program(insn, load_immediate(10,base))))
    for name,insn,prefix in [('jal-misaligned',encode_j(2,4),()),
            ('branch-misaligned',encode_b(2,0,0,0),()),
            ('jalr-misaligned',encode_i(2,10,0,4,0x67),load_immediate(10,DATA))]:
        result.append(dict(name=name, **trap_program(insn,prefix)))
    result.append(dict(name='fetch-access', **trap_program(encode_i(0,10,0,0,0x67),
        load_immediate(10,INVALID),fetch_fault=True)))
    result.append(dict(name='ecall-mie0', **trap_program(0x73,mie=0)))
    # The high MEPC immediate is two words. Resolve its successor label before
    # encoding; the old literal27/terminal24 are not canonical addresses.
    prefix = load_immediate(2,0x1800) + [CSR(0x300,2,1,0)]
    stop = CODE + 4*(len(prefix)+2+2)
    words = prefix + load_immediate(1,stop+3) + [CSR(0x341,1,1,0),0x30200073,0x6f]
    assert CODE+4*(len(words)-1)==stop
    result.append(dict(name='mret-alignment',words=words,stop=stop,guard=stop,traps=0))
    for fence in (0x100f,0xffff9f8f):
        replacement = encode_i(0x61,0,0,5)
        words = load_immediate(1,replacement) + load_immediate(10,MODIFIED)
        words += [encode_s(0,1,10,2),fence]
        words += [encode_j(MODIFIED-(CODE+len(words)*4),0)]
        words += [0x13]*((MODIFIED-CODE)//4-len(words))
        words += [encode_i(0,0,0,5),0x6f]
        result.append(dict(name=f'fence-{fence:08x}',words=words,stop=MODIFIED,
                           guard=MODIFIED+4,traps=0,fence=fence,replacement=replacement))
    assert len(result)==25
    for case in result:
        assert len(case['words'])<=160
        case['execution']=1500+200*((len(case['words'])+3)//4)
        case['budget']=16+STARTUP+case['execution']+HALT
    return result


MAX_CYCLES = sum(c['budget'] for c in cases())


def expected(case):
    machine = Machine(case['words'],base=CODE,size=SIZE)
    result = []
    for _ in range(256):
        old_csr = dict(machine.csr)
        insn = machine.memory[machine.pc//4] if CODE<=machine.pc<CODE+SIZE else 0
        source, form, addr = (insn>>15)&31, (insn>>12)&7, insn>>20
        event = machine.step()
        row = dict(pc=event.pc,instruction=event.instruction,rf_write_en=event.rd_write,
                   mem_valid=event.memory_valid,trap=event.trap,priv=3)
        if event.rd_write:row.update(rf_rd=event.rd_address,rf_data=event.rd_write_data)
        if event.trap:
            row.update(trap_cause=event.cause,csr_write=0)
        elif insn&127==0x73 and form in (1,2,3,5,6,7):
            write = form in (1,5) or source!=0
            row.update(csr_valid=1,csr_write=int(write),csr_addr=addr,csr_rdata=old_csr[addr],
                       csr_wdata=machine.csr[addr] if write else 0)
        else:row.update(csr_valid=0,csr_write=0)
        if event.memory_valid:
            row.update(mem_write=event.memory_write,mem_addr=event.memory_address,
                       mem_byte_en=event.memory_write_mask or event.memory_read_mask)
            row['mem_wdata' if event.memory_write else 'mem_rdata'] = (
                event.memory_write_data if event.memory_write else event.memory_read_data)
        result.append((event,row))
        if event.pc==case['stop']:break
    else:raise AssertionError('reference program failed to reach stop')
    traps=[e for e,_ in result if e.trap]
    assert len(traps)==case['traps']
    if traps:
        assert traps[0].pc==case['fault'] and result[-1][0].rd_write_data==case['status']
        assert any(e.instruction==0x30200073 and e.next_pc==case['stop'] for e,_ in result)
        # Handler RF values independently expose architectural fault context.
        assert next(e.rd_write_data for e,_ in result if e.pc==HANDLER+4)==traps[0].pc
        assert next(e.rd_write_data for e,_ in result if e.pc==HANDLER+8)==traps[0].cause
        assert next(e.rd_write_data for e,_ in result if e.pc==HANDLER+12)==traps[0].trap_value
    elif 'fence' in case:
        assert result[-1][0].instruction==case['replacement'] and result[-1][0].rd_write_data==0x61
        assert any(e.instruction==case['fence'] and not e.rd_write for e,_ in result)
        assert sum(e.memory_write for e,_ in result)==1
    else:
        assert result[-2][0].instruction==0x30200073 and result[-2][0].next_pc==case['stop']
    return result


def check_record(raw,wanted):
    assert all(raw[k]==v for k,v in wanted.items()),(wanted,raw)


def check_guard(raw,case):
    if raw is not None:
        check_record(raw,dict(pc=case['guard'],instruction=0x6f,rf_write_en=0,
                             mem_valid=0,csr_valid=0,csr_write=0,trap=0,priv=3))


def check(records,case):
    want=expected(case)
    assert len(records)==len(want)
    for raw,(_,row) in zip(records,want):check_record(raw,row)
    return dict(retirements=len(records),traps=sum(r['trap'] for r in records),
                memory_effects=sum(r['mem_valid'] for r in records),stop=case['stop'])
