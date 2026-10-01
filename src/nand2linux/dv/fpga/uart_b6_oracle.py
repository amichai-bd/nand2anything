"""Simulation-only 8N1 framing contract; no UART private-state oracle."""
PERIOD_NS = 40
BIT_CLOCKS = 6
FRAME_NS = 10 * BIT_CLOCKS * PERIOD_NS


def bits(value):
    assert 0 <= value <= 255
    return [0] + [(value >> bit) & 1 for bit in range(8)] + [1]


def check_received(sent, received, bit_clocks=6):
    assert bit_clocks in (5, 6), 'only explicitly scoped stress periods'
    frame_ns = 10 * bit_clocks * PERIOD_NS
    assert len(sent) == len(received) == 512, (len(sent), len(received))
    for index, (wire, event) in enumerate(zip(sent, received)):
        assert wire['value'] == index % 256
        assert wire['phase_ns'] == (0 if index < 256 else 20)
        assert wire['end_ns'] - wire['start_ns'] == frame_ns
        if index % 256:
            assert wire['start_ns'] == sent[index-1]['end_ns'], 'not contiguous'
        assert event['value'] == wire['value'], (index, event, wire)
        # A byte cannot complete before the stop bit. Allow the documented
        # registered synchronizer/output latency, not arbitrary delayed data.
        assert wire['start_ns'] + 9 * bit_clocks * PERIOD_NS <= event['time_ns']
        assert event['time_ns'] <= wire['end_ns'] + 2 * PERIOD_NS
        if index:
            assert event['time_ns'] > received[index-1]['time_ns']
