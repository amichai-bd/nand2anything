#!/usr/bin/env python3
"""Reader and offline analyses for the n2l perf per-request trace (events.bin).

Schema: wiki/src/nand2linux/perf/HAS.md "Trace record schema". Each record is
16 little-endian bytes: cycle (low 32 bits), {type, phase, 4'b0, id[15:0]},
address, aux. This module decodes records into named fields, rebuilds memory-
controller request lifetimes (enqueue, grant, ACT, column, first/last data,
precharge, response) with owner class and fetch demand/prefetch, derives SDRAM
row reuse per bank, fence.i and redirect summaries, and replays a window's
I-cache hit rate and MC fetch latency histogram for comparison with the same
run's counters.

Usage: n2l_perf_trace.py <job directory with events.bin and perf_counters.txt>
"""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
import struct
import sys

# Record type codes (n2l_perf_pkg::t_event order; append only)
EVENT_TYPES = ('none', 'ibuf_miss', 'ic_hit', 'ic_miss', 'ic_refill', 'pf_issue', 'pf_use', 'pf_evict_unused',
               'tlb_miss', 'walk_start', 'walk_end', 'dc_miss', 'tq_alloc', 'tq_free', 'mc_enq', 'mc_grant',
               'mc_done', 'sdram_cmd', 'cpu_resume', 'phase', 'fetch_redirect', 'ic_promote', 'fence_i',
               'tlb_ref', 'tlb_fill', 'tlb_flush')
RECORD_BYTES = 16
OWNERS = {1: 'fetch', 2: 'data', 3: 'fill'}
SDRAM_COMMANDS = {0: 'mrs', 1: 'ref', 2: 'pre', 3: 'act', 4: 'write', 5: 'read', 6: 'bst', 7: 'nop'}
REDIRECT_CAUSES = ('debug', 'branch', 'trap', 'refetch', 'predict')


def decode(data):
    """events.bin bytes -> list of record dicts with per-type named fields."""
    records = []
    for offset in range(0, len(data) - len(data) % RECORD_BYTES, RECORD_BYTES):
        cycle, packed, address, aux = struct.unpack_from('<IIII', data, offset)
        code = packed >> 24
        ident = packed & 0xFFFF
        record = {'cycle': cycle, 'type': EVENT_TYPES[code] if code < len(EVENT_TYPES) else code,
                  'phase': (packed >> 20) & 15, 'id': ident, 'address': address, 'aux': aux}
        kind = record['type']
        if kind == 'mc_enq':
            record['owner'] = OWNERS.get(ident >> 8)
            record['req'] = ident & 7
            if record['owner'] == 'fetch':
                record['demand'] = bool(aux >> 31)
                record['speculative'] = bool((aux >> 30) & 1)
        elif kind == 'mc_grant':
            picks = [name for bit, name in ((9, 'write'), (8, 'fill'), (7, 'data'), (6, 'fetch'))
                     if (ident >> bit) & 1]
            record['owner'] = picks[0] if picks else None
            record['req'] = ident & 7
        elif kind == 'mc_done':
            record['owner'] = OWNERS.get((ident >> 8) & 3)
            record['req'] = ident & 7
        elif kind == 'sdram_cmd':
            record['command'] = SDRAM_COMMANDS[(ident >> 8) & 7]
            record['bank'] = ident & 3
            record['row'] = address & 0x1FFF
        elif kind == 'fetch_redirect':
            record['causes'] = [name for bit, name in enumerate(REDIRECT_CAUSES) if (ident >> bit) & 1]
        records.append(record)
    return records


def read(path):
    return decode(Path(path).read_bytes())


def lifetimes(records, read_capture=1, burst_beats=8):
    """Memory-controller request lifetimes in arrival order.

    The controller serves one operation at a time, so the SDRAM commands between
    a grant and the next grant belong to that grant. Within one cycle the
    monitor writes the grant before the pin command, so a command in the grant's
    own cycle (a write's PRECHARGE when the next operation is captured in that
    PRECHARGE cycle) belongs to the operation being closed, never to the new
    one; when the closed operation predates the stream, it is listed as an
    `unattributed` edge command. Reads: first data =
    column + read_capture, last data = first + burst_beats - 1; writes carry their data from
    the column command on. A request enqueued before the stream opened has
    `pre_window` set and no enqueue; a response with an in-window enqueue and no
    grant is a write-buffer forward.
    """
    pending = defaultdict(list)            # (owner, req) -> open requests
    active = closing = None
    done = []
    for record in records:
        kind = record['type']
        if kind == 'mc_enq' and record['owner']:
            entry = {'owner': record['owner'], 'req': record['req'], 'line': record['address'],
                     'enqueue': record['cycle']}
            if record['owner'] == 'fetch':
                entry['demand'] = record['demand']
                entry['speculative'] = record['speculative']
            pending[(record['owner'], record['req'])].append(entry)
        elif kind == 'mc_grant' and record['owner']:
            key = (record['owner'], record['req'])
            if record['owner'] == 'write':
                # A posted write has no response record; it is listed at its grant
                entry = {'owner': 'write', 'line': record['address']}
                done.append(entry)
            elif pending[key]:
                entry = pending[key][0]
            else:
                entry = {'owner': record['owner'], 'req': record['req'], 'line': record['address'],
                         'enqueue': None, 'pre_window': True}
                pending[key].append(entry)
            entry['grant'] = record['cycle']
            closing, active = active, entry
        elif kind == 'sdram_cmd' and active is not None:
            target = active
            if record['cycle'] == active['grant']:
                target = closing
                if target is None:
                    done.append({'owner': 'unattributed', 'command': record['command'],
                                 'cycle': record['cycle'], 'bank': record['bank']})
                    continue
            command = record['command']
            if command == 'act':
                target.setdefault('act', record['cycle'])
                target.setdefault('bank', record['bank'])
                target.setdefault('row', record['row'])
            elif command in ('read', 'write'):
                target.setdefault('column', record['cycle'])
                first = record['cycle'] + (read_capture if command == 'read' else 0)
                target.setdefault('first_data', first)
                target.setdefault('last_data', first + burst_beats - 1)
            elif command == 'pre':
                target.setdefault('precharge', record['cycle'])
        elif kind == 'mc_done' and record['owner']:
            key = (record['owner'], record['req'])
            if pending[key]:
                entry = pending[key].pop(0)
            else:
                entry = {'owner': record['owner'], 'req': record['req'], 'line': record['address'],
                         'enqueue': None, 'pre_window': True}
            entry['done'] = record['cycle']
            if 'grant' not in entry and not entry.get('pre_window'):
                entry['forwarded'] = True
            if entry is active:
                active = None
            if entry is closing:
                closing = None
            done.append(entry)
    return done


def row_reuse(records):
    """Per bank: ACT reuse distance (ACTs to that bank since the same row was
    last activated there), and whether the row is the bank's previous ACT with
    no REFRESH in between (an open-row hit under an open-page policy)."""
    history = defaultdict(list)            # bank -> rows activated, in order
    last_row = {}
    refreshed = set()
    distance = defaultdict(Counter)
    same_row = Counter()
    same_row_no_refresh = Counter()
    first_touch = Counter()
    for record in records:
        if record['type'] != 'sdram_cmd':
            continue
        if record['command'] == 'ref':
            refreshed.update(range(4))
        elif record['command'] == 'act':
            bank, row = record['bank'], record['row']
            rows = history[bank]
            if row in rows:
                back = len(rows) - 1 - rows[::-1].index(row)
                distance[bank][len(rows) - 1 - back] += 1
            else:
                first_touch[bank] += 1
            if last_row.get(bank) == row:
                same_row[bank] += 1
                if bank not in refreshed:
                    same_row_no_refresh[bank] += 1
            rows.append(row)
            last_row[bank] = row
            refreshed.discard(bank)
    return {'distance': {bank: dict(sorted(c.items())) for bank, c in sorted(distance.items())},
            'same_row': dict(same_row), 'same_row_no_refresh': dict(same_row_no_refresh),
            'first_touch': dict(first_touch)}


def fences(records):
    """fence.i spans: cycles to the next retirement, D-cache lines evicted and
    I-cache invalidations in between."""
    spans = []
    start = None
    for record in records:
        if record['type'] != 'fence_i':
            continue
        if record['id'] == 0:
            start = record
        elif start is not None:
            spans.append({'start': start['cycle'], 'cycles': record['cycle'] - start['cycle'],
                          'lines_cleaned': record['address'] - start['address'],
                          'invalidations': record['aux'] - start['aux']})
            start = None
    return spans


def redirects(records):
    counts = Counter()
    for record in records:
        if record['type'] == 'fetch_redirect':
            counts['+'.join(record['causes']) or 'none'] += 1
    return dict(counts)


def replay(records):
    """Window I-cache hit rate and MC fetch latency histogram (enqueue to
    response) from the trace. Requests enqueued before the stream opened or
    still open when it closed are reported, not guessed."""
    hits = sum(r['type'] == 'ic_hit' for r in records)
    misses = sum(r['type'] == 'ic_miss' for r in records)
    histogram = Counter()
    open_fetch = defaultdict(list)
    unmatched = 0
    demand = Counter()
    for record in records:
        if record['type'] == 'mc_enq' and record['owner'] == 'fetch':
            open_fetch[record['req']].append(record['cycle'])
            demand['demand' if record['demand'] else 'prefetch'] += 1
        elif record['type'] == 'mc_done' and record['owner'] == 'fetch':
            if open_fetch[record['req']]:
                histogram[record['cycle'] - open_fetch[record['req']].pop(0)] += 1
            else:
                unmatched += 1
    return {'ic_hits': hits, 'ic_misses': misses,
            'ic_hit_rate': hits / (hits + misses) if hits + misses else None,
            'fetch_latency': dict(sorted(histogram.items())), 'fetch_enqueue': dict(demand),
            'responses_without_enqueue': unmatched,
            'open_at_close': sum(len(v) for v in open_fetch.values())}


def compare_counters(result, raw):
    """Compare a replay with the same job's counters (n2l_perf_report.Raw): the
    I-cache demand hit/miss events against ic.demand_hit/ic.demand_miss (exact)
    and the fetch latency histogram bin by bin, allowing the requests that cross
    the window edges. A stream capped by --trace-limit (dropped records) covers
    only part of the window and is reported as truncated, never compared."""
    written, dropped = raw.streams.get('events', (None, 0))
    if dropped:
        return {'truncated': True, 'records_written': written, 'records_dropped': dropped,
                'exact': False, 'within_edges': False, 'ic_exact': False}
    phases = raw.phases()
    ic_hits = sum(raw.counters['ic.demand_hit'].values())
    ic_misses = sum(raw.counters['ic.demand_miss'].values())
    lat = defaultdict(int)
    for phase in phases:
        for value, count in raw.hist['mc.latency.fetch'][phase].items():
            lat[int(value)] += count
    edge = result['responses_without_enqueue']
    diff = sum(abs(lat.get(k, 0) - result['fetch_latency'].get(k, 0))
               for k in set(lat) | set(result['fetch_latency']))
    return {'truncated': False, 'ic_hits_counters': ic_hits, 'ic_misses_counters': ic_misses,
            'ic_exact': (ic_hits, ic_misses) == (result['ic_hits'], result['ic_misses']),
            'latency_samples_counters': sum(lat.values()),
            'latency_samples_trace': sum(result['fetch_latency'].values()),
            'latency_bin_difference': diff, 'edge_requests': edge, 'exact': diff == 0,
            'within_edges': diff <= edge}


def find_job_files(job):
    """A job directory holds events.bin and perf_counters.txt directly or in test/."""
    for base in (job, job / 'test'):
        if (base / 'events.bin').exists():
            return base / 'events.bin', base / 'perf_counters.txt'
    raise SystemExit(f'no events.bin under {job}')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('job', help='job directory holding events.bin (and perf_counters.txt)')
    parser.add_argument('--read-capture', type=int, default=1)
    parser.add_argument('--burst-beats', type=int, choices=(4, 8),
                        help='override recorded SDRAM_BURST_BEATS when no run identity is available')
    args = parser.parse_args(argv)
    events, counters = find_job_files(Path(args.job))
    records = read(events)
    result = replay(records)
    burst_beats = args.burst_beats
    if burst_beats is None:
        job = Path(args.job).resolve()
        for parent in (job, *list(job.parents)[:3]):
            run_path = parent / 'run.json'
            if run_path.is_file():
                burst_beats = json.loads(run_path.read_text()).get('identity', {}).get(
                    'sdram_timing', {}).get('SDRAM_BURST_BEATS')
                break
    if burst_beats not in (4, 8):
        parser.error('a recorded BL4/BL8 identity or --burst-beats is required')
    spans = lifetimes(records, args.read_capture, burst_beats)
    owners = Counter(s['owner'] for s in spans)
    print(f"records {len(records)}  requests {dict(owners)}  forwarded {sum('forwarded' in s for s in spans)}")
    print(f"ic hit rate {result['ic_hit_rate']}  fetch enqueues {result['fetch_enqueue']}")
    print(f"redirects {redirects(records)}  fences {len(fences(records))}")
    reuse = row_reuse(records)
    print(f"same row {reuse['same_row']}  same row, no refresh {reuse['same_row_no_refresh']}")
    if counters.exists():
        sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
        from src.nand2linux.tools import n2l_perf_report as report
        check = compare_counters(result, report.parse_counters(counters.read_text()))
        print(f"fetch latency vs counters: {check}")
        return 0 if check['within_edges'] and check['ic_exact'] else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
