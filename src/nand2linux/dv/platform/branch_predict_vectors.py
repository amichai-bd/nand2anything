"""Directed branch-prediction programs (#308, platform MAS "Branch prediction").

Each case is a bare-metal M-mode program whose every retirement is checked
against the architectural reference (machine_model.Machine, extended here
with the M-mode satp CSR and sfence.vma, an ordering no-op under Bare). The
programs train the fetch-stage BTB, the decode fallback and the RAS, then
break their predictions:
- direction and target mispredicts;
- a BTB index alias and a same-index, same-partial-tag alias 4 MiB away;
- RAS overflow;
- self-modified code (stale BTB entries across fence.i, no BTB clear);
- satp writes and sfence.vma inside a predicted loop (no BTB clear);
- a trap on a predicted path, and a predicted target whose fetch faults on
  the wrong path.
The timing witness is one bound: a trained backward branch retires back to
back with its target (a fetch-stage prediction costs no bubble).
"""
import dataclasses

from .machine_model import Machine
from src.nand2doom.dv.core.rv32im_model import (
    encode_csr as CSR, encode_i, encode_s, encode_j, encode_b, load_immediate,
)

CODE, SIZE = 0x80000000, 0x04000000
HANDLER, DATA, INVALID = CODE + 0x800, CODE + 0x3000, 0x40000000
# Same BTB index and partial tag: 64 entries x 14 tag bits of the word address
ALIAS_DISTANCE = 1 << (2 + 6 + 14)
SEED, STARTUP, HALT = 85, 6500, 220
SATP, SFENCE, RET, ECALL, MRET, FENCE_I = 0x180, 0x12000073, 0x00008067, 0x73, 0x30200073, 0x100f
# A reserved branch encoding (funct3 = 2): branch opcode, illegal instruction
ILLEGAL_BRANCH = 0x00002063
RA, SP, T0, T1, T2, S0, S1, A0, A1 = 1, 2, 5, 6, 7, 8, 9, 10, 11


class Asm:
    """A word list with labels; branch, jump, load-address and computed-word
    fixups are resolved by build()."""

    def __init__(self, base=CODE):
        self.base, self.words, self.labels, self.fix = base, [], {}, []

    @property
    def pc(self):
        return self.base + 4 * len(self.words)

    def label(self, name):
        self.labels[name] = self.pc

    def emit(self, *words):
        self.words.extend(words)

    def li(self, rd, value):
        words = load_immediate(rd, value)
        if len(words) == 1:
            words.append(0x13)  # fixed two-word form keeps layouts stable
        self.emit(*words)

    def addi(self, rd, rs1, imm):
        self.emit(encode_i(imm, rs1, 0, rd))

    def b(self, f3, rs1, rs2, target):
        self.fix.append((len(self.words), 'b', target, (rs1, rs2, f3)))
        self.emit(0)

    def jal(self, rd, target):
        self.fix.append((len(self.words), 'j', target, rd))
        self.emit(0)

    def la(self, rd, target):
        """rd <- the address of a label (two words)."""
        self.fix.append((len(self.words), 'la', target, rd))
        self.emit(0, 0)

    def li_beq_always(self, rd, at, target):
        """rd <- the encoding of 'beq x0, x0, target' placed at label at."""
        self.fix.append((len(self.words), 'beq', (at, target), rd))
        self.emit(0, 0)

    def pad_to(self, address):
        assert address >= self.pc
        self.emit(*[0x13] * ((address - self.pc) // 4))

    def build(self):
        for index, kind, target, args in self.fix:
            here = self.base + 4 * index
            if kind == 'b':
                rs1, rs2, f3 = args
                self.words[index] = encode_b(self.labels[target] - here, rs2, rs1, f3)
            elif kind == 'j':
                self.words[index] = encode_j(self.labels[target] - here, args)
            else:
                value = (self.labels[target] if kind == 'la' else
                         encode_b(self.labels[target[1]] - self.labels[target[0]], 0, 0, 0))
                words = load_immediate(args, value)
                self.words[index:index + 2] = words + [0x13] * (2 - len(words))
        return self.words


def prologue(asm):
    asm.li(T0, HANDLER)
    asm.emit(CSR(0x305, T0, 1, 0))
    asm.li(SP, DATA + 0x400)


def skip_handler(asm):
    """Trap handler at HANDLER: record mcause in s1, resume after the trap."""
    asm.pad_to(HANDLER)
    asm.emit(CSR(0x342, 0, 2, S1), CSR(0x341, 0, 2, T2), encode_i(4, T2, 0, T2),
             CSR(0x341, T2, 1, 0), MRET)


def finish(asm, name, *, extra=(), traps=0, witness=None):
    if 'stop' not in asm.labels:
        asm.label('stop')
        asm.emit(0x6f)  # jal x0, 0: the halt guard spins here
    words = asm.build()
    case = dict(name=name, segments=[(CODE, words)] + list(extra), stop=asm.labels['stop'],
                guard=asm.labels['stop'], traps=traps, witness=None)
    if witness:
        case['witness'] = dict(branch=asm.labels[witness[0]], target=asm.labels[witness[1]],
                               trained=witness[2])
    return case


def end(asm):
    asm.label('stop')
    asm.emit(0x6f)


def loop_case():
    """A trained backward branch retires back to back with its target."""
    a = Asm(); prologue(a)
    a.li(T1, 40); a.addi(A0, 0, 0)
    a.label('loop')
    a.addi(A0, A0, 1); a.addi(A1, A1, 3)
    a.label('back')
    a.b(1, A0, T1, 'loop')                      # bne a0, t1, loop
    end(a)
    return finish(a, 'loop-back-edge', witness=('back', 'loop', 8))


def direction_case():
    """An alternating inner branch: both direction-mispredict forms recover."""
    a = Asm(); prologue(a)
    a.li(T1, 24); a.addi(A0, 0, 0); a.addi(S0, 0, 0)
    a.label('loop')
    a.emit(encode_i(1, A0, 7, T2))              # andi t2, a0, 1
    a.b(0, T2, 0, 'even')                       # beq t2, x0, even
    a.addi(S0, S0, 5)
    a.label('even')
    a.addi(A0, A0, 1)
    a.b(1, A0, T1, 'loop')
    end(a)
    return finish(a, 'direction')


def calls_case():
    """Recursion deeper than the RAS (12 > 8), twice: overflowed returns
    mispredict and recover."""
    a = Asm(); prologue(a)
    a.addi(S0, 0, 2)
    a.label('round')
    a.addi(A0, 0, 12)
    a.jal(RA, 'f')
    a.addi(S0, S0, -1)
    a.b(1, S0, 0, 'round')
    a.jal(0, 'stop')
    a.label('f')
    a.addi(SP, SP, -4); a.emit(encode_s(0, RA, SP, 2))
    a.addi(A0, A0, -1)
    a.b(0, A0, 0, 'base')
    a.jal(RA, 'f')
    a.label('base')
    a.emit(encode_i(0, SP, 2, RA, 0x03)); a.addi(SP, SP, 4)
    a.emit(RET)
    end(a)
    return finish(a, 'calls-ras-overflow')


def jalr_case():
    """A jalr call through a register alternating between two routines."""
    a = Asm(); prologue(a)
    a.addi(S0, 0, 16)
    a.label('loop')
    a.emit(encode_i(1, S0, 7, T2))              # andi t2, s0, 1
    a.la(T0, 'ta')
    a.b(0, T2, 0, 'call')
    a.la(T0, 'tb')
    a.label('call')
    a.emit(encode_i(0, T0, 0, RA, 0x67))        # jalr ra, 0(t0)
    a.addi(S0, S0, -1)
    a.b(1, S0, 0, 'loop')
    a.jal(0, 'stop')
    a.label('ta'); a.addi(A0, A0, 1); a.emit(RET)
    a.label('tb'); a.addi(A1, A1, 1); a.emit(RET)
    end(a)
    return finish(a, 'jalr-target')


def alias_case():
    """An always-taken branch at x, a call 256 bytes away (same BTB index, other
    tag) and a never-taken branch exactly ALIAS_DISTANCE above x (same index
    and partial tag): every alias costs a redirect only."""
    a = Asm(); prologue(a)
    a.addi(S0, 0, 12)
    a.label('loop')
    a.label('x'); a.b(0, 0, 0, 'xt')            # beq x0, x0, xt
    a.label('xt')
    a.jal(RA, 'y')
    a.la(T0, 'x'); a.li(T1, ALIAS_DISTANCE)
    a.emit(0x006282b3)                          # add t0, t0, t1
    a.emit(encode_i(0, T0, 0, RA, 0x67))        # jalr ra, 0(t0): the far alias
    a.addi(S0, S0, -1)
    a.b(1, S0, 0, 'loop')
    a.jal(0, 'stop')
    end(a)
    a.pad_to(a.labels['x'] + 256)
    a.label('y'); a.addi(A1, A1, 1); a.emit(RET)
    far = [encode_b(8, RA, 0, 0),               # beq x0, ra, +8: never taken
           encode_i(1, A0, 0, A0),              # addi a0, a0, 1
           RET]
    return finish(a, 'btb-alias', extra=[(a.labels['x'] + ALIAS_DISTANCE, far)])


def smc_case():
    """A trained taken branch is rewritten into an addi (a stale BTB entry on a
    non-transfer), then into a branch to another target (a stale target),
    each store followed by fence.i; the BTB is never cleared."""
    a = Asm(); prologue(a)
    a.addi(S0, 0, 3)                            # three phases of 8 iterations
    a.label('phase')
    a.addi(S1, 0, 8)
    a.label('loop')
    a.label('patched'); a.b(0, 0, 0, 't1')      # beq x0, x0, t1 (rewritten later)
    a.addi(A0, A0, 100)                         # reached once rewritten to addi
    a.jal(0, 'next')
    a.label('t1'); a.addi(A1, A1, 1); a.jal(0, 'next')
    a.label('t2'); a.addi(A1, A1, 7)
    a.label('next')
    a.addi(S1, S1, -1)
    a.b(1, S1, 0, 'loop')
    a.addi(S0, S0, -1)
    a.b(0, S0, 0, 'stop')
    a.la(T0, 'patched')
    a.li(T2, 2)
    a.b(1, S0, T2, 'to_branch')                 # after phase 1: rewrite into an addi
    a.li(T1, encode_i(1, A0, 0, A0))
    a.jal(0, 'store')
    a.label('to_branch')                        # after phase 2: beq x0, x0, t2
    a.li_beq_always(T1, 'patched', 't2')
    a.label('store')
    a.emit(encode_s(0, T1, T0, 2), FENCE_I)     # sw t1, 0(t0); fence.i
    a.jal(0, 'phase')
    end(a)
    return finish(a, 'smc-fence-i')


def stale_case(name, replacement, traps=0):
    """Train 'beq x0, x0, t1' at one PC, then rewrite that word (store +
    fence.i) and run it again: the BTB entry of that PC is still VALID when
    the new word executes, so the stale prediction must be recovered.
    replacement: 'target' (beq x0, x0, t2: a stale different target), or an
    instruction word (a non-transfer, or the reserved branch encoding
    0x00002063 that traps as illegal)."""
    a = Asm(); prologue(a)
    a.addi(S0, 0, 2)                            # two phases of 8 iterations
    a.label('phase')
    a.addi(S1, 0, 8)
    a.label('loop')
    a.label('patched'); a.b(0, 0, 0, 't1')      # beq x0, x0, t1 (rewritten once)
    a.addi(A0, A0, 100)                         # fall-through of a rewritten word
    a.jal(0, 'next')
    a.label('t1'); a.addi(A1, A1, 1); a.jal(0, 'next')
    a.label('t2'); a.addi(A1, A1, 7)
    a.label('next')
    a.addi(S1, S1, -1)
    a.b(1, S1, 0, 'loop')
    a.addi(S0, S0, -1)
    a.b(0, S0, 0, 'stop')
    a.la(T0, 'patched')
    if replacement == 'target':
        a.li_beq_always(T1, 'patched', 't2')
    else:
        a.li(T1, replacement)
    a.emit(encode_s(0, T1, T0, 2), FENCE_I)     # sw t1, 0(t0); fence.i
    a.jal(0, 'phase')
    end(a)
    if traps:
        # Resume after the trapping word; mcause in x31 and mtval in x30
        # (s1 is the counter); the reference checks each read value
        a.pad_to(HANDLER)
        a.emit(CSR(0x342, 0, 2, 31), CSR(0x343, 0, 2, 30), CSR(0x341, 0, 2, T2), encode_i(4, T2, 0, T2),
               CSR(0x341, T2, 1, 0), MRET)
    return finish(a, name, traps=traps)


def satp_case():
    """satp writes and sfence.vma inside a trained loop (M mode, Bare): the
    refetches do not clear the BTB."""
    a = Asm(); prologue(a)
    a.addi(S0, 0, 16)
    a.label('loop')
    a.emit(CSR(SATP, 0, 1, 0))                  # csrw satp, x0
    a.addi(A0, A0, 1)
    a.emit(SFENCE)                              # sfence.vma x0, x0
    a.addi(S0, S0, -1)
    a.b(1, S0, 0, 'loop')
    end(a)
    return finish(a, 'satp-sfence-loop')


def trap_case():
    """The first jalr jumps to INVALID: a fetch access fault, and the jalr
    trains the BTB with that target. Later iterations jump to a valid
    routine: the stale prediction fetches INVALID on the wrong path and must
    not trap. Each iteration also takes an ecall on the predicted path."""
    a = Asm(); prologue(a)
    a.addi(S0, 0, 6)
    a.li(T0, INVALID)
    a.label('loop')
    a.emit(encode_i(0, T0, 0, RA, 0x67))        # jalr ra, 0(t0)
    a.la(T0, 'ok')
    a.emit(ECALL)
    a.addi(S0, S0, -1)
    a.b(1, S0, 0, 'loop')
    a.jal(0, 'stop')
    a.label('ok'); a.addi(A0, A0, 1); a.emit(RET)
    end(a)
    # Handler: a fetch fault (cause 1) resumes at ra; an ecall after it
    a.pad_to(HANDLER)
    a.emit(CSR(0x342, 0, 2, S1))
    a.addi(T2, 0, 1)
    a.b(1, S1, T2, 'not_fetch')
    a.emit(CSR(0x341, RA, 1, 0), MRET)          # mepc <- ra; mret
    a.label('not_fetch')
    a.emit(CSR(0x341, 0, 2, T2), encode_i(4, T2, 0, T2), CSR(0x341, T2, 1, 0), MRET)
    return finish(a, 'trap-and-faulting-predicted-target', traps=7)


def cases():
    built = [make() for make in (loop_case, direction_case, calls_case, jalr_case, alias_case,
                                 smc_case, satp_case, trap_case)]
    built += [stale_case('stale-btb-different-target', 'target'),
              stale_case('stale-btb-non-transfer', encode_i(1, A0, 0, A0)),
              stale_case('stale-btb-illegal-branch-encoding', ILLEGAL_BRANCH, traps=8)]
    for case in built:
        words = sum(len(w) for _, w in case['segments'])
        case['execution'] = 8000 + 40 * words
        case['budget'] = 16 + STARTUP + case['execution'] + HALT
    return built


MAX_CYCLES = sum(c['budget'] for c in cases())


class PredictMachine(Machine):
    """The reference plus the M-mode satp CSR (read/write, no translation in
    M mode) and sfence.vma (no architectural effect without translation)."""

    def __init__(self, segments):
        super().__init__(segments[0][1], base=CODE, size=SIZE)
        for base, words in segments[1:]:
            for index, word in enumerate(words):
                self.memory[base // 4 + index] = word
        self.csr[SATP] = 0

    def step(self):
        insn = self.memory[self.pc // 4] if self.base <= self.pc < self.base + self.size else 0
        if ((insn & 0x7f) == 0x63 and ((insn >> 12) & 7) in (2, 3)) or \
                ((insn & 0x7f) == 0x67 and ((insn >> 12) & 7) != 0):
            # The base Machine does not decode reserved branch/jalr encodings:
            # step an all-zero word (illegal, cause 2) and restore the word
            # as the instruction and trap value
            self.memory[self.pc // 4] = 0
            try:
                event = super().step()
            finally:
                self.memory[event.pc // 4] = insn
            assert event.trap and event.cause == 2
            self.csr[0x343] = insn
            return dataclasses.replace(event, instruction=insn, trap_value=insn)
        if self.base <= self.pc < self.base + self.size and self.memory[self.pc // 4] == SFENCE:
            self.memory[self.pc // 4] = FENCE_I     # same retirement effects: none
            try:
                event = super().step()
            finally:
                self.memory[event.pc // 4] = SFENCE
            return dataclasses.replace(event, instruction=SFENCE)
        return super().step()


def expected(case):
    machine = PredictMachine(case['segments'])
    result = []
    for _ in range(20000):
        old_csr = dict(machine.csr)
        insn = machine.memory[machine.pc // 4] if CODE <= machine.pc < CODE + SIZE else 0
        source, form, addr = (insn >> 15) & 31, (insn >> 12) & 7, insn >> 20
        event = machine.step()
        row = dict(pc=event.pc, instruction=event.instruction, rf_write_en=event.rd_write,
                   mem_valid=event.memory_valid, trap=event.trap, priv=3)
        if event.rd_write:
            row.update(rf_rd=event.rd_address, rf_data=event.rd_write_data)
        if event.trap:
            row.update(trap_cause=event.cause, csr_write=0)
        elif insn & 127 == 0x73 and form in (1, 2, 3, 5, 6, 7):
            write = form in (1, 5) or source != 0
            row.update(csr_valid=1, csr_write=int(write), csr_addr=addr, csr_rdata=old_csr[addr],
                       csr_wdata=machine.csr[addr] if write else 0)
        else:
            row.update(csr_valid=0, csr_write=0)
        if event.memory_valid:
            row.update(mem_write=event.memory_write, mem_addr=event.memory_address,
                       mem_byte_en=event.memory_write_mask or event.memory_read_mask)
            row['mem_wdata' if event.memory_write else 'mem_rdata'] = (
                event.memory_write_data if event.memory_write else event.memory_read_data)
        result.append((event, row))
        if event.pc == case['stop']:
            break
    else:
        raise AssertionError(f"{case['name']}: reference program failed to reach stop")
    assert sum(e.trap for e, _ in result) == case['traps'], case['name']
    return result


def hex_image(case):
    """'@word-offset' segments for load_hex (word addresses relative to CODE)."""
    lines = []
    for base, words in case['segments']:
        lines.append(f'@{(base - CODE) // 4:x}')
        lines.extend(f'{w:08x}' for w in words)
    return '\n'.join(lines) + '\n'


def check_record(raw, wanted):
    assert all(raw[k] == v for k, v in wanted.items()), (wanted, raw)


def check_witness(case, records, cycles):
    """A trained back edge retires in the cycle right after its branch."""
    w = case['witness']
    if w is None:
        return None
    gaps = [cycles[i + 1] - cycles[i] for i, r in enumerate(records[:-1])
            if r['pc'] == w['branch'] and records[i + 1]['pc'] == w['target']]
    assert len(gaps) > w['trained'], (case['name'], gaps)
    trained = gaps[w['trained']:]
    assert all(g == 1 for g in trained), (case['name'], gaps)
    return dict(back_edges=len(gaps), trained_back_to_back=len(trained))
