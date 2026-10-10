"""Minimal RV32 instruction encoder for the warm-reset stall programs.

Only the forms the composed stall tests need (RV32I loads/stores/branches/
jumps/ALU, RV32A lr.w/sc.w, csrrw/csrrs, mret, sfence.vma). Encodings follow
the RISC-V unprivileged/privileged specifications; test_rv32_words.py checks
them against known words. Pure Python, no toolchain."""

REGS = {f"x{i}": i for i in range(32)}
REGS.update(zero=0, ra=1, sp=2, gp=3, tp=4, t0=5, t1=6, t2=7, s0=8, s1=9, a0=10, a1=11, a2=12, a3=13,
            a4=14, a5=15, a6=16, a7=17, s2=18, s3=19, s4=20, s5=21, s6=22, s7=23, s8=24, s9=25, s10=26,
            s11=27, t3=28, t4=29, t5=30, t6=31)
CSR = dict(mstatus=0x300, mepc=0x341, satp=0x180, mtvec=0x305, medeleg=0x302)


def _reg(name):
    return REGS[name] if isinstance(name, str) else int(name)


def _bits(value, width):
    return value & ((1 << width) - 1)


def r_type(opcode, funct3, funct7, rd, rs1, rs2):
    return (funct7 << 25) | (_reg(rs2) << 20) | (_reg(rs1) << 15) | (funct3 << 12) | (_reg(rd) << 7) | opcode


def i_type(opcode, funct3, rd, rs1, imm):
    assert -2048 <= imm < 2048, imm
    return (_bits(imm, 12) << 20) | (_reg(rs1) << 15) | (funct3 << 12) | (_reg(rd) << 7) | opcode


def s_type(opcode, funct3, rs1, rs2, imm):
    assert -2048 <= imm < 2048, imm
    imm = _bits(imm, 12)
    return ((imm >> 5) << 25) | (_reg(rs2) << 20) | (_reg(rs1) << 15) | (funct3 << 12) | ((imm & 0x1F) << 7) | opcode


def b_type(funct3, rs1, rs2, offset):
    assert -4096 <= offset < 4096 and offset % 2 == 0, offset
    imm = _bits(offset, 13)
    return (((imm >> 12) & 1) << 31) | (((imm >> 5) & 0x3F) << 25) | (_reg(rs2) << 20) | (_reg(rs1) << 15) | \
        (funct3 << 12) | (((imm >> 1) & 0xF) << 8) | (((imm >> 11) & 1) << 7) | 0x63


def u_type(opcode, rd, imm20):
    return (_bits(imm20, 20) << 12) | (_reg(rd) << 7) | opcode


def lui(rd, imm20):
    return u_type(0x37, rd, imm20)


def auipc(rd, imm20):
    return u_type(0x17, rd, imm20)


def addi(rd, rs1, imm):
    return i_type(0x13, 0, rd, rs1, imm)


def andi(rd, rs1, imm):
    return i_type(0x13, 7, rd, rs1, imm)


def ori(rd, rs1, imm):
    return i_type(0x13, 6, rd, rs1, imm)


def slli(rd, rs1, shamt):
    return i_type(0x13, 1, rd, rs1, shamt)


def srli(rd, rs1, shamt):
    return i_type(0x13, 5, rd, rs1, shamt)


def add(rd, rs1, rs2):
    return r_type(0x33, 0, 0, rd, rs1, rs2)


def lw(rd, rs1, imm):
    return i_type(0x03, 2, rd, rs1, imm)


def lbu(rd, rs1, imm):
    return i_type(0x03, 4, rd, rs1, imm)


def sw(rs2, rs1, imm):
    return s_type(0x23, 2, rs1, rs2, imm)


def sb(rs2, rs1, imm):
    return s_type(0x23, 0, rs1, rs2, imm)


def beq(rs1, rs2, offset):
    return b_type(0, rs1, rs2, offset)


def bne(rs1, rs2, offset):
    return b_type(1, rs1, rs2, offset)


def jal(rd, offset):
    assert -(1 << 20) <= offset < (1 << 20) and offset % 2 == 0, offset
    imm = _bits(offset, 21)
    return (((imm >> 20) & 1) << 31) | (((imm >> 1) & 0x3FF) << 21) | (((imm >> 11) & 1) << 20) | \
        (((imm >> 12) & 0xFF) << 12) | (_reg(rd) << 7) | 0x6F


def lr_w(rd, rs1):
    return r_type(0x2F, 2, 0b0001000, rd, rs1, 0)


def sc_w(rd, rs2, rs1):
    return r_type(0x2F, 2, 0b0001100, rd, rs1, rs2)


def csrrw(rd, csr, rs1):
    return (CSR[csr] << 20) | (_reg(rs1) << 15) | (1 << 12) | (_reg(rd) << 7) | 0x73


def csrrs(rd, csr, rs1):
    return (CSR[csr] << 20) | (_reg(rs1) << 15) | (2 << 12) | (_reg(rd) << 7) | 0x73


def csrrc(rd, csr, rs1):
    return (CSR[csr] << 20) | (_reg(rs1) << 15) | (3 << 12) | (_reg(rd) << 7) | 0x73


def mret():
    return 0x30200073


def sfence_vma(rs1='zero', rs2='zero'):
    """sfence.vma rs1, rs2 (x0, x0 by default: the whole-TLB form)."""
    return 0x12000073 | (_reg(rs2) << 20) | (_reg(rs1) << 15)


def nop():
    return addi(0, 0, 0)


def li32(rd, value):
    """Two-instruction 32-bit constant load (lui + addi with sign fix-up)."""
    value &= 0xFFFFFFFF
    low = value & 0xFFF
    if low >= 0x800:
        low -= 0x1000
    high = ((value - low) >> 12) & 0xFFFFF
    return [lui(rd, high), addi(rd, rd, low)]


def assemble(items):
    """Flatten a list of words / word lists into one word list."""
    words = []
    for item in items:
        words.extend(item if isinstance(item, list) else [item])
    for word in words:
        assert 0 <= word < (1 << 32), hex(word)
    return words
