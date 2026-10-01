"""Architectural oracle for the full-privilege core at the isolated 1 KiB checkpoint map.

Encoders and the integer M oracle are shared with the first RV32IM consumer;
CSR state, trap transitions and memory checks are nand2linux-owned.
"""
from .baremetal_model import Observation
from src.nand2doom.dv.core.rv32im_model import m_result, signed, u32


def sext(value, bits):
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


class SparseWords(dict):
    """Bounded canonical image/store map; absent RAM words read zero."""
    def __missing__(self, key):
        return 0

    def __setitem__(self, key, value):
        assert key in self or len(self) < 1024, 'reference sparse word bound'
        super().__setitem__(key, value)


class Machine:
    def __init__(self, words, *, base=0, size=1024):
        assert base >= 0 and size > 0 and base % 4 == size % 4 == 0
        assert base + size <= 2**32
        self.base, self.size = base, size
        if (base, size) == (0, 1024):
            self.memory = list(words) + [0] * (256 - len(words))
        else:
            assert len(words) <= 1024 and len(words) * 4 <= size
            self.memory = SparseWords()
            for index, word in enumerate(words):
                self.memory[base // 4 + index] = word
        self.reg = [0] * 32
        self.pc = base
        self.order = self.instret = self.cycles = 0
        self.priv = 3
        self.csr = {0x300: 0, 0x301: 0x40141101, 0x305: 0,
                    0x340: 0, 0x341: 0, 0x342: 0, 0x343: 0}

    def step(self):
        pc = self.pc
        insn = self.memory[pc // 4] if self.base <= pc < self.base + self.size else 0
        fields = dict(order=self.order, pc=pc, instruction=insn, next_pc=u32(pc+4),
                      rd_address=0, rd_write=0, rd_write_data=0,
                      memory_valid=0, memory_write=0, memory_address=0,
                      memory_read_data=0, memory_write_data=0,
                      memory_read_mask=0, memory_write_mask=0,
                      trap=0, cause=0, trap_value=0)
        rd, rs1, rs2 = (insn >> 7) & 31, (insn >> 15) & 31, (insn >> 20) & 31
        op, f3, f7 = insn & 127, (insn >> 12) & 7, insn >> 25
        a, b = self.reg[rs1], self.reg[rs2]
        result = None
        exception = None
        counter_written = False
        imm = sext(insn >> 20, 12)
        if not self.base <= pc < self.base + self.size:
            exception = (1, pc)
        elif op == 0x37:
            result = insn & 0xfffff000
        elif op == 0x17:
            result = pc + (insn & 0xfffff000)
        elif op in (0x13, 0x33):
            right = u32(imm) if op == 0x13 else b
            if op == 0x33 and f7 == 1:
                result = m_result(f3, a, b)
            elif f3 == 0:
                result = a - right if op == 0x33 and f7 == 32 else a + right
            elif f3 == 1:
                result = a << (right & 31)
            elif f3 == 2:
                result = int(signed(a) < signed(right))
            elif f3 == 3:
                result = int(a < right)
            elif f3 == 4:
                result = a ^ right
            elif f3 == 5:
                result = (signed(a) if f7 == 32 else a) >> (right & 31)
            elif f3 == 6:
                result = a | right
            elif f3 == 7:
                result = a & right
        elif op in (0x03, 0x23):
            offset = imm if op == 3 else sext(((insn >> 25) << 5) | rd, 12)
            addr = u32(a + offset)
            store = op == 0x23
            if f3 != 2:
                raise AssertionError('oracle only supports checkpoint word accesses')
            if addr % 4:
                exception = (6 if store else 4, addr)
            elif not self.base <= addr < self.base + self.size:
                exception = (7 if store else 5, addr)
            else:
                fields.update(memory_valid=1, memory_write=int(store), memory_address=addr)
                if store:
                    self.memory[addr // 4] = b
                    fields.update(memory_write_data=b, memory_write_mask=15)
                else:
                    result = self.memory[addr // 4]
                    fields.update(memory_read_data=result, memory_read_mask=15)
        elif op in (0x6f, 0x67, 0x63):
            if op == 0x6f:
                off = sext(((insn >> 31) << 20) | (((insn >> 12) & 255) << 12)
                           | (((insn >> 20) & 1) << 11) | (((insn >> 21) & 1023) << 1), 21)
                target = u32(pc + off)
                result = pc + 4
            elif op == 0x67:
                assert f3 == 0
                target = u32(a + imm) & ~1
                result = pc + 4
            else:
                take = {0: a == b, 1: a != b, 4: signed(a) < signed(b),
                        5: signed(a) >= signed(b), 6: a < b, 7: a >= b}[f3]
                off = sext(((insn >> 31) << 12) | (((insn >> 7) & 1) << 11)
                           | (((insn >> 25) & 63) << 5) | (((insn >> 8) & 15) << 1), 13)
                target = u32(pc + off) if take else pc + 4
            fields['next_pc'] = target
            if target % 4:
                exception = (0, target)
        elif op == 0x0f and f3 in (0, 1):
            pass
        elif op == 0x73 and f3 in (1, 2, 3, 5, 6, 7):
            addr = insn >> 20
            operand = rs1 if f3 >= 5 else a
            write = f3 in (1, 5) or rs1 != 0
            # CSR read is sampled in execute, two pipeline edges before its public
            # Q104 retire record. The model clock follows that documented offset.
            read_cycles = (self.cycles - 2) & ((1 << 64) - 1)
            counters = {0xb00: read_cycles & 0xffffffff, 0xb80: read_cycles >> 32,
                        0xb02: self.instret & 0xffffffff, 0xb82: self.instret >> 32}
            if addr not in self.csr and addr not in counters or (addr >> 10 == 3 and write):
                exception = (2, insn)
            else:
                result = (self.csr | counters)[addr]
                value = operand if f3 in (1, 5) else result | operand if f3 in (2, 6) else result & ~operand
                value = u32(value)
                if write:
                    if addr == 0x300:
                        value &= sum(1 << bit for bit in (1,3,5,7,8,11,12,13,14,17,18,19,20,21,22))
                        if (value >> 11) & 3 == 2:
                            value &= ~(3 << 11)
                        if (value >> 13) & 3 == 3:
                            value |= 1 << 31
                    elif addr == 0x305:
                        value &= ~2
                    elif addr == 0x341:
                        value &= ~3
                    elif addr == 0x301:
                        value = 0x40141101
                    if addr in (0xb02, 0xb82):
                        counter_written = True
                        self.instret = ((self.instret & 0xffffffff00000000) | value
                                        if addr == 0xb02 else (value << 32) | (self.instret & 0xffffffff))
                    elif addr in (0xb00, 0xb80):
                        self.cycles = ((self.cycles & 0xffffffff00000000) | value
                                       if addr == 0xb00 else (value << 32) | (self.cycles & 0xffffffff))
                    else:
                        self.csr[addr] = value
        elif insn == 0x30200073:
            fields['next_pc'] = self.csr[0x341]
            status = self.csr[0x300]
            self.priv = (status >> 11) & 3
            self.csr[0x300] = (status & ~0x1888) | 0x80 | ((status >> 4) & 8)
            if self.priv != 3:
                self.csr[0x300] &= ~(1 << 17)
        elif insn in (0x73, 0x100073):
            exception = (8 + self.priv, 0) if insn == 0x73 else (3, pc)
        else:
            exception = (2, insn)
        if exception:
            cause, value = exception
            fields.update(next_pc=self.csr[0x305] & ~3, trap=1, cause=cause, trap_value=value)
            self.csr.update({0x341: pc & ~3, 0x342: cause, 0x343: value,
                             0x300: (self.csr[0x300] & ~0x1888) | (self.priv << 11) | ((self.csr[0x300] & 8) << 4)})
            self.priv = 3
        else:
            if result is not None and rd:
                self.reg[rd] = u32(result)
                fields.update(rd_address=rd, rd_write=1, rd_write_data=u32(result))
            if not counter_written:
                self.instret = (self.instret + 1) & ((1 << 64) - 1)
        self.pc = fields['next_pc']
        self.order += 1
        return Observation(**fields)
