"""Two small G2 programs; constants/expected effects are ISA-level inputs."""
DATA = 0x80006100
# Four dirty lines and the allocating fifth share one set in every cache
# geometry: a 4096-byte stride is a multiple of the way size (1024 bytes at
# 4 KiB, 4096 bytes at 16 KiB), above the code and below DATA
DIRTY = tuple(0x80000800 + 4096 * i for i in range(4))
ALLOCATE = 0x80004800
ATOMIC = 0x80006100
ROOT_PTE = 0x80008404
LEAF_PTE = 0x80009004
TRANSLATED = 0x8000a100
VIRTUAL = 0x40401100


def program_a():
    code = ['li s0,0x80006100', 'cold: lw a0,0(s0)',
            'addi zero,zero,0', 'warm: lw a1,0(s0)',
            'li s1,0x10000000', 'poll_a: lbu t0,5(s1)',
            'andi t0,t0,32', 'beqz t0,poll_a', 'li t0,65', 'uart_a: sb t0,0(s1)']
    effects = []
    for lane in range(4):
        value = 0x81 + lane
        code += [f'li t0,{value}', f'sb_{lane}: sb t0,{lane}(s0)',
                 f'lb_{lane}: lb a2,{lane}(s0)', f'lbu_{lane}: lbu a3,{lane}(s0)']
        effects += [(f'sb_{lane}', 'store', DATA + lane, 1, value),
                    (f'lb_{lane}', 'load_signed', DATA + lane, 1, None),
                    (f'lbu_{lane}', 'load', DATA + lane, 1, None)]
    for lane in (0, 2):
        value = 0x9280 + lane
        code += [f'li t0,{value}', f'sh_{lane}: sh t0,{lane}(s0)',
                 f'lh_{lane}: lh a2,{lane}(s0)', f'lhu_{lane}: lhu a3,{lane}(s0)']
        effects += [(f'sh_{lane}', 'store', DATA + lane, 2, value),
                    (f'lh_{lane}', 'load_signed', DATA + lane, 2, None),
                    (f'lhu_{lane}', 'load', DATA + lane, 2, None)]
    for i, address in enumerate(DIRTY):
        code += [f'li s0,{address}', f'li t0,{0x12345600 + i}', f'dirty_{i}: sw t0,0(s0)']
        effects.append((f'dirty_{i}', 'store', address, 4, 0x12345600 + i))
    code += [f'li s0,{ALLOCATE}', 'evict: lw a0,0(s0)']
    for i, address in enumerate(DIRTY):
        code += [f'li s0,{address}', f'reload_{i}: lw a0,0(s0)']
        effects.append((f'reload_{i}', 'load', address, 4, None))
    code += ['poll_b: lbu t0,5(s1)', 'andi t0,t0,32', 'beqz t0,poll_b',
             'li t0,66', 'uart_b: sb t0,0(s1)', 'li t0,165',
             'scratch_store: sb t0,7(s1)', 'scratch_load: lbu a0,7(s1)', 'j pass',
             '.org 0x800']
    for i in range(5):
        if i:
            code.append(f'.org {0x800 + 4096 * i}')
        code.append('.word 0x01020304,0x11223344,0x55667788,0x99aabbcc')
    code += ['.org 0x6100', '.word 0x12345678,0,0,0', '.org 0x6210', '.text']
    # Jump to shared pass tail is resolved by the existing assembler helper.
    names = ['cold', 'warm', 'uart_a', 'uart_b', 'evict', 'scratch_store', 'scratch_load']
    return '\n'.join(code), names + [effect[0] for effect in effects], effects


def program_b():
    code = f'''li s0,{ATOMIC}
li t0,9
atomic_add: amoadd.w a0,t0,(s0)
atomic_lr: lr.w a1,(s0)
li t0,27
atomic_sc: sc.w a2,t0,(s0)
atomic_load: lw a3,0(s0)
li t0,0x80080008
csrw satp,t0
sfence.vma
li s0,{VIRTUAL}
li t0,0x20800
csrw mstatus,t0
translated: lw a4,0(s0)
translated_again: lw a5,0(s0)
csrw mstatus,zero
j pass
.org 0x6100
.word 7,0,0,0
.org 0x8404
.word 0x20002401
.org 0x9004
.word 0x200028c7
.org 0xa100
.word 0x76543210,0,0,0
.org 0xa210
.text
'''
    names = ['atomic_add', 'atomic_lr', 'atomic_sc', 'atomic_load', 'translated', 'translated_again']
    return code, names
