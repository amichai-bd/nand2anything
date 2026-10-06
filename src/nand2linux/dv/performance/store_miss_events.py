"""Passive event counts, sampled at the same pre-edge phase as retirement.

Events may overlap: their sum is not an additive stall-cycle total.
"""
EVENTS = ('ifetch_wait', 'data_hold', 'data_admission_hold', 'icache_queue_blocked', 'dcache_fill_blocked', 'dcache_read_miss', 'dcache_write_miss', 'dcache_refill', 'dcache_writeback', 'mem_backpressure', 'mem_read_service', 'mem_write_pending')


def observe(counts, bits):
    assert 0 <= bits < 1 << len(EVENTS), ('unknown event bits', bits)
    for bit, name in enumerate(EVENTS):
        counts[name] += (bits >> bit) & 1


def delta(start, end):
    return {name: end[name]-start[name] for name in EVENTS}


def validate_counts(counts, cycles):
    assert set(counts) == set(EVENTS), 'missing/extra event counters'
    assert all(type(v) is int and 0 <= v <= cycles for v in counts.values()), 'event count bound'
