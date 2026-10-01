"""Retained CSR/WARL programs with reset-anchored counter reference epochs.

No expected value is obtained from a DUT CSR response. Machine supplies the
retained ISA semantics; CounterEpoch supplies sampled time and commit counts.
"""
from .machine_model import Machine
from src.nand2doom.dv.core.rv32im_model import encode_csr as CSR, encode_i, load_immediate

CODE = 0x80000000
SEED = 85
STARTUP = 6500
HALT = 220
MASK64 = (1 << 64) - 1
COUNTERS = (0xb00, 0xb80, 0xb02, 0xb82)


def cases():
    result = []

    def add(name, words):
        words = words + [0x6f]
        execution = 1500 + 200 * ((len(words) + 3) // 4)
        result.append(dict(name=name, words=words, execution=execution,
                           budget=16 + STARTUP + execution + HALT))

    for form in (1, 2, 3, 5, 6, 7):
        for operand in (0, 3, 31):
            words = [encode_i(0x55, 0, 0, 1), CSR(0x340, 1, 1, 0)]
            words += load_immediate(2, operand)
            words += [CSR(0x340, 2 if form < 5 else operand, form, 2),
                      CSR(0x340, 0, 2, 3), CSR(0x340, 0, 3, 0)]
            add(f'form{form}-operand{operand}', words)
    words = [CSR(addr, 0, 2, 5) for addr in
             (0x300, 0x301, 0x305, 0x340, 0x341, 0x342, 0x343, *COUNTERS)]
    for addr in (0x300, 0x305, 0x341, 0x342, 0x343, *COUNTERS):
        words += load_immediate(1, 0xffffffff)
        words += [CSR(addr, 1, 1, 0), CSR(addr, 0, 2, 3),
                  CSR(addr, 0, 5, 0), CSR(addr, 0, 2, 4)]
    words += [encode_i(0, 0, 0, 1), CSR(0xb02, 1, 2, 2), CSR(0xb02, 0, 2, 3),
              CSR(0xb82, 1, 3, 2), CSR(0xb02, 0, 2, 3)]
    add('counters-warl', words)
    add('misa-zero-reads', [CSR(0x301, 0, form, 3) for form in (2, 3, 6, 7)])
    for form in (1, 2, 3, 5, 6, 7):
        add(f'misa-form{form}', load_immediate(1, 0xffffffff) +
            [CSR(0x301, 1, form, 2), CSR(0x301, 0, 2, 3)])
    for mpp in (0, 1, 2, 3):
        add(f'mpp{mpp}', load_immediate(1, mpp << 11) +
            [CSR(0x300, 1, 1, 0), CSR(0x300, 0, 2, 2)])
    assert len(result) == 30 and all(len(c['words']) <= 256 for c in result)
    return result


MAX_CYCLES = sum(c['budget'] for c in cases())


class CounterEpoch:
    """State BEFORE each non-reset rising edge, from a witnessed zero epoch.

    CSR acceptance captures both independent 64-bit counters before the edge.
    Identity and snapshots advance with the pipeline, preserving values across
    holds, carries and intervening writes. Counter writes land at commit and win
    over that counter's increment; the other counter still progresses.
    """
    def __init__(self):
        self.edge = self.mcycle = self.minstret = 0

    def sample(self, cycle):
        assert cycle == self.edge, ('missing/duplicate epoch edge', cycle, self.edge)
        return self.mcycle, self.minstret

    def commit(self, retired, write=None):
        addr, value = write if write is not None else (None, None)
        assert addr is None or addr in COUNTERS
        for low, high, name, advance in ((0xb00, 0xb80, 'mcycle', True),
                                        (0xb02, 0xb82, 'minstret', retired)):
            old = getattr(self, name)
            if addr == low:
                new = (old & 0xffffffff00000000) | value
            elif addr == high:
                new = (value << 32) | (old & 0xffffffff)
            else:
                new = old + int(advance)
            setattr(self, name, new & MASK64)
        self.edge += 1


class Oracle:
    def __init__(self, words):
        self.machine = Machine(words)
        self.epoch = CounterEpoch()
        self.words = words
        self.retired = self.csr_accesses = self.counter_accesses = 0
        self.pipeline = [None,None,None]  # accepted CSR identities in Q103/104/105

    def tick(self, cycle, raw, *, accept=None, advance=True, trap=False):
        snapshot = self.epoch.sample(cycle)
        if accept is not None:
            assert advance and not trap, ('CSR acceptance during hold/trap',cycle,accept)
            pc,instruction,older = accept
            assert instruction == self.words[(pc-CODE)//4] and instruction & 127 == 0x73
            if instruction >> 20 in COUNTERS:
                assert older == 0 and raw is None and not any(self.pipeline), ('counter path not drained',cycle,accept)
            packet = dict(pc=pc,instruction=instruction,snapshot=snapshot)
        else:
            packet = None
        mature = self.pipeline[-1] if advance else None
        if raw is None:
            assert mature is None, ('missing accepted CSR retirement',cycle,mature)
            self.epoch.commit(False)
        else:
            assert advance, ('retirement during hold',cycle,raw)
            fields, counter_write = self.retirement(mature)
            assert all(raw[k] == value for k, value in fields.items()), (cycle, fields, raw)
            self.epoch.commit(True, counter_write)
            self.retired += 1
        if advance:
            self.pipeline = [packet,*self.pipeline[:2]]

    def retirement(self, accepted):
        """Advance ISA-only state and return expected effect, never a DUT value."""
        instruction = self.words[self.machine.pc // 4]
        form, source, address = (instruction >> 12) & 7, (instruction >> 15) & 31, instruction >> 20
        csr = instruction & 127 == 0x73
        counter = csr and address in COUNTERS
        if csr:
            assert accepted is not None and (accepted['pc'],accepted['instruction']) == (CODE+self.machine.pc,instruction), ('CSR identity mismatch',accepted,self.machine.pc)
        else:
            assert accepted is None, ('CSR replaced by non-CSR retirement',accepted)
        sampled_cycle, sampled_instret = accepted['snapshot'] if counter else (
            self.epoch.mcycle, self.epoch.minstret)
        # Machine's retained contract subtracts two for mcycle. Supplying the
        # snapshot+2 preserves that API even across a counter overwrite/carry.
        self.machine.cycles = (sampled_cycle + 2) & MASK64
        self.machine.instret = sampled_instret
        write = csr and (form in (1, 5) or source != 0)
        old = None
        if csr:
            old = ({0xb00: sampled_cycle & 0xffffffff, 0xb80: sampled_cycle >> 32,
                    0xb02: sampled_instret & 0xffffffff, 0xb82: sampled_instret >> 32}.get(address)
                   if counter else self.machine.csr[address])
        event = self.machine.step()
        assert not event.trap and not event.memory_valid
        fields = dict(pc=CODE + event.pc, instruction=event.instruction,
                      rf_write_en=event.rd_write, mem_valid=0, csr_valid=int(csr),
                      csr_write=int(write), csr_wdata=0, trap=0, priv=3)
        if event.rd_write:
            fields.update(rf_rd=event.rd_address, rf_data=event.rd_write_data)
        written = None
        if csr:
            fields.update(csr_addr=address, csr_rdata=old)
            if write:
                if counter:
                    value = self.machine.cycles if address in (0xb00, 0xb80) else self.machine.instret
                    written = value >> 32 if address in (0xb80, 0xb82) else value & 0xffffffff
                else:
                    written = self.machine.csr[address]
                fields['csr_wdata'] = written
            self.csr_accesses += 1
            self.counter_accesses += int(counter)
        return fields, (address, written) if counter and write else None

    def summary(self):
        return dict(retirements=self.retired, csr_accesses=self.csr_accesses,
                    counter_accesses=self.counter_accesses, mcycle=self.epoch.mcycle,
                    minstret=self.epoch.minstret, cycles=self.epoch.edge)
