"""Offline timing report from one session's events.jsonl; no device, no session state.

Records are the ordered host observations written after the live validators accepted
each occurrence (input-enqueued/sent/acked, file-request-sent/event-received/
receipt-sent). Every claim below is computed only from exactly paired records; a
missing, duplicated, unmatched or non-monotonic record rejects the claim with a
reason instead of producing a number. Latencies are host-side end-to-end.
"""
import argparse
import bisect
import json
import math
from pathlib import Path

INPUT_KINDS = ('input-enqueued', 'input-sent', 'input-acked')
FILE_KINDS = ('file-request-sent', 'file-event-received', 'file-receipt-sent')
DISCARD_KINDS = ('live-exit-unsent', 'child-exit-unsent', 'fault', 'live-lease-expired')
MIN_PROBES = 20      # fixed-size probes needed on each side of the A3 comparison
MIN_BYTES = 64       # byte-weighted samples (bytes) needed on each side of the A3 comparison
A3_LIMIT_MS = 100.0  # issue #108 A3: under-transfer p95 may exceed the same-session outside-transfer p95 by at most this
OPS = ('BEGIN', 'PATH', 'COMMIT', 'CHUNK', 'SEAL', 'MODE', 'PUBLISH', 'RETARGET', 'NEXT', 'CLOSE', 'CANCEL')
STREAMED = {'CHUNK', 'PATH', 'RETARGET'}  # data fragments: sequence/offset contiguous with payload bytes
FIXED_BYTES = {'BEGIN': 56, 'MODE': 4, 'COMMIT': 0, 'SEAL': 0, 'PUBLISH': 0, 'NEXT': 0, 'CLOSE': 0, 'CANCEL': 0}
EXPECTED_STATE = {'PATH': 1, 'CHUNK': 2, 'SEAL': 3, 'MODE': 3, 'PUBLISH': 7, 'CLOSE': 7, 'CANCEL': 8}  # OK-event states per the UI contract


class Rejected(Exception):
    pass


class Partial(Exception):
    """A claim interrupted by a recorded fault: reported, never counted as success."""


# Field schema per timing record kind: name -> ('time' | 'count' | 'id' | 'text' | 'ids').
SCHEMA = {
    'input-enqueued': dict(owner='text', enqueue='id', queue_offset='count', bytes='id', queue_after='id'),
    'input-sent': dict(owner='text', reservation='count', seq='id', bytes='id', queue_offset_start='count',
                       queue_offset_end='id', started='time', returned='time'),
    'input-acked': dict(owner='text', reservation='count', seq='id'),
    'file-request-sent': dict(owner='text', job='id', request='id', op='op', sequence='count', offset='count', bytes='count',
                              started='time', returned='time'),
    'file-event-received': dict(owner='text', job='id', request='id', generation='id', op='op', outcome='outcome',
                                state='state', bytes='count', count='int', offset='count'),
    'file-receipt-sent': dict(owner='text', job='id', request='id', generation='id', acked_generations='ids',
                              started='time', returned='time'),
}


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def validate(row):
    """Reject anything that is not a well-formed record; corrupted logs never yield success."""
    if type(row) is not dict or type(row.get('kind')) is not str or not finite(row.get('t')) or row['t'] < 0:
        raise Rejected('event without kind or finite non-negative t')
    schema = SCHEMA.get(row['kind'])
    if schema is None:
        return row
    for name, shape in schema.items():
        if name not in row:
            raise Rejected(f'{row["kind"]} without {name}')
        value = row[name]
        if shape == 'time' and not (finite(value) and 0 <= value <= row['t']):
            raise Rejected(f'{row["kind"]}.{name} is not a finite time at or before t')
        if shape == 'count' and not (type(value) is int and value >= 0):
            raise Rejected(f'{row["kind"]}.{name} is not a non-negative integer')
        if shape == 'id' and not (type(value) is int and value >= 1):
            raise Rejected(f'{row["kind"]}.{name} is not a positive integer')
        if shape == 'text' and not (type(value) is str and value):
            raise Rejected(f'{row["kind"]}.{name} is not text')
        if shape == 'ids' and not (type(value) is list and value and all(type(x) is int and x >= 1 for x in value)
                                    and value == sorted(set(value))):
            raise Rejected(f'{row["kind"]}.{name} is not an ascending non-empty list of positive integers')
        if shape == 'op' and value not in OPS:
            raise Rejected(f'{row["kind"]}.{name} is not a file operation name')
        if shape == 'outcome' and value not in (1, 2, 3):
            raise Rejected(f'{row["kind"]}.{name} is not an outcome')
        if shape == 'state' and not (type(value) is int and 0 <= value <= 10):
            raise Rejected(f'{row["kind"]}.{name} is not a file state')
        if shape == 'int' and type(value) is not int:
            raise Rejected(f'{row["kind"]}.{name} is not an integer')
    if row['kind'] == 'input-enqueued' and not row['bytes'] <= row['queue_after'] <= 4096:
        raise Rejected('input-enqueued queue_after outside its bytes..4096 mailbox bound')
    if row['kind'] in ('input-enqueued', 'input-sent') and row['bytes'] > (4096 if row['kind'] == 'input-enqueued' else 32):
        raise Rejected(f'{row["kind"]} bytes exceed the record bound')
    if row['kind'] == 'file-receipt-sent' and row['acked_generations'][-1] != row['generation']:
        raise Rejected('file-receipt-sent generation is not the newest receipted generation')
    if row['kind'] == 'file-event-received' and row['outcome'] == 1:
        if row['op'] != 'NEXT' and (row['count'] != 0 or row['bytes'] not in (0, 32)):
            raise Rejected('non-NEXT event with data count or payload other than a 32-byte digest')
        if row['op'] == 'NEXT' and row['state'] == 7 and (row['count'] != 0 or row['bytes'] != 32):
            raise Rejected('NEXT terminal event without a 32-byte digest')
        if row['op'] == 'NEXT' and row['state'] == 5 and not (1 <= row['bytes'] <= 128 and row['count'] == row['bytes']):
            raise Rejected('NEXT data event bytes/count inconsistent')
    return row


def _constant(name):
    raise Rejected(f'non-finite JSON constant {name}')


def load(path):
    rows = []
    for line in Path(path).read_bytes().splitlines():
        if not line.strip():
            continue
        try:
            row = json.loads(line, parse_constant=_constant)
        except ValueError as exc:
            raise Rejected('malformed events.jsonl line') from exc
        rows.append(validate(row))
    return rows


def percentile(samples, fraction):
    """Weighted nearest-rank percentile over (value, weight) pairs; None when empty."""
    total = sum(weight for _, weight in samples)
    if total <= 0:
        return None
    target = fraction*total
    seen = 0
    for value, weight in sorted(samples):
        seen += weight
        if seen >= target:
            return value
    return sorted(samples)[-1][0]


def summary(samples):
    if not samples:
        return None
    return dict(count=sum(w for _, w in samples), p50=percentile(samples, .5),
                p95=percentile(samples, .95), max=max(v for v, _ in samples))


def transfer_windows(rows, owner):
    """[first request-sent, last receipt-sent] per file job of this owner."""
    windows = {}
    for row in rows:
        if row.get('owner') != owner:
            continue
        if row['kind'] == 'file-request-sent':
            windows.setdefault(row['job'], [row['t'], None])
        elif row['kind'] == 'file-receipt-sent' and row['job'] in windows:
            windows[row['job']][1] = row['t']
    return [(a, b) for a, b in windows.values() if b is not None]


def input_report(rows, owner):
    enqueued = sorted((r for r in rows if r['kind'] == 'input-enqueued' and r.get('owner') == owner), key=lambda r: r['queue_offset'])
    sent = sorted((r for r in rows if r['kind'] == 'input-sent' and r.get('owner') == owner), key=lambda r: r['queue_offset_start'])
    acked = {}
    for r in rows:
        if r['kind'] == 'input-acked' and r.get('owner') == owner:
            key = (r['reservation'], r['seq'])
            if key in acked:
                raise Rejected(f'duplicate input-acked {key}')
            acked[key] = r
    expected = 0
    for index, r in enumerate(enqueued, 1):
        if r['queue_offset'] != expected or r['bytes'] <= 0:
            raise Rejected('input-enqueued offsets do not tile')
        if r['enqueue'] != index:
            raise Rejected('input-enqueued counters are not consecutive')
        expected += r['bytes']
    enqueued_total = expected
    expected = 0
    for r in sent:
        if r['queue_offset_start'] != expected or r['queue_offset_end'] != expected+r['bytes'] or r['bytes'] <= 0:
            raise Rejected('input-sent offsets do not tile')
        if r['t'] < r['started'] or r['returned'] < r['started']:
            raise Rejected('input-sent times not monotonic')
        expected += r['bytes']
    sent_total = expected
    if sent_total > enqueued_total:
        raise Rejected('more bytes sent than enqueued')
    discarded = sum(r.get('bytes', 0) for r in rows if r['kind'] in ('live-exit-unsent', 'child-exit-unsent') and r.get('owner', owner) == owner)
    faults = [r for r in rows if r['kind'] in ('fault', 'live-lease-expired')]
    unsent_after_fault = max(0, enqueued_total-sent_total-discarded)
    if unsent_after_fault and not faults:
        raise Rejected(f'{unsent_after_fault} enqueued bytes neither sent nor explicitly discarded')
    windows = transfer_windows(rows, owner)

    def overlaps_transfer(begin, end):
        """True when the enqueue->ack interval touches any transfer window (straddling counts)."""
        return any(begin <= stop and end >= start for start, stop in windows)

    weighted, probes = [], []
    weighted_transfer, probes_transfer = [], []
    weighted_outside, probes_outside = [], []
    unacked_sent = 0
    for record in sent:
        ack = acked.get((record['reservation'], record['seq']))
        if ack is None:
            unacked_sent += record['bytes']
            continue
        if ack['t'] < record['t']:
            raise Rejected(f'input-acked before input-sent for seq {record["seq"]}')
        # every enqueue overlapping this record contributes its bytes as samples
        for enq in enqueued:
            lo = max(enq['queue_offset'], record['queue_offset_start'])
            hi = min(enq['queue_offset']+enq['bytes'], record['queue_offset_end'])
            if lo >= hi:
                continue
            if record['t'] < enq['t']:
                raise Rejected('input-sent precedes its enqueue')
            latency = ack['t']-enq['t']
            under = overlaps_transfer(enq['t'], ack['t'])
            weighted.append((latency, hi-lo))
            (weighted_transfer if under else weighted_outside).append((latency, hi-lo))
            if enq['bytes'] == 1 and record['bytes'] == 1:
                probes.append((latency, 1))
                (probes_transfer if under else probes_outside).append((latency, 1))
    if unacked_sent and not faults:
        raise Rejected(f'{unacked_sent} sent input bytes without INPUT_ACK and no fault record')
    orphan = [key for key in acked if key not in {(r['reservation'], r['seq']) for r in sent}]
    if orphan:
        raise Rejected(f'input-acked without matching input-sent: {sorted(orphan)}')
    # A recorded fault explains, but never excuses, bytes without a terminal record: the
    # claim is partial (neither ok nor rejected) and the unsettled byte counts are reported.
    status = 'partial' if (unsent_after_fault or unacked_sent) else 'ok'
    def probe_summary_of(samples):
        return summary(samples) if len(samples) >= MIN_PROBES else {'status': 'insufficient probes', 'count': len(samples)}

    def byte_summary_of(samples):
        total = sum(w for _, w in samples)
        return summary(samples) if total >= MIN_BYTES else {'status': 'insufficient bytes', 'count': total}

    def comparison(under_summary, outside_summary):
        """A3: under-transfer p95 minus same-session outside-transfer p95, only with sufficient samples on both sides."""
        if 'p95' not in (under_summary or {}) or 'p95' not in (outside_summary or {}):
            return dict(status='insufficient', under_transfer_minus_outside_p95_ms=None, within_100ms=None)
        delta = (under_summary['p95']-outside_summary['p95'])*1000.0
        return dict(status='ok', under_transfer_minus_outside_p95_ms=delta, within_100ms=delta <= A3_LIMIT_MS)

    byte_weighted = dict(overall=summary(weighted), under_transfer=byte_summary_of(weighted_transfer),
                         outside_transfer=byte_summary_of(weighted_outside))
    fixed_size_probe = dict(overall=probe_summary_of(probes), under_transfer=probe_summary_of(probes_transfer),
                            outside_transfer=probe_summary_of(probes_outside))
    a3 = dict(byte_weighted=comparison(byte_weighted['under_transfer'], byte_weighted['outside_transfer']),
              fixed_size_probe=comparison(fixed_size_probe['under_transfer'], fixed_size_probe['outside_transfer']),
              limit_ms=A3_LIMIT_MS, minimum_probes=MIN_PROBES, minimum_bytes=MIN_BYTES,
              definition='under: the enqueue->ack interval overlaps any transfer window (first file request sent to last '
                         'receipt sent of a job; straddling counts as under); outside: the whole interval lies outside every window')
    return dict(status=status, enqueued_bytes=enqueued_total, sent_bytes=sent_total, discarded_bytes=discarded,
                unsent_after_fault=unsent_after_fault, unacked_after_fault=unacked_sent,
                records=dict(enqueued=len(enqueued), sent=len(sent), acked=len(acked)),
                byte_weighted=byte_weighted, fixed_size_probe=fixed_size_probe, a3=a3,
                definition='latency = t(input-acked of the record carrying the byte) - t(input-enqueued of the byte); '
                           'byte-weighted: every byte one sample; probe: single-byte enqueues carried alone; '
                           'host-side end-to-end (UI enqueue to INPUT_ACK receipt), cannot separate guest-internal latency')


def file_report(rows, owner):
    jobs = {}
    for r in rows:
        if r.get('owner') != owner or r['kind'] not in FILE_KINDS:
            continue
        job = jobs.setdefault(r['job'], dict(requests={}, events={}, receipts=[]))
        if r['kind'] == 'file-request-sent':
            if r['request'] in job['requests']:
                raise Rejected(f'duplicate file-request-sent {r["job"]}/{r["request"]}')
            job['requests'][r['request']] = r
        elif r['kind'] == 'file-event-received':
            if r['request'] not in job['requests']:
                raise Rejected(f'file-event-received without request {r["job"]}/{r["request"]}')
            if r['generation'] in job['events']:
                raise Rejected(f'duplicate generation {r["generation"]} in job {r["job"]}')
            if r['t'] < job['requests'][r['request']]['t']:
                raise Rejected('file event before its request')
            job['events'][r['generation']] = r
        else:
            for generation in r['acked_generations']:
                if generation not in job['events']:
                    raise Rejected(f'receipt for unseen generation {generation} in job {r["job"]}')
                if r['t'] < job['events'][generation]['t']:
                    raise Rejected('receipt before its event')
            if job['events'][r['generation']]['request'] != r['request']:
                raise Rejected(f'receipt names request {r["request"]} but generation {r["generation"]} belongs to another request')
            job['receipts'].append(r)
    faults = [r for r in rows if r['kind'] in ('fault', 'live-lease-expired')]
    for job_id, job in jobs.items():
        cursor, sequence = {}, {}
        for request_id in sorted(job['requests']):
            q = job['requests'][request_id]
            if q['op'] in FIXED_BYTES and q['bytes'] != FIXED_BYTES[q['op']]:
                raise Rejected(f'job {job_id} {q["op"]} request carries {q["bytes"]} payload bytes')
            if q['op'] in STREAMED and not 1 <= q['bytes'] <= 128:
                raise Rejected(f'job {job_id} {q["op"]} fragment outside 1..128 bytes')
            if q['op'] in STREAMED or q['op'] == 'NEXT':
                if q['op'] != 'NEXT' and q['offset'] != cursor.get(q['op'], 0):
                    raise Rejected(f'job {job_id} {q["op"]} fragments are not contiguous')
                if q['op'] in ('CHUNK', 'NEXT') and q['sequence'] != sequence.get(q['op'], 0):
                    raise Rejected(f'job {job_id} {q["op"]} sequence is not consecutive')
                cursor[q['op']] = cursor.get(q['op'], 0)+q['bytes'] if q['op'] != 'NEXT' else 0
                sequence[q['op']] = sequence.get(q['op'], 0)+1
            elif q['sequence'] or q['offset']:
                raise Rejected(f'job {job_id} {q["op"]} carries fragment fields')
        for e in job['events'].values():
            q = job['requests'][e['request']]
            if e['op'] != q['op']:
                raise Rejected(f'job {job_id} event operation differs from its request')
            if e['outcome'] == 1:
                expected_offset = q['offset']+q['bytes'] if q['op'] in STREAMED else q['offset']
                if e['offset'] != expected_offset:
                    raise Rejected(f'job {job_id} {q["op"]} event offset {e["offset"]} does not match its request')
                expected_state = EXPECTED_STATE.get(q['op'])
                if expected_state is not None and e['state'] != expected_state:
                    raise Rejected(f'job {job_id} {q["op"]} OK event in state {e["state"]}')
            if e['outcome'] == 1 and q['op'] == 'NEXT' and e['state'] == 5 and e['count'] != e['bytes']:
                raise Rejected(f'job {job_id} NEXT event count differs from its payload bytes')
    out = {}
    for job_id, job in sorted(jobs.items()):
        receipted = {g for r in job['receipts'] for g in r['acked_generations']}
        receipt_time = {g: r['t'] for r in job['receipts'] for g in r['acked_generations']}
        events = list(job['events'].values())
        requests = job['requests']
        ops = sorted({r['op'] for r in requests.values()})
        record = dict(operations=ops, requests=len(requests), events=len(events), receipts=len(job['receipts']))
        begin = min(r['t'] for r in requests.values())
        terminal = [e for e in events if e['state'] in (7, 8) and e['generation'] in receipt_time]
        if terminal:
            record['whole_job'] = dict(status='ok', seconds=max(receipt_time[e['generation']] for e in terminal)-begin, terminal_state=terminal[-1]['state'])
        elif faults:
            record['whole_job'] = dict(status='partial', reason='no receipted terminal event; job interrupted by a recorded fault')
        else:
            record['whole_job'] = dict(status='rejected', reason='no receipted terminal event')
        try:
            if any(e['outcome'] == 3 for e in events):
                raise Rejected('UNKNOWN outcome present; throughput not claimable')
            if any(e['outcome'] == 2 for e in events):
                raise Rejected('FAILED outcome present; throughput not claimable')
            if 'CANCEL' in ops:
                raise Rejected('job cancelled; throughput not claimable')
            unanswered = [q for q in requests if not any(e['request'] == q for e in events)]
            unreceipted = [e['generation'] for e in events if e['generation'] not in receipted]
            if (unanswered or unreceipted) and not faults:
                raise Rejected(f'unanswered requests {unanswered} / unreceipted generations {unreceipted} without fault evidence')
            if unanswered or unreceipted:
                raise Partial(f'job interrupted by a recorded fault; unanswered requests {unanswered} / unreceipted generations {unreceipted} not claimable')
            chunks = [q for q in requests.values() if q['op'] == 'CHUNK']
            nexts = [q for q in requests.values() if q['op'] == 'NEXT']
            if chunks:
                payload = sum(q['bytes'] for q in chunks)
                chunk_events = [e for e in events if e['op'] == 'CHUNK']
                span = max(receipt_time[e['generation']] for e in chunk_events)-min(q['t'] for q in chunks)
                record['operation_throughput'] = dict(direction='upload', payload_bytes=payload, seconds=span,
                                                      bytes_per_second=payload/span if span > 0 else None)
            elif nexts:
                data_events = [e for e in events if e['op'] == 'NEXT' and e['state'] == 5]
                terminal_next = [e for e in events if e['op'] == 'NEXT' and e['state'] == 7]
                if not terminal_next:
                    raise Rejected('download without receipted terminal digest event')
                payload = sum(e['bytes'] for e in data_events)
                span = receipt_time[terminal_next[-1]['generation']]-min(q['t'] for q in nexts)
                record['operation_throughput'] = dict(direction='download', payload_bytes=payload, seconds=span,
                                                      bytes_per_second=payload/span if span > 0 else None)
            else:
                record['operation_throughput'] = dict(status='not applicable', reason='no CHUNK/NEXT operations')
        except Partial as exc:
            record['operation_throughput'] = dict(status='partial', reason=str(exc))
        except Rejected as exc:
            record['operation_throughput'] = dict(status='rejected', reason=str(exc))
        out[str(job_id)] = record
    return out


def analyze(rows):
    try:
        rows = [validate(r) for r in rows]
    except Rejected as exc:
        return dict(status='rejected', mandatory_rejections=[str(exc)], owners={})
    owners = sorted({r['owner'] for r in rows if r['kind'] in INPUT_KINDS+FILE_KINDS and 'owner' in r})
    report = dict(owners={}, mandatory_rejections=[])
    partial = False
    for owner in owners:
        entry = {}
        try:
            entry['input'] = input_report(rows, owner)
            partial = partial or entry['input']['status'] == 'partial'
        except Rejected as exc:
            entry['input'] = dict(status='rejected', reason=str(exc))
            report['mandatory_rejections'].append(f'{owner}: input: {exc}')
        except Exception as exc:  # a log that breaks the analyzer is corrupt evidence, never success
            entry['input'] = dict(status='rejected', reason=f'analyzer error {type(exc).__name__}: {exc}')
            report['mandatory_rejections'].append(f'{owner}: input: analyzer error {type(exc).__name__}: {exc}')
        try:
            entry['files'] = file_report(rows, owner)
            for job_id, job in entry['files'].items():
                for claim in ('whole_job', 'operation_throughput'):
                    if job[claim].get('status') == 'rejected':
                        report['mandatory_rejections'].append(f'{owner}: files: job {job_id} {claim}: {job[claim]["reason"]}')
                    elif job[claim].get('status') == 'partial':
                        partial = True
        except Rejected as exc:
            entry['files'] = dict(status='rejected', reason=str(exc))
            report['mandatory_rejections'].append(f'{owner}: files: {exc}')
        except Exception as exc:
            entry['files'] = dict(status='rejected', reason=f'analyzer error {type(exc).__name__}: {exc}')
            report['mandatory_rejections'].append(f'{owner}: files: analyzer error {type(exc).__name__}: {exc}')
        report['owners'][owner] = entry
    report['status'] = 'rejected' if report['mandatory_rejections'] else ('partial' if partial else 'ok')
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--session', required=True, type=Path, help='session directory containing events.jsonl')
    parser.add_argument('--out', required=True, type=Path, help='fresh output directory for report.json')
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=False)
    try:
        report = analyze(load(args.session/'events.jsonl'))
    except Exception as exc:  # never a traceback: any failure is a rejected report with nonzero exit
        report = dict(status='rejected', mandatory_rejections=[f'{type(exc).__name__}: {exc}'], owners={})
    (args.out/'report.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(dict(status=report['status'], rejections=report['mandatory_rejections'])))
    return 0 if report['status'] in ('ok', 'partial') else 1


if __name__ == '__main__':
    raise SystemExit(main())
