#!/usr/bin/env python3
"""Validate and aggregate #354 read-only probe bounds against native Fast.

Requires every original Fast job, exact native counters/signatures, exact
charged FE sub-tag counts and a zero-mismatch four-line baseline replay.
Output numbers are frozen-timing opportunity bounds, not RTL results.
"""
import argparse
import ast
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from src.nand2linux.tools.perf_models.fetch_buffer import evaluate, read_records, prefetch_lookup_lines, retired_opcodes

CONFIGS = {
    'base': {}, 'depth8': {'depth': 8}, 'depth16': {'depth': 16},
    'b': {'depth': 8, 'ahead': True}, 'c': {'target': True},
    'c0': {'target': True, 'target_register': 0},
    'bc': {'depth': 8, 'ahead': True, 'target': True},
    'b16': {'depth': 16, 'ahead': True},
    'b16c': {'depth': 16, 'ahead': True, 'target': True},
    'd': {'wide': True},
    'd_all': {'wide': True, 'pair_prefetch': True},
    'b16d': {'depth': 16, 'ahead': True, 'wide': True},
    'cd': {'target': True, 'wide': True},
    'b16cd': {'depth': 16, 'ahead': True, 'target': True, 'wide': True},
    'c_quad_oracle': {'target': True, 'target_preview': True},
    'b16_quad_oracle': {'depth': 16, 'ahead': True, 'target': True, 'target_preview': True},
}
PHASE_NAMES = {1: 'linux_early', 2: 'mm_init', 3: 'kernel_setup',
               4: 'kernel_init', 5: 'initramfs', 6: 'user_init', 7: 'shell'}
SUB_NAMES = {
    6: ['issue', 'full_spec', 'full_demand', 'cache_not_ready', 'tq',
        'no_need', 'invalidate', 'other'],
    3: ['q2_demand', 'q2_prefetch', 'q3_miss_demand', 'q3_miss_prefetch',
        'q3_other', 'lookup_other'],
}


def native_facts(path):
    # Optional stream counts differ; all other native counters and all three
    # architectural, timed-retire and SDRAM signatures must match exactly.
    return {line for line in path.read_text().splitlines()
            if not line.startswith('T ')}


def expected_charges(path):
    expected = Counter()
    for line in path.read_text().splitlines():
        fields = line.split()
        if (len(fields) == 4 and fields[0] == 'C'
                and fields[1].startswith(('fe.admit.', 'fe.l1.'))
                and int(fields[2]) not in (0, 15)):
            cls = 6 if fields[1].startswith('fe.admit.') else 3
            sub = SUB_NAMES[cls].index(fields[1].split('.')[-1])
            expected[int(fields[2]), cls, sub] += int(fields[3])
    return expected


def weighted_cpi(summary, cycles):
    phases = summary['weighted_total']['phases']
    weights = summary['phase_weights']
    return sum(weights[p] * cycles(n) / summary['phases'][p]['instret']
               for n, p in PHASE_NAMES.items() if p in phases) / sum(
                   weights[p] for p in phases)


def aggregate(baseline_root, probe_root):
    summary = json.loads((baseline_root / 'summary.json').read_text())
    probe = json.loads((probe_root / 'summary.json').read_text())
    for label, data in [('baseline', summary), ('probe', probe)]:
        if not data['run']['passed'] or not data['consistency']['pass']:
            raise ValueError(f'{label} did not pass')
    if summary['identity']['git_sha'] != probe['identity']['git_sha']:
        raise ValueError('different measured commits')
    baseline_jobs = {p.name for p in (baseline_root / 'jobs').iterdir()}
    probe_jobs = {p.name for p in (probe_root / 'jobs').iterdir()}
    if not baseline_jobs or baseline_jobs != probe_jobs:
        raise ValueError('incomplete probe jobs')
    counts = {name: Counter() for name in CONFIGS}
    causes, measured, calibration = Counter(), Counter(), []
    for path in sorted((probe_root / 'jobs').glob('*/test')):
        baseline = baseline_root / 'jobs' / path.parent.name / 'test/perf_counters.txt'
        if native_facts(baseline) != native_facts(path / 'perf_counters.txt'):
            raise ValueError(f'counter/signature perturbation: {path.parent.name}')
        rows = read_records(path / 'fetch354.bin')
        pf_lines = prefetch_lookup_lines(baseline.parent / 'events.bin')
        opcodes = retired_opcodes(baseline.parent / 'retire.bin')
        for line in baseline.read_text().splitlines():
            if line.startswith('T events ') and int(line.split()[3]):
                raise ValueError(f'truncated native event stream: {path.parent.name}')
        results = {name: evaluate(rows, prefetch_lines=pf_lines, opcodes=opcodes, **cfg)
                   for name, cfg in CONFIGS.items()}
        base = results['base']
        if base['saved'] or base['charged'].get('buffer_mismatches', 0):
            raise ValueError(f'baseline buffer replay mismatch: {path.parent.name}')
        actual = Counter({ast.literal_eval(k): v for k, v in base['charged'].items()
                          if k.startswith('(')})
        if actual != expected_charges(baseline):
            raise ValueError(f'charged origin mismatch: {path.parent.name}')
        measured.update(actual)
        causes.update({ast.literal_eval(k): v for k, v in base['causes'].items()})
        for name, result in results.items():
            counts[name].update({ast.literal_eval(k): v
                                 for k, v in result['saved'].items()})
        calibration.append({
            'job': path.parent.name, 'nonperturbing': True, 'origins_match': True,
            'buffer_comparisons': base['charged'].get('buffer_comparisons', 0),
            'buffer_mismatches': 0,
            'adjacent_issues': base['charged'].get('adjacent_issues', 0),
            'issues': base['charged'].get('issues', 0),
        })
        print('PASS', path.parent.name, flush=True)
    cpi = summary['weighted_total']['cpi']
    phases = summary['weighted_total']['phases']
    report = {
        'schema': 'n2l-fetch-study/1', 'measured': summary['identity']['git_sha'],
        'ipc': summary['weighted_total']['ipc'], 'cpi': cpi,
        'baseline_wall_s': summary['run']['host_wall_seconds'],
        'probe_wall_s': probe['run']['host_wall_seconds'],
        'coverage': phases, 'calibration': calibration,
        'cause_cpi': {}, 'options': {}, 'per_phase': {}, 'class_cpi': {},
    }
    for cls in (6, 3):
        report['class_cpi'][str(cls)] = weighted_cpi(summary, lambda n: sum(
            v for (p, c, sub), v in measured.items() if p == n and c == cls))
        for context in ('sequential', 'transfer_or_refetch'):
            report['cause_cpi'][f'{cls}:{context}'] = weighted_cpi(summary, lambda n: sum(
                v for (p, c, ctx, word), v in causes.items()
                if p == n and c == cls and ctx == context))
    for name, cycles in counts.items():
        delta = weighted_cpi(summary, lambda n: sum(
            v for (p, cls), v in cycles.items() if p == n))
        report['options'][name] = {
            'covered_cpi': delta,
            'ipc_upper_bound_percent': 100 * (cpi / (cpi - delta) - 1),
        }
        for n, phase in PHASE_NAMES.items():
            if phase in phases:
                report['per_phase'].setdefault(phase, {})[name] = sum(
                    v for (p, cls), v in cycles.items() if p == n
                ) / summary['phases'][phase]['instret']
    report['word_cpi'] = {
        str(word): weighted_cpi(summary, lambda n: sum(
            v for (p, cls, ctx, offset), v in causes.items() if p == n and offset == word))
        for word in range(4)
    }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--probe', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    report = aggregate(args.baseline, args.probe)
    args.out.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({k: v for k, v in report.items()
                      if k not in ('calibration', 'per_phase')}, indent=2))


if __name__ == '__main__':
    main()
