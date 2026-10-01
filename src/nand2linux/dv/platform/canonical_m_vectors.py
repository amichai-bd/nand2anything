"""Retained C6 M matrix, relocated without changing its arithmetic oracle."""
from dataclasses import replace
import random

from .machine_model import Machine
from src.nand2doom.dv.core.rv32im_model import encode_j, encode_r, load_immediate

CODE = 0x80000000
SEED = 85
STARTUP = 6500
HALT = 220


def operand_pairs(seed=SEED):
    rng = random.Random(seed)
    boundary = [0, 1, 0xffffffff, 0x80000000, 0x7fffffff, 2, 0xfffffffb]
    return [(a, b) for a in boundary for b in boundary] + [
        (rng.getrandbits(32), rng.getrandbits(32)) for _ in range(32)]


def batches(seed=SEED):
    pairs = operand_pairs(seed)
    result = []
    for start in range(0, len(pairs), 10):
        group = pairs[start:start + 10]
        words = []
        for a, b in group:
            words += load_immediate(1, a) + load_immediate(2, b)
            words += [encode_r(1, 2, 1, op, 3 + op) for op in range(8)]
            words += [encode_r(1, 2, 1, 0, 0)]
        stop = len(words) * 4
        words += [encode_j(0, 0)]
        assert len(words) <= 256
        # Retained iterative-op allowance plus a conservative cold line allowance.
        execution = 1500 + 34 * 9 * len(group) + 200 * ((len(words) + 3) // 4)
        result.append(dict(start=start, pairs=group, words=words, stop=CODE + stop,
                           execution=execution, budget=STARTUP + execution + HALT + 16))
    return result


MAX_CYCLES = sum(batch['budget'] for batch in batches())


def expected(words):
    """No address-sensitive operation is in this slice: relocate PCs only."""
    machine = Machine(words)
    result = []
    for _ in words:
        old = machine.step()
        result.append(replace(old, pc=CODE + old.pc, next_pc=CODE + old.next_pc))
    assert result[-1].instruction == 0x6f
    return tuple(result)


def check_record(raw, event):
    required = dict(pc=event.pc, instruction=event.instruction,
                    rf_write_en=event.rd_write, mem_valid=0, csr_valid=0, trap=0, priv=3)
    assert not event.memory_valid and not event.trap
    if event.rd_write:
        required.update(rf_rd=event.rd_address, rf_data=event.rd_write_data)
    assert all(raw[k] == value for k, value in required.items()), (required, raw)


def check_commit(before, after, old_tail, new_tail, raw):
    assert after == before + (raw is not None)
    wanted = old_tail if raw is None else (
        (old_tail << 64) | (raw['pc'] << 32) | raw['instruction']) & ((1 << 2048) - 1)
    assert new_tail == wanted


def check(records, batch):
    wanted = expected(batch['words'])
    assert len(records) == len(wanted)
    for raw, event in zip(records, wanted):
        check_record(raw, event)
    m_records = [r for r in records if r['instruction'] & 0xfe00007f == 0x02000033]
    assert len(m_records) == 9 * len(batch['pairs'])
    assert sum(not r['rf_write_en'] for r in m_records) == len(batch['pairs'])
    return dict(pairs=len(batch['pairs']), m_operations=len(m_records), retirements=len(records))
