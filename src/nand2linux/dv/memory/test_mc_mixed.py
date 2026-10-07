"""Sustained MC classes against a bounded, periodically unavailable backend."""
import json
import os
from pathlib import Path

import cocotb
from cocotb.triggers import Timer

from .test_mc_queues import contents


@cocotb.test()
async def mixed_classes(d):
    owners = ('fill', 'data', 'fetch')
    sent = dict.fromkeys((*owners, 'write'), 0)
    returned = dict.fromkeys(owners, 0)
    expected, pending, posted = {}, {}, {}
    # Demand-first contract: store fills and I prefetches (demand 0) are
    # background, auxiliary reads are demand; writes drain from two buffered
    # entries until empty; no class waits past the starvation guard
    # (MC_AGE_LIMIT 64) plus a few operations and a backend pause
    since = dict.fromkeys((*owners, 'write'), None)
    maxima = dict.fromkeys((*owners, 'write'), 0)
    active = None
    write_run = 0
    max_write_run = 0
    operations = []
    trace = []
    for name in ('clk', 'fetch_line_req', 'data_line_req', 'fill_line_req',
                 'fetch_req_id', 'fill_req_id', 'fill_req_demand', 'fill_promote_valid',
                 'fetch_req_demand', 'fetch_promote_valid', 'fetch_promote_line',
                 'fill_promote_line', 'wr_req_Q103H', 'wr_line_req', 'quiesce',
                 'sdram_req_ready', 'sdram_resp_valid', 'sdram_resp_data', 'sdram_refresh_count'):
        getattr(d, name).value = 0
    d.rst.value = 1
    d.sdram_idle.value = 1
    d.sdram_initialized.value = 1
    previous_wr_ready = False
    try:
        for cycle in range(900):
            d.clk.value = 0
            d.rst.value = cycle < 2
            offered = []
            for index, owner in enumerate(owners):
                getattr(d, owner+'_line_req').value = 0
                free = next((i for i in range(1 if owner == 'data' else 8)
                             if (owner, i) not in expected), None)
                if cycle >= 2 and sent[owner] < 20 and free is not None:
                    line = 0x8002000 + index*0x100 + sent[owner]
                    offered.append((owner, free, line))
                    getattr(d, owner+'_line_req').value = (1 << 28) | line
                    if owner != 'data':
                        getattr(d, owner+'_req_id').value = free
            # Posts respect the documented two-cycle write credit conservatively.
            write_line = None
            d.wr_line_req.value = 0
            if cycle >= 2 and sent['write'] < 24 and previous_wr_ready:
                write_line = 0x8003000 + sent['write']
                d.wr_line_req.value = (1 << 156) | (write_line << 128) | contents(write_line)
            due = active is not None and cycle == active['due']
            # Eight-cycle initial stall fills queues. Recurring bounded pauses
            # emulate backend unavailability, not SDRAM pin-level refresh proof.
            available = cycle >= 14 and cycle % 29 >= 5
            d.sdram_req_ready.value = available and active is None
            d.sdram_idle.value = active is None or (due and active['write'])
            d.sdram_resp_valid.value = due and not active['write'] if active else 0
            d.sdram_resp_data.value = contents(active['line']) if active and due and not active['write'] else 0
            await Timer(20, unit='ns')
            row = dict(cycle=cycle, offered=offered, write_line=write_line,
                       backend_valid=int(d.sdram_req_valid.value), ready=int(d.sdram_req_ready.value))
            trace.append(row)
            if cycle >= 2:
                # Pending excludes the active operation. Count opportunities
                # only for classes already waiting before this edge's posts.
                eligible = {o: any(v == o for v in pending.values()) for o in owners}
                eligible['write'] = bool(posted)
                for owner, ident, line in offered:
                    if int(getattr(d, owner+'_req_ready').value):
                        expected[owner, ident] = line
                        pending[line] = owner
                        sent[owner] += 1
                if write_line is not None:
                    assert write_line not in posted
                    posted[write_line] = contents(write_line)
                    sent['write'] += 1
                for owner in owners:
                    if int(getattr(d, owner+'_late').value):
                        ident = int(getattr(d, owner+'_late_id').value) if owner != 'data' else 0
                        key = owner, ident
                        assert key in expected, ('unexpected response', key, trace[-8:])
                        line = expected.pop(key)
                        assert int(getattr(d, owner+'_late_line').value) == contents(line), (key, line)
                        if owner == 'fill':
                            assert int(d.fill_late_addr.value) == line
                        returned[owner] += 1
                if due:
                    active = None
                if row['backend_valid'] and row['ready']:
                    line = (int(d.sdram_req_address.value)+0x80000000) >> 4
                    write = bool(int(d.sdram_req_write.value))
                    if write:
                        assert line in posted, ('unexpected write', hex(line))
                        assert int(d.sdram_req_mask.value) == 0xFFFF
                        assert int(d.sdram_req_data.value) == posted.pop(line)
                        served = 'write'
                    else:
                        assert line in pending, ('unexpected read', hex(line))
                        served = pending.pop(line)
                    write_run = write_run+1 if write else 0
                    if any(eligible[o] for o in owners):
                        max_write_run = max(max_write_run, write_run)
                    since[served] = None
                    operations.append((cycle, served, line))
                    active = dict(due=cycle+(5 if write else 3), line=line, write=write)
                for owner in since:
                    if not eligible[owner]:
                        since[owner] = None
                    elif since[owner] is None:
                        since[owner] = cycle
                    else:
                        maxima[owner] = max(maxima[owner], cycle - since[owner])
                        assert cycle - since[owner] < 64 + 48, ('class starved', owner, since, operations[-12:])
                previous_wr_ready = bool(int(d.wr_ready.value))
            d.clk.value = 1
            await Timer(20, unit='ns')
            if cycle > 14 and sent == dict(fill=20, data=20, fetch=20, write=24) and not expected and not posted and active is None and int(d.drained.value):
                break
        else:
            raise AssertionError(('mixed traffic timeout', sent, returned, pending, posted, trace[-12:]))
        assert returned == dict(fill=20, data=20, fetch=20)
        assert len(operations) == 84
        assert max_write_run >= 2, 'did not cover a write drain'
        d._log.info('MC_MIXED_CLASSES PASS cycles=%d grants=%d max_wait=%s', len(trace), len(operations), maxima)
    finally:
        (Path(os.environ['COCOTB_RESULTS_RELATIVE_TO'])/'mc-mixed.json').write_text(
            json.dumps(dict(trace=trace, operations=operations, sent=sent, returned=returned, maxima=maxima), indent=2)+'\n')
