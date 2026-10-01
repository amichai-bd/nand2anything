"""Compare validated CPU-profile runs at identical work and memory conditions.

Each run's architectural/CSR scoreboard remains authoritative for data values.
This comparator checks workload identity, instruction/address sequence parity
and measured deltas; it is not a replacement for either run's scoreboard.
"""

import argparse
import json
from pathlib import Path


def sequence(rows):
    """Keep architecturally meaningful fields; CSR-derived values may differ."""
    result = []
    previous_cycle = -1
    for order, row in enumerate(rows):
        assert row['order'] == order, ('retirement order', order, row)
        assert row['cycle'] > previous_cycle, ('duplicate/nonmonotonic cycle', row)
        previous_cycle = row['cycle']
        item = [row['pc'], row['instruction'], row['rf_write']]
        if row['rf_write']:
            item.append(row['rd'])
        item.append(row['memory_valid'])
        if row['memory_valid']:
            item += [row['memory_write'], row['address']]
        result.append(item)
    assert result, 'empty retirement trace'
    return result


def compare(reference, candidate, reference_trace, candidate_trace):
    """Reject changed work before reporting cost; negative deltas mean fewer cycles."""
    identity = ('source_sha256', 'binary_sha256', 'compiler', 'repetitions',
                'environment', 'seed', 'max_cycles')
    for key in identity:
        assert reference['metadata'][key] == candidate['metadata'][key], ('changed condition', key)
    left, right = sequence(reference_trace), sequence(candidate_trace)
    assert len(left) == len(right), ('retirement length', len(left), len(right))
    for order, (old, new) in enumerate(zip(left, right)):
        assert old == new, ('instruction/address divergence', order, old, new)
    assert len(reference['results']) == len(candidate['results']) == 28
    rows = []
    for old, new in zip(reference['results'], candidate['results']):
        for key in ('kernel', 'n', 'checksum', 'kernel_retired'):
            assert old[key] == new[key], ('changed work/output', key, old, new)
        for run in (old, new):
            assert run['instret_observed'] == run['instret_expected'], run
            assert run['cycles'] > 0 and run['instret_expected'] > 0, run
        rows.append(dict(kernel=new['kernel'], n=new['n'],
                         baseline_cycles=old['cycles'], candidate_cycles=new['cycles'],
                         cycle_delta=new['cycles']-old['cycles'],
                         baseline_instret=old['instret_observed'],
                         candidate_instret=new['instret_observed'],
                         baseline_ipc=old['instret_observed']/old['cycles'],
                         candidate_ipc=new['instret_observed']/new['cycles']))
    return dict(environment=reference['metadata']['environment'],
                binary_sha256=reference['metadata']['binary_sha256'],
                retirement_records=len(left), results=rows,
                limitation='Instruction/address parity only here; each run must separately pass its architectural and CSR timing oracle.')


def load_trace(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('reference', type=Path, help='reference CPU-profile test directory')
    parser.add_argument('candidate', type=Path, help='candidate CPU-profile test directory')
    args = parser.parse_args()
    print(json.dumps(compare(
        json.loads((args.reference/'cpu-profile.json').read_text()),
        json.loads((args.candidate/'cpu-profile.json').read_text()),
        load_trace(args.reference/'cpu-profile-retirement.jsonl'),
        load_trace(args.candidate/'cpu-profile-retirement.jsonl')), indent=2))


if __name__ == '__main__':
    main()
