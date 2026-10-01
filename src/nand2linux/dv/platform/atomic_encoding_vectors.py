"""Issue63 residual ISA vectors, explicit golden effects independent of RTL."""
import struct
from src.nand2linux.dv.reset.rv32_words import addi, lui, lw, sw

CODE, DATA = 0x80000000, 0x80001000
SEED, STARTUP, EXECUTION, HALT, READ = 85, 6500, 12000, 220, 200
MAX_CYCLES = 16 + STARTUP + EXECUTION + HALT + 5 * (READ + 1)
MASK = 0xffffffff


def vectors():
    words, rows, assembly, labels = [], [], [], {}

    def emit(text, word, *, rd=None, value=0, memory=None, label=None, nonzero=False):
        if label:
            labels[label] = CODE + 4 * len(words)
            assembly.append(label + ':')
        row = dict(pc=CODE + 4 * len(words), instruction=word, rf_write_en=int(rd not in (None, 0)),
                   mem_valid=int(memory is not None), csr_valid=0, csr_write=0, trap=0, priv=3)
        if rd not in (None, 0):
            row.update(rf_rd=rd)
            if not nonzero:
                row['rf_data'] = value & MASK
        if memory is not None:
            write, address, data = memory
            row.update(mem_write=int(write), mem_addr=address, mem_byte_en=15)
            row['mem_wdata' if write else 'mem_rdata'] = data & MASK
        row['nonzero_sc'] = nonzero
        words.append(word); rows.append(row); assembly.append(text)

    emit('lui x8,0x80001', lui(8, 0x80001), rd=8, value=DATA)
    for flags, suffix in enumerate(('', '.rl', '.aq', '.aqrl')):
        address = DATA + flags * 4
        if flags:
            emit('addi x8,x8,4', addi(8, 8, 4), rd=8, value=address)

        def immediate(rd, value):
            emit(f'addi x{rd},x0,{value}', addi(rd, 0, value), rd=rd, value=value)

        def atomic(name, funct5, rd, old, new=None, *, failed=False):
            rs2 = 0 if name == 'lr' else 5
            word = (funct5 << 27) | (flags << 25) | (rs2 << 20) | (8 << 15) | (2 << 12) | (rd << 7) | 0x2f
            operands = f'x{rd},(x8)' if name == 'lr' else f'x{rd},x5,(x8)'
            memory = None if failed else (name != 'lr', address, old if name == 'lr' else new)
            emit(f'{name}.w{suffix} {operands}', word, rd=rd,
                 value=0 if name == 'sc' else old, memory=memory,
                 nonzero=failed, label=f'f{flags}_{name}_{len(words)}')

        immediate(5, 7)
        emit('sw x5,0(x8)', sw(5, 8, 0), memory=(True, address, 7))
        atomic('lr', 2, 0, 7)  # x0 must still establish the reservation.
        immediate(5, 9)
        atomic('sc', 3, 10, 7, 9)
        atomic('lr', 2, 11, 9)
        immediate(5, 11)
        atomic('sc', 3, 0, 9, 11)  # x0 must write and consume the reservation.
        atomic('sc', 3, 12, 11, failed=True)
        emit('lw x13,0(x8)', lw(13, 8, 0), rd=13, value=11, memory=(False, address, 11))
        immediate(5, 5)
        atomic('amoadd', 0, 0, 11, 16)  # Suppressed old-value RF result is not suppressed memory work.
        emit('lw x14,0(x8)', lw(14, 8, 0), rd=14, value=16, memory=(False, address, 16))
        immediate(5, -1)
        atomic('amomax', 20, 15, 16, 16)
        emit('lw x16,0(x8)', lw(16, 8, 0), rd=16, value=16, memory=(False, address, 16))
        atomic('amomaxu', 28, 17, 16, MASK)
        emit('lw x18,0(x8)', lw(18, 8, 0), rd=18, value=MASK, memory=(False, address, MASK))
    immediate(5, 99)
    emit('sw x5,4(x8)', sw(5, 8, 4), memory=(True, DATA + 16, 99), label='signature')
    guard = CODE + len(words) * 4
    assembly.extend(['guard:', 'jal x0,guard'])
    words.append(0x6f)
    labels.update(_start=CODE, guard=guard)
    return dict(words=words, rows=rows, assembly='\n'.join(assembly) + '\n', labels=labels,
                reads=[MASK] * 4 + [99])


def check_record(raw, wanted):
    assert all(raw[k] == v for k, v in wanted.items() if k != 'nonzero_sc'), (wanted, raw)
    if wanted['nonzero_sc']:
        assert 0 < raw['rf_data'] <= MASK, raw


def check(records, reads):
    want = vectors()
    assert len(records) == len(want['rows'])
    for raw, row in zip(records, want['rows']):
        check_record(raw, row)
    assert [tuple(r) for r in reads] == [(1, value) for value in want['reads']], reads
    atoms = [r for r in records if r['instruction'] & 127 == 0x2f]
    assert len(atoms) == 32
    return dict(retirements=len(records), atomics=len(atoms), x0_atomics=12,
                encodings=[0, 1, 2, 3], coherent_words=want['reads'])


def check_guard(raw):
    if raw is not None:
        check_record(raw, dict(pc=vectors()['labels']['guard'], instruction=0x6f,
                              rf_write_en=0, mem_valid=0, csr_valid=0, csr_write=0,
                              trap=0, priv=3, nonzero_sc=False))


def check_image(elf, binary, symbols):
    """ELF32 static executable, one matching executable load and exact ISA bytes."""
    assert elf[:7] == b'\x7fELF\x01\x01\x01'
    h = struct.unpack_from('<16sHHIIIIIHHHHHH', elf)
    assert h[1:5] == (2, 243, 1, CODE)
    assert h[9] == 32 and 0 < h[10] < 16 and h[5] + h[9]*h[10] <= len(elf)
    want = vectors()
    assert binary == b''.join(w.to_bytes(4, 'little') for w in want['words'])
    loads = []
    for i in range(h[10]):
        kind, offset, va, pa, size, memory, flags, alignment = struct.unpack_from('<8I', elf, h[5] + i*32)
        assert kind not in (2, 3)
        if kind != 1:
            continue
        prefix = CODE - va
        assert va == pa and 0 <= prefix <= 4096 and size == memory and flags & 1
        assert offset + size <= len(elf) and size - prefix == len(binary)
        assert elf[offset + prefix:offset + size] == binary
        loads.append((va, size, flags, alignment))
    assert len(loads) == 1
    assert all(symbols[name] == address for name, address in want['labels'].items())
    return dict(bytes=len(binary), loads=loads, labels=want['labels'], retirements=len(want['rows']))
