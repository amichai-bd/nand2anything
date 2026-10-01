"""ISA-derived full compiled ABI checkpoint; no observed-value calibration."""
import struct
from .machine_model import Machine

CODE = 0x80000000
SIZE = 1024
SIGNATURE = CODE + 0x300
STACK = CODE + SIZE
STARTUP = 6500
# Retained 4000-cycle execution plus one cold transaction per possible code
# line (768/16) and remaining data/stack line (256/16), each bounded by 200.
EXECUTION = 4000 + (48 + 16) * 200
HALT = 220
READ = 200
MAX_CYCLES = 16 + STARTUP + EXECUTION + HALT + 8 * (READ + 1)
SEED = 85


def check_image(elf, binary, symbols):
    """Reject alternate entry/layout before any image can reach the fixture."""
    assert elf[:7] == b'\x7fELF\x01\x01\x01'
    header = struct.unpack_from('<16sHHIIIIIHHHHHH', elf)
    assert header[1:5] == (2, 243, 1, CODE)
    phoff, width, count = header[5], header[9], header[10]
    assert width == 32 and 0 < count < 16 and phoff + width*count <= len(elf)
    assert 0 < len(binary) <= 768 and len(binary) % 4 == 0
    loads = []
    for index in range(count):
        kind, offset, va, pa, size, memory, flags, alignment = struct.unpack_from('<8I', elf, phoff+index*width)
        assert kind not in (2, 3), 'no dynamic loader or interpreter'
        if kind != 1:
            continue
        prefix = CODE-va
        assert va == pa and 0 <= prefix <= 4096
        assert size == memory and offset+size <= len(elf) and flags & 1
        assert size-prefix == len(binary) and elf[offset+prefix:offset+size] == binary
        loads.append(dict(address=va, bytes=size, flags=flags, alignment=alignment))
    assert len(loads) == 1
    assert symbols['_start'] == symbols['checkpoint_base'] == CODE
    assert symbols['signature'] == SIGNATURE and symbols['checkpoint_stack'] == STACK
    for name in ('checkpoint', 'trap_entry'):
        assert CODE <= symbols[name] < CODE+len(binary) and symbols[name] % 4 == 0
    words = [int.from_bytes(binary[i:i+4], 'little') for i in range(0, len(binary), 4)]
    rows, signature, guard = expected(words)
    trap = next(row for row in rows if row['trap'])
    assert rows[rows.index(trap)+1]['pc'] == symbols['trap_entry']
    return dict(loads=loads, symbols=symbols, retirements=len(rows), signature=signature, guard=guard)


def expected(words):
    assert 0 < len(words) <= 192
    machine = Machine(words, base=CODE, size=SIZE)
    rows, events = [], []
    trap_saved = None
    for _ in range(256):
        insn = machine.memory[machine.pc // 4]
        old_csr = dict(machine.csr)
        old_priv = machine.priv
        event = machine.step()
        if event.trap:
            assert trap_saved is None
            trap_saved = tuple(machine.reg[i] for i in (2, 5, 6))
        if insn == 0x30200073:
            assert trap_saved is not None
            assert tuple(machine.reg[i] for i in (2, 5, 6)) == trap_saved, 'trap SP/t0/t1 restoration'
        form, source, addr = (insn >> 12) & 7, (insn >> 15) & 31, insn >> 20
        row = dict(pc=event.pc, instruction=event.instruction,
                   rf_write_en=event.rd_write, mem_valid=event.memory_valid,
                   trap=event.trap, priv=old_priv)
        if event.rd_write:
            row.update(rf_rd=event.rd_address, rf_data=event.rd_write_data)
        if event.trap:
            row.update(trap_cause=event.cause, csr_write=0)
        elif insn & 127 == 0x73 and form in (1, 2, 3, 5, 6, 7):
            write = form in (1, 5) or source != 0
            assert addr in old_csr, 'ABI program must not introduce timing-dependent counters'
            row.update(csr_valid=1, csr_write=int(write), csr_addr=addr,
                       csr_rdata=old_csr[addr], csr_wdata=machine.csr[addr] if write else 0)
        else:
            row.update(csr_valid=0, csr_write=0)
        if event.memory_valid:
            row.update(mem_write=event.memory_write, mem_addr=event.memory_address,
                       mem_byte_en=event.memory_write_mask or event.memory_read_mask)
            row['mem_wdata' if event.memory_write else 'mem_rdata'] = (
                event.memory_write_data if event.memory_write else event.memory_read_data)
        events.append(event)
        rows.append(row)
        if event.memory_write and event.memory_address == SIGNATURE:
            break
    else:
        raise AssertionError('compiled reference completion bound')
    traps = [e for e in events if e.trap]
    assert len(traps) == 1 and traps[0].cause == 11
    assert any(e.instruction == 0x30200073 and e.next_pc == traps[0].pc + 4 for e in events)
    assert any(e.instruction == 0x100f for e in events)
    signature = [machine.memory[(SIGNATURE + 4*i)//4] for i in range(8)]
    assert signature == [0x61c0ffee, 11, traps[0].pc, 0,
                         0xffffff47, 0xfffffff9, 0xfffffffe, 0x88]
    guard = machine.pc
    assert machine.memory[guard // 4] == 0x6f, 'completion must lead directly to side-effect-free loop'
    return rows, signature, guard


def check_record(raw, wanted):
    assert all(raw[k] == value for k, value in wanted.items()), (wanted, raw)


def check(records, reads, words):
    rows, signature, guard = expected(words)
    assert len(records) == len(rows)
    for raw, wanted in zip(records, rows):
        check_record(raw, wanted)
    assert reads == [(1, word) for word in signature]
    return dict(retirements=len(rows), memory_effects=sum(r['mem_valid'] for r in rows),
                traps=1, signature=signature, guard=guard)


def check_guard(raw, guard):
    if raw is not None:
        check_record(raw, dict(pc=guard, instruction=0x6f, rf_write_en=0,
                              mem_valid=0, trap=0, csr_valid=0, csr_write=0, priv=3))
