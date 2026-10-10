"""Interrupt-acceptance programs and the architectural retire-trace oracle.

Pure Python (no cocotb): the directed programs of the n2l_interrupt_take
target and the checker that replays their retire records against the RISC-V
privileged rules for taking an interrupt (platform DV.md "Interrupt
acceptance"). The checker tracks privilege, mstatus, mie, mideleg and medeleg
from the committed CSR writes, traps and xRETs, and requires of every
interrupt trap record that

* the interrupt was enabled and deliverable in the architectural state of
  the interrupted instruction (mie bit, mideleg routing, MIE/SIE by mode),
* the interrupted instruction left no architectural effect (no register
  write, no memory access) and is neither an lr/sc/amo nor a wfi,
* the handler's xRET returns to exactly the interrupted instruction.

Programs count every interrupt whose mip bit is not set at handler entry as
spurious and fail on any.
"""

MSTATUS_SIE, MSTATUS_MIE, MSTATUS_SPIE, MSTATUS_MPIE, MSTATUS_SPP = 1, 3, 5, 7, 8
MRET, SRET, WFI = 0x30200073, 0x10200073, 0x10500073
INTERRUPT = 1 << 31
MSI, MTI, MEI, SSI = INTERRUPT | 3, INTERRUPT | 7, INTERRUPT | 11, INTERRUPT | 1
PRIV_U, PRIV_S, PRIV_M = 0, 1, 3

# Data layout shared by the programs (identity-mapped RAM)
SAVE, SSAVE, CNT, DATA = 0x80008000, 0x80008080, 0x80008100, 0x80010000
# CNT word offsets
C_TIMER, C_SOFT, C_SYNC, C_SPURIOUS, C_LFSR = 0, 4, 8, 12, 16
C_CLAIM0, C_RXIDX, C_EXT, C_SSOFT, C_SSYNC, C_PHASE = 20, 24, 28, 32, 36, 40
BUF_OFFSET = 0x100           # received UART bytes at CNT + BUF_OFFSET

UART_BYTES = 24


def uart_byte(index):
    """The byte the testbench sends as the index-th UART RX character."""
    return 0x41 + index % 26


EQUATES = f'''
.equ CLINT_MSIP, 0x02000000
.equ CLINT_CMP,  0x02004000
.equ CLINT_TIME, 0x0200bff8
.equ UART, 0x10000000
.equ PLIC_PRIO1, 0x0c000004
.equ PLIC_EN0, 0x0c002000
.equ PLIC_THR0, 0x0c200000
.equ PLIC_CLAIM0, 0x0c200004
.equ SAVE, {SAVE:#x}
.equ SSAVE, {SSAVE:#x}
.equ CNT, {CNT:#x}
.equ DATA, {DATA:#x}
'''


def m_handler(*, tmin=100, timer_extra='', ecall_body='j fail'):
    """Machine handler: timer re-arm (xorshift delta tmin..tmin+63), MSIP
    clear, PLIC claim / UART drain / complete, skip of synchronous faults;
    the mip bit of every interrupt must be set at entry (else spurious)."""
    return f'''
mhandler:
    csrrw t0, mscratch, t0
    sw t1, 0(t0)
    sw t2, 4(t0)
    sw t3, 8(t0)
    sw t4, 16(t0)
    sw t5, 20(t0)
    sw t6, 24(t0)
    csrr t1, mscratch
    sw t1, 12(t0)
    csrw mscratch, t0
    li t4, CNT
    csrr t1, mcause
    bgez t1, m_sync
    andi t1, t1, 31
    csrr t2, mip
    srl t2, t2, t1
    andi t2, t2, 1
    bnez t2, m_pending
    lw t2, {C_SPURIOUS}(t4)
    addi t2, t2, 1
    sw t2, {C_SPURIOUS}(t4)
    j m_ret
m_pending:
    li t2, 7
    beq t1, t2, m_timer
    li t2, 3
    beq t1, t2, m_soft
    li t2, 11
    beq t1, t2, m_ext
    j fail
m_timer:
    lw t2, {C_TIMER}(t4)
    addi t2, t2, 1
    sw t2, {C_TIMER}(t4)
    lw t1, {C_LFSR}(t4)
    slli t2, t1, 13
    xor t1, t1, t2
    srli t2, t1, 17
    xor t1, t1, t2
    slli t2, t1, 5
    xor t1, t1, t2
    sw t1, {C_LFSR}(t4)
    andi t1, t1, 63
    addi t1, t1, {tmin}
    li t2, CLINT_TIME
    lw t3, 0(t2)
    add t1, t1, t3
    li t2, CLINT_CMP
    li t3, -1
    sw t3, 4(t2)
    sw t1, 0(t2)
    sw zero, 4(t2)
{timer_extra}
    j m_ret
m_soft:
    lw t2, {C_SOFT}(t4)
    addi t2, t2, 1
    sw t2, {C_SOFT}(t4)
    li t2, CLINT_MSIP
    sw zero, 0(t2)
    j m_ret
m_ext:
    li t5, PLIC_CLAIM0
    lw t1, 0(t5)
    bnez t1, m_ext_claimed
    lw t2, {C_CLAIM0}(t4)
    addi t2, t2, 1
    sw t2, {C_CLAIM0}(t4)
    j m_ret
m_ext_claimed:
    li t3, UART
    lbu t2, 2(t3)
m_ext_rx:
    lbu t2, 5(t3)
    andi t2, t2, 1
    beqz t2, m_ext_done
    lbu t2, 0(t3)
    lw t6, {C_RXIDX}(t4)
    add t6, t6, t4
    sb t2, {BUF_OFFSET}(t6)
    lw t6, {C_RXIDX}(t4)
    addi t6, t6, 1
    sw t6, {C_RXIDX}(t4)
    j m_ext_rx
m_ext_done:
    sw t1, 0(t5)
    lw t2, {C_EXT}(t4)
    addi t2, t2, 1
    sw t2, {C_EXT}(t4)
    j m_ret
m_sync:
    li t2, 9
    beq t1, t2, m_ecall
    lw t2, {C_SYNC}(t4)
    addi t2, t2, 1
    sw t2, {C_SYNC}(t4)
    j m_skip
m_ecall:
{ecall_body}
m_skip:
    csrr t2, mepc
    addi t2, t2, 4
    csrw mepc, t2
m_ret:
    lw t1, 0(t0)
    lw t2, 4(t0)
    lw t3, 8(t0)
    lw t4, 16(t0)
    lw t5, 20(t0)
    lw t6, 24(t0)
    lw t0, 12(t0)
    mret
'''


def m_setup():
    """mtvec/mscratch, zeroed counters and a fixed xorshift seed."""
    words = ''.join(f'    sw zero, {offset}(t4)\n' for offset in range(0, 48, 4))
    return f'''
    la t0, mhandler
    csrw mtvec, t0
    li t0, SAVE
    csrw mscratch, t0
    li t4, CNT
{words}    li t1, 0x2545f491
    sw t1, {C_LFSR}(t4)
'''


ARM_TIMER = '''
    li t0, CLINT_TIME
    lw t1, 0(t0)
    addi t1, t1, {delay}
    li t0, CLINT_CMP
    li t2, -1
    sw t2, 4(t0)
    sw t1, 0(t0)
    sw zero, 4(t0)
'''

DISARM_TIMER = '''
    li t0, CLINT_CMP
    li t1, -1
    sw t1, 4(t0)
    sw t1, 0(t0)
'''


def m_workload(iterations):
    """Machine-mode kernel returning a checksum in a0 that depends only on
    memory it never writes: loads, stores (two far, write-allocate misses),
    load-use, mul/div, branches, a CSR read, an AMO, a fence, and every
    eighth iteration an access fault, a misaligned load and a misaligned
    store that the handler skips."""
    return f'''
workload:
    li s0, DATA
    li s1, 0
    li s2, {iterations}
    li s3, 0x9e3779b9
    li s4, DATA + 0x20000
    li s5, DATA + 0x40000
wl_loop:
    lw a0, 0(s0)
    add s1, s1, a0
    mul a1, s1, s3
    xor s1, s1, a1
    sw s1, 4(s0)
    sw s1, 0(s4)
    sw a1, 0(s5)
    addi s0, s0, 40
    li a6, 0x1010
    add s4, s4, a6
    add s5, s5, a6
    divu a2, s1, s2
    add s1, s1, a2
    andi a3, s2, 7
    bnez a3, wl_skip
    li a4, 0x00001000
    lw a5, 0(a4)
    lw a5, 3(s0)
    sh a5, 1(s0)
    amoadd.w a6, a3, (s5)
wl_skip:
    csrr a6, mscratch
    add s1, s1, a6
    fence
    addi s2, s2, -1
    bnez s2, wl_loop
    mv a0, s1
    ret
'''


def program_m_storm(iterations=96, min_timer=8):
    """Program A: the kernel twice, interrupts off then on (timer storm plus
    testbench MSIP writes); equal checksums and equal fault counts."""
    return EQUATES + m_setup() + f'''
    csrw mie, zero
    csrci mstatus, 8
    call workload
    mv s10, a0
    lw s8, {C_SYNC}(t4)
''' + ARM_TIMER.format(delay=200) + f'''
    li t0, 0x88
    csrw mie, t0
    csrsi mstatus, 8
    call workload
    mv s9, a0
    csrci mstatus, 8
    csrw mie, zero
''' + DISARM_TIMER + f'''
    bne s9, s10, fail
    lw t1, {C_SYNC}(t4)
    slli s8, s8, 1
    bne t1, s8, fail
    lw t1, {C_SPURIOUS}(t4)
    bnez t1, fail
    lw t1, {C_TIMER}(t4)
    li t2, {min_timer}
    blt t1, t2, fail
    j pass
''' + m_workload(iterations) + m_handler()


def program_s_sv32(iterations=96, min_ssoft=4):
    """Program B: an S-mode Sv32 kernel over sixteen 4 KiB pages (D-TLB
    thrash, walks), delegated page faults, a delegated SSIP the machine
    timer handler raises, SIE toggles, and an exact S-level edge (the
    successor of `csrsi sip` takes the SSIP); kernel run twice, equal
    checksums."""
    ecall_body = f'''
    lw t2, {C_PHASE}(t4)
    bnez t2, m_ecall_off
    li t2, 1
    sw t2, {C_PHASE}(t4)
    li t2, CLINT_TIME
    lw t1, 0(t2)
    addi t1, t1, 150
    li t2, CLINT_CMP
    li t3, -1
    sw t3, 4(t2)
    sw t1, 0(t2)
    sw zero, 4(t2)
    li t2, 0x82
    csrw mie, t2
    j m_skip
m_ecall_off:
    csrw mie, zero
    li t2, CLINT_CMP
    li t3, -1
    sw t3, 4(t2)
    sw t3, 0(t2)
    j m_skip
'''
    return EQUATES + m_setup() + f'''
    la t0, shandler
    csrw stvec, t0
    li t0, SSAVE
    csrw sscratch, t0
    li t0, 0x80080800
    li t1, 0x200000cf
    sw t1, 0(t0)
    li t0, 0x80080400
    li t1, 0x20020401
    sw t1, 0(t0)
    li t0, 0x80081000
    li t2, 0
pt_loop:
    slli t3, t2, 2
    add t3, t3, t2
    andi t3, t3, 15
    li t5, 0x80100
    add t3, t3, t5
    slli t3, t3, 10
    ori t3, t3, 0xc7
    slli t5, t2, 2
    add t5, t5, t0
    sw t3, 0(t5)
    addi t2, t2, 1
    li t5, 16
    blt t2, t5, pt_loop
    sw zero, 64(t0)
    li t0, 0x80080080
    csrw satp, t0
    sfence.vma
    li t0, 0x2000
    csrw medeleg, t0
    li t0, 2
    csrw mideleg, t0
    csrw mie, zero
    li t0, 0x800
    csrw mstatus, t0
    la t0, s_entry
    csrw mepc, t0
    mret
s_entry:
    call s_workload
    mv s10, a0
    ecall
    csrsi sstatus, 2
    call s_workload
    mv s9, a0
    csrsi sip, 2
s_edge:
    addi s0, s0, 1
    csrci sstatus, 2
    ecall
    bne s9, s10, fail
    li t4, CNT
    lw t1, {C_SPURIOUS}(t4)
    bnez t1, fail
    lw t1, {C_SSOFT}(t4)
    li t2, {min_ssoft}
    blt t1, t2, fail
    lw t1, {C_SSYNC}(t4)
    li t2, {2 * (iterations // 8)}
    bne t1, t2, fail
    j pass
s_workload:
    li s1, 0
    li s2, {iterations}
    li s3, 0x40000000
sw_loop:
    andi a3, s2, 15
    slli a3, a3, 12
    srli a4, s2, 4
    slli a4, a4, 4
    add a3, a3, a4
    add a3, a3, s3
    lw a0, 0(a3)
    add s1, s1, a0
    slli a1, s1, 3
    xor s1, s1, a1
    sw s1, 8(a3)
    mul a2, s1, s2
    add s1, s1, a2
    andi a5, s2, 7
    bnez a5, sw_skip
    li a5, 0x40010000
    lw a6, 0(a5)
    csrrci a6, sstatus, 2
    addi s1, s1, 3
    andi a6, a6, 2
    csrs sstatus, a6
sw_skip:
    addi s2, s2, -1
    bnez s2, sw_loop
    mv a0, s1
    ret
shandler:
    csrrw t0, sscratch, t0
    sw t1, 0(t0)
    sw t2, 4(t0)
    sw t3, 8(t0)
    csrr t1, sscratch
    sw t1, 12(t0)
    csrw sscratch, t0
    li t3, CNT
    csrr t1, scause
    bgez t1, s_sync
    andi t1, t1, 31
    li t2, 1
    bne t1, t2, fail
    csrr t2, sip
    andi t2, t2, 2
    bnez t2, s_soft
    lw t2, {C_SPURIOUS}(t3)
    addi t2, t2, 1
    sw t2, {C_SPURIOUS}(t3)
    j s_ret
s_soft:
    csrci sip, 2
    lw t2, {C_SSOFT}(t3)
    addi t2, t2, 1
    sw t2, {C_SSOFT}(t3)
    j s_ret
s_sync:
    lw t2, {C_SSYNC}(t3)
    addi t2, t2, 1
    sw t2, {C_SSYNC}(t3)
    csrr t2, sepc
    addi t2, t2, 4
    csrw sepc, t2
s_ret:
    lw t1, 0(t0)
    lw t2, 4(t0)
    lw t3, 8(t0)
    lw t0, 12(t0)
    sret
''' + m_handler(timer_extra='    csrsi mip, 2', ecall_body=ecall_body)


def program_plic_uart(iterations=16):
    """Program C: UART RX bytes (testbench) through PLIC source 1 to MEIP;
    claim, drain, complete in the handler while the kernel runs with MIE
    toggles; every byte in order, no zero claim, no spurious entry."""
    compare = f'''
    li t5, 0
cmp_loop:
    add t3, t4, t5
    lbu t1, {BUF_OFFSET}(t3)
    li t2, 26
    remu t2, t5, t2
    addi t2, t2, 0x41
    bne t1, t2, fail
    addi t5, t5, 1
    li t2, {UART_BYTES}
    blt t5, t2, cmp_loop
'''
    return EQUATES + m_setup() + f'''
    li a2, UART
    li t1, 0x07
    sb t1, 2(a2)
    li t1, 1
    sb t1, 1(a2)
    li t0, PLIC_PRIO1
    li t1, 1
    sw t1, 0(t0)
    li t0, PLIC_THR0
    sw zero, 0(t0)
    li t0, PLIC_EN0
    li t1, 2
    sw t1, 0(t0)
    li t0, 0x808
    csrw mie, t0
    csrsi mstatus, 8
uart_wait:
    call workload
    csrci mstatus, 8
    addi s7, s7, 1
    csrsi mstatus, 8
    lw t1, {C_RXIDX}(t4)
    li t2, {UART_BYTES}
    blt t1, t2, uart_wait
    csrci mstatus, 8
    csrw mie, zero
''' + compare + f'''
    lw t1, {C_SPURIOUS}(t4)
    bnez t1, fail
    lw t1, {C_CLAIM0}(t4)
    bnez t1, fail
    j pass
''' + m_workload(iterations) + m_handler()


EDGE_LABELS = ('e1', 'e2', 'e3', 'e5', 'e6', 'e7', 'e8', 'e8l', 'e8b', 'e9n', 'e10', 'e11n', 'e13t',
               'e14b', 'e15n')


def program_edges():
    """Program D: exact acceptance edges, each a fixed expected (pc, cause)."""
    return EQUATES + m_setup() + '''
    li a0, CLINT_MSIP
    li a1, 1
    li t0, 8
    csrw mie, t0
    csrsi mstatus, 8
    sw a1, 0(a0)
e1: addi s0, s0, 1
    csrci mstatus, 8
    sw a1, 0(a0)
    nop
    nop
    nop
    nop
    csrsi mstatus, 8
e2: addi s0, s0, 1
    csrw mie, zero
    sw a1, 0(a0)
    nop
    nop
    li t0, 8
    csrs mie, t0
e3: addi s0, s0, 1
    csrci mstatus, 8
    sw a1, 0(a0)
    csrr t1, mip
    andi t1, t1, 8
    beqz t1, fail
    sw zero, 0(a0)
    csrr t1, mip
    andi t1, t1, 8
    bnez t1, fail
    csrsi mstatus, 8
    li a2, 0x00001000
    sw a1, 0(a0)
e5: lw a3, 0(a2)
    li a2, DATA + 1
    sw a1, 0(a0)
e6: sw a3, 0(a2)
    li a3, 1000
    li a4, 7
    sw a1, 0(a0)
e7: div a5, a3, a4
    li t1, 142
    bne a5, t1, fail
    li a2, DATA + 0x40
    sw zero, 0(a2)
    li a3, 0x5a5a
    sw a1, 0(a0)
e8: sw a3, 0(a2)
e8l: lw t1, 0(a2)
e8b: bne t1, a3, fail
    li a2, DATA + 0x80
    sw zero, 0(a2)
    li a3, 5
    sw a1, 0(a0)
e9: amoadd.w a4, a3, (a2)
e9n: addi s0, s0, 1
    lw t1, 0(a2)
    bne t1, a3, fail
    li a3, 0x1234
    sw a1, 0(a0)
e10: csrw sscratch, a3
    csrr t1, sscratch
    bne t1, a3, fail
    li t0, 0x80
    csrw mie, t0
''' + ARM_TIMER.format(delay=300) + '''
e11: wfi
e11n: addi s0, s0, 1
    csrw mie, zero
''' + DISARM_TIMER + '''
    csrci mstatus, 8
    li t0, 0x80
    csrw mie, t0
''' + ARM_TIMER.format(delay=200) + '''
e12: wfi
    csrr t1, mip
    andi t1, t1, 0x80
    beqz t1, fail
''' + DISARM_TIMER + '''
    csrw mie, zero
    csrsi mstatus, 8
    li t0, 8
    csrw mie, t0
    sw a1, 0(a0)
e13: beq zero, zero, e13t
    j fail
e13t:
    li t0, PLIC_PRIO1
    li t1, 1
    sw t1, 0(t0)
    li t0, PLIC_THR0
    sw zero, 0(t0)
    li t0, PLIC_EN0
    li t1, 2
    sw t1, 0(t0)
    li t0, 0x800
    csrw mie, t0
    li a2, UART
    li a3, 2
    sb a3, 1(a2)
e14a: addi s0, s0, 1
e14b: addi s0, s0, 1
    li t0, PLIC_EN0
    sw zero, 0(t0)
    sb a3, 1(a2)
    nop
    nop
    nop
    nop
    li t1, 2
    sw t1, 0(t0)
e15: addi s0, s0, 1
e15n:
    csrw mie, zero
    sb zero, 1(a2)
    sw zero, 0(t0)
    csrci mstatus, 8
    lw t1, 12(t4)
    bnez t1, fail
    j pass
''' + m_handler()


def edge_expectation(symbols):
    """The exact trap sequence of program D, in retire order.

    Acceptance waits for *every* older Q103 access to be verified, and for
    load-use replay (platform MAS "Interrupt acceptance"). With II1 cache
    admission, e8's store and load follow the CLINT store back to back:
    each extends the unverified window. The dependent e8b branch is the
    first eligible slot, after the load-use replay ends. This is one exact
    witness, not a set of allowed PCs; all other edges remain unchanged.
    """
    s = symbols
    return [(s['e1'], MSI), (s['e2'], MSI), (s['e3'], MSI),
            (s['e5'], MSI), (s['e5'], 5),
            (s['e6'], MSI), (s['e6'], 6),
            (s['e7'], MSI), (s['e8b'], MSI), (s['e9n'], MSI), (s['e10'], MSI),
            (s['e11n'], MTI), (s['e13t'], MSI), (s['e14b'], MEI), (s['e15n'], MEI)]


def _bit(value, index):
    return (value >> index) & 1


def _opcode_class(word):
    opcode = word & 0x7f
    funct3 = (word >> 12) & 7
    if opcode == 0x03:
        return 'load'
    if opcode == 0x23:
        return 'store'
    if opcode == 0x2f:
        return 'atomic'
    if opcode == 0x33 and (word >> 25) == 1:
        return 'muldiv'
    if opcode == 0x63:
        return 'branch'
    if opcode in (0x6f, 0x67):
        return 'jump'
    if opcode == 0x73:
        if word == WFI:
            return 'wfi'
        if word in (MRET, SRET):
            return 'xret'
        return 'csr' if funct3 else 'system'
    if opcode == 0x0f:
        return 'fence'
    return 'alu'


class TraceOracle:
    """Replays retire records; raises AssertionError on the first violation."""

    def __init__(self):
        self.priv = PRIV_M
        self.mstatus = 0
        self.mie = 0
        self.mideleg = 0
        self.medeleg = 0
        self.stack = []            # (pc, interrupt) per open trap
        self.expect_pc = None
        self.interrupts = []       # (pc, cause, class)
        self.traps = []            # (pc, cause) in retire order

    def _enter(self, record, cause):
        interrupt = bool(cause & INTERRUPT)
        code = cause & 0x1f
        if interrupt:
            delegated = self.priv != PRIV_M and _bit(self.mideleg, code)
        else:
            delegated = self.priv != PRIV_M and _bit(self.medeleg, code)
        if delegated:
            spie = _bit(self.mstatus, MSTATUS_SIE)
            self.mstatus &= ~((1 << MSTATUS_SIE) | (1 << MSTATUS_SPIE) | (1 << MSTATUS_SPP))
            self.mstatus |= (spie << MSTATUS_SPIE) | ((self.priv == PRIV_S) << MSTATUS_SPP)
            self.priv = PRIV_S
        else:
            mpie = _bit(self.mstatus, MSTATUS_MIE)
            self.mstatus &= ~((1 << MSTATUS_MIE) | (1 << MSTATUS_MPIE) | (3 << 11))
            self.mstatus |= (mpie << MSTATUS_MPIE) | (self.priv << 11)
            self.priv = PRIV_M
        self.stack.append((record['pc'], interrupt))

    def _check_interrupt(self, record, cause):
        code = cause & 0x1f
        word = record['instruction']
        kind = _opcode_class(word)
        where = f"pc={record['pc']:#x} cause={cause:#x}"
        assert _bit(self.mie, code), f'interrupt not enabled in mie: {where}'
        if _bit(self.mideleg, code):
            assert self.priv == PRIV_U or (self.priv == PRIV_S and _bit(self.mstatus, MSTATUS_SIE)), \
                f'delegated interrupt not deliverable: {where} priv={self.priv}'
        else:
            assert self.priv != PRIV_M or _bit(self.mstatus, MSTATUS_MIE), \
                f'machine interrupt taken with MIE clear: {where}'
        assert kind not in ('atomic', 'wfi'), f'{kind} interrupted: {where}'
        assert not record['rf_write_en'] and not record['mem_valid'], \
            f'interrupted instruction has an effect: {where}'
        self.interrupts.append((record['pc'], cause, kind))

    def step(self, record):
        if self.expect_pc is not None:
            assert record['pc'] == self.expect_pc, \
                f"interrupt return to {record['pc']:#x}, expected {self.expect_pc:#x}"
            self.expect_pc = None
        assert record['priv'] == self.priv, \
            f"retired in priv {record['priv']} at {record['pc']:#x}, tracked {self.priv}"
        if record['trap']:
            cause = record['trap_cause']
            self.traps.append((record['pc'], cause))
            if cause & INTERRUPT:
                self._check_interrupt(record, cause)
            self._enter(record, cause)
            return
        if record['csr_valid'] and record['csr_write']:
            address, value = record['csr_addr'], record['csr_wdata']
            if address in (0x300, 0x100):
                self.mstatus = value
            elif address in (0x304, 0x104):
                self.mie = value
            elif address == 0x303:
                self.mideleg = value
            elif address == 0x302:
                self.medeleg = value
        if record['instruction'] == MRET:
            mpp = (self.mstatus >> 11) & 3
            mpie = _bit(self.mstatus, MSTATUS_MPIE)
            self.mstatus &= ~((1 << MSTATUS_MIE) | (3 << 11))
            self.mstatus |= (mpie << MSTATUS_MIE) | (1 << MSTATUS_MPIE)
            self.priv = mpp
            self._return()
        elif record['instruction'] == SRET:
            spp = _bit(self.mstatus, MSTATUS_SPP)
            spie = _bit(self.mstatus, MSTATUS_SPIE)
            self.mstatus &= ~((1 << MSTATUS_SIE) | (1 << MSTATUS_SPP))
            self.mstatus |= (spie << MSTATUS_SIE) | (1 << MSTATUS_SPIE)
            self.priv = PRIV_S if spp else PRIV_U
            self._return()

    def _return(self):
        if self.stack:
            pc, interrupt = self.stack.pop()
            if interrupt:
                self.expect_pc = pc


def check_trace(records):
    """Run the oracle over one program's records; returns the oracle."""
    oracle = TraceOracle()
    for record in records:
        oracle.step(record)
    return oracle
