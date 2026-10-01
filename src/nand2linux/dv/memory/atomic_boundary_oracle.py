"""Public atomic boundary expectations; no RTL state or exact SC failure code."""
READ, WRITE = 1, 2
LR, SC, SWAP, ADD = 1, 2, 3, 4
MASK = 0xffffffff


def expected(op, address, operand, old, success=False):
    reads = [] if op == SC else [(READ, address, None)]
    value = operand if op in (SC, SWAP) else (old + operand) & MASK
    writes = [(WRITE, address, value)] if op != LR and (op != SC or success) else []
    return reads + writes


def check_events(actual, wanted):
    assert len(actual) == len(wanted), (actual, wanted)
    for got, (cmd, address, data) in zip(actual, wanted):
        assert (got['command'], got['address'], got['bytes'], got['signed']) == (cmd, address, 15, 0), got
        if data is not None:
            assert got['data'] == data, (got, data)


def check_result(sample, op, old, vaddr, write_data, success=False):
    assert sample['done'] == 1 and sample['busy'] == 1, sample
    if op == SC:
        assert (sample['result'] == 0) if success else (sample['result'] != 0), sample
    else:
        assert sample['result'] == old, sample
    cmd = READ if op == LR else WRITE if op != SC or success else 0
    assert (sample['effect_command'], sample['effect_address'], sample['effect_data'],
            sample['effect_bytes'], sample['effect_signed']) == (
                cmd, vaddr, write_data if cmd == WRITE else 0, 15, 0), sample
    assert sample['request_valid'] == 0, sample


def check_reset(sample):
    assert all(sample[k] == 0 for k in ('busy', 'done', 'request_valid',
        'result', 'effect_command', 'effect_address', 'effect_data',
        'effect_bytes', 'effect_signed')), sample
