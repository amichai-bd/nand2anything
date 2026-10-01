"""Fixed literal program for real-cache admission and destructive-MMIO holding."""

from src.nand2linux.dv.reset.rv32_words import li32, addi, lw, lbu, sw, jal, csrrw, csrrs, mret

BASE, HOT, COLD, UART = 0x80000000, 0x80006100, 0x80007200, 0x10000000
VALUE = 0x13579bdf


def program():
    words, names, effects = [], {}, []

    def emit(name, instruction, effect=None):
        pc = BASE+4*len(words)
        if name:
            names[name] = pc
        words.extend(instruction if isinstance(instruction, list) else [instruction])
        if effect:
            effects.append(dict(pc=pc, **effect))

    def load(name, rd, base, offset, address, value, byte=False):
        emit(name, (lbu if byte else lw)(rd, base, offset),
             dict(address=address, write=0, mask=1 if byte else 15, value=value))

    emit(None, li32('s0', HOT))
    emit(None, li32('s1', COLD))
    emit(None, li32('s2', UART))
    emit(None, li32('t0', VALUE))
    load('warmup', 'a0', 's0', 0, HOT, 0x11223344)
    for index in range(8):
        offset = 4*(index % 2)
        load('hot_load_'+str(index), 'a'+str(index), 's0', offset, HOT+offset,
             0x11223344 if offset == 0 else 0x55667788)
    for index in range(4):
        emit('hot_store_'+str(index), sw('t0','s0',index*4),
             dict(address=HOT+index*4, write=1, mask=15, value=VALUE))
    # Keep the cold load and younger UART read within one fetch-buffer line.
    while len(words) % 4:
        emit(None, addi('zero','zero',0))
    load('cold', 'a0', 's1', 0, COLD, 0x66778899)
    load('uart_first', 'a1', 's2', 0, UART, 0x5a, byte=True)
    load('after_uart', 'a2', 's0', 0, HOT, VALUE)
    load('uart_second', 'a3', 's2', 0, UART, 0xa6, byte=True)
    emit('stop', jal('zero',0))
    words += [0]*((COLD-BASE)//4+4-len(words))
    words[(HOT-BASE)//4:(HOT-BASE)//4+4] = [0x11223344,0x55667788,0xaabbccdd,0xdeadbeef]
    words[(COLD-BASE)//4] = 0x66778899
    return words, names, effects


def trap_program():
    words = li32('s0',COLD)+li32('s1',HOT)+li32('t0',BASE+0x100)
    words += [csrrw('zero','mtvec','t0')]
    while len(words) % 4:
        words.append(addi('zero','zero',0))
    load_pc = BASE+len(words)*4
    words += [lw('a0','s0',0),addi('t1','zero',7),0x00000073,addi('a1','a0',1),sw('a1','s1',0),jal('zero',0)]
    names = dict(load=load_pc,trap=load_pc+8,store=load_pc+16,stop=load_pc+20,handler=BASE+0x100)
    words += [0]*(0x100//4-len(words))
    words += [csrrs('t0','mepc','zero'),addi('t0','t0',4),csrrw('zero','mepc','t0'),mret()]
    words += [0]*((COLD-BASE)//4+4-len(words))
    words[(COLD-BASE)//4] = 0x66778899
    return words,names
