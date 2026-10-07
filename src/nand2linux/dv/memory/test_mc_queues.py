"""Multiple public MC read owners, backend stalls and immutable held choice."""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import Timer


def contents(line):
    return sum((((line << 4) + 4*i) ^ 0xABCDEF01) << (32*i) for i in range(4))


async def exercise_queues(d, sustained=False):
    trace, physical, responses = [], [], []
    expected = {}
    active = None
    running = False
    for name in ('clk', 'fetch_line_req', 'data_line_req', 'fill_line_req', 'fetch_req_id',
                 'fill_req_id', 'fill_req_demand', 'fill_promote_valid', 'fill_promote_line',
                 'fetch_req_demand', 'fetch_promote_valid', 'fetch_promote_line',
                 'wr_req_Q103H', 'wr_line_req', 'quiesce', 'sdram_req_ready', 'sdram_resp_valid',
                 'sdram_resp_data', 'sdram_refresh_count'):
        getattr(d, name).value = 0
    d.rst.value = 1
    d.sdram_idle.value = 1
    d.sdram_initialized.value = 1

    async def tick(request=None, promote=None):
        nonlocal active
        cycle = len(trace)
        d.clk.value = 0
        for owner in ('fill', 'fetch', 'data'):
            getattr(d, owner+'_line_req').value = 0
        if request:
            owner, ident, line = request
            getattr(d, owner+'_line_req').value = (1 << 28) | line
            if owner != 'data':
                getattr(d, owner+'_req_id').value = ident
        d.fill_promote_valid.value = promote is not None
        d.fill_promote_line.value = promote or 0
        due = active is not None and active[0] == cycle
        d.sdram_req_ready.value = running and active is None
        d.sdram_idle.value = active is None
        d.sdram_resp_valid.value = due
        d.sdram_resp_data.value = contents(active[1]) if due else 0
        await Timer(20, unit='ns')
        row = dict(cycle=cycle, request=request, promote=promote,
                   ready={o: int(getattr(d, o+'_req_ready').value) for o in ('fill', 'fetch', 'data')},
                   backend_valid=int(d.sdram_req_valid.value), backend_ready=int(d.sdram_req_ready.value),
                   backend_address=int(d.sdram_req_address.value),
                   quiesce=int(d.quiesce.value), drained=int(d.drained.value))
        trace.append(row)
        if not int(d.rst.value):
            # Observe drain before consuming this edge's reply: the final
            # registered response is still owned even after physical idle.
            if expected or active is not None:
                assert not row['drained'], ('premature drain', expected, active, trace[-8:])
            if request and row['ready'][request[0]]:
                key = request[:2]
                assert key not in expected, ('duplicate accepted owner', key, trace[-8:])
                expected[key] = request[2]
            for owner in ('fill', 'fetch', 'data'):
                if int(getattr(d, owner+'_late').value):
                    ident = int(getattr(d, owner+'_late_id').value) if owner != 'data' else 0
                    key = (owner, ident)
                    assert key in expected, ('unowned response', key, trace[-8:])
                    line = expected.pop(key)
                    assert int(getattr(d, owner+'_late_line').value) == contents(line), (key, hex(line), trace[-8:])
                    if owner == 'fill':
                        assert int(d.fill_late_addr.value) == line
                    responses.append((cycle, owner, ident, line))
            if due:
                active = None
            if row['backend_valid'] and row['backend_ready']:
                assert not int(d.sdram_req_write.value)
                line = (row['backend_address'] + 0x80000000) >> 4
                physical.append(line)
                active = (cycle+3, line)
        d.clk.value = 1
        await Timer(20, unit='ns')
        assert len(trace) < 256
        return row

    try:
        await tick()
        d.rst.value = 0
        await tick()
        base = 0x8001000
        for i in range(5):
            row = await tick(('fill', i, base+i))
            assert row['ready']['fill'], row
        for i in range(2):
            row = await tick(('fetch', i, base+0x100+i))
            assert row['ready']['fetch'], row
        await tick(('data', 0, base+0x200))
        row = await tick(('fill', 7, base+7), promote=base+4)
        assert not row['ready']['fill'], ('full D queue accepted overflow', row)
        for _ in range(3):
            row = await tick()
            assert row['backend_valid'] and row['backend_address'] == (base << 4)-0x80000000, (
                'held physical request changed after promotion', row)
        # Warm-reset quiesce must not cancel a previously presented request.
        # It does withhold selection of the other seven queued owners.
        d.quiesce.value = 1
        running = True
        await tick()  # accept retained fill 0, freeing its pending queue slot
        row = await tick(('fill', 5, base+5))
        assert row['ready']['fill'] and active is not None
        for _ in range(8):
            row = await tick()
            assert not row['backend_valid'] and not row['drained'], row
        assert physical == [base] and len(responses) == 1, (physical, responses)
        assert len(expected) == 8 and active is None, expected
        d.quiesce.value = 0
        extra = []
        for _ in range(180):
            request = None
            if sustained and len(extra) < 20:
                free = next((i for i in range(8) if ('fill', i) not in expected), None)
                if free is not None:
                    request = ('fill', free, base+0x300+len(extra))
            row = await tick(request)
            if request and row['ready']['fill']:
                extra.append(request[2])
            if sustained and len(physical) >= 9:
                # Exclude the request held before all classes became eligible.
                # Each other continuously waiting class must win within eight
                # completed opportunities, regardless of younger D traffic.
                for line in (base+0x100, base+0x200):
                    assert line in physical[:9], ('class service exceeded eight opportunities',
                                                  hex(line), physical, trace[-12:])
            if not expected and active is None and int(d.drained.value):
                break
        else:
            raise AssertionError(('MC queue progress', expected, trace[-12:]))
        wanted = extra + [base+i for i in range(6)] + [base+0x100, base+0x101, base+0x200]
        assert sorted(physical) == sorted(wanted), (physical, wanted)
        d_reads = [line for line in physical if base <= line < base+6]
        assert d_reads[:2] == [base, base+4], ('held D owner then promoted demand', physical)
        assert len(responses) == len(wanted)
        d._log.info('MC_QUEUED_OWNERS PASS cycles=%d reads=%d', len(trace), len(physical))
    finally:
        (Path(os.environ['COCOTB_RESULTS_RELATIVE_TO'])/'mc-queues.json').write_text(
            json.dumps(dict(trace=trace, physical=physical, responses=responses), indent=2)+'\n')


@cocotb.test()
async def queued_owners(d):
    await exercise_queues(d)


@cocotb.test()
async def bounded_read_classes(d):
    await exercise_queues(d, sustained=True)
