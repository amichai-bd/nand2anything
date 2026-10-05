"""Reject changed work or invalid observations before reporting cache IPC deltas."""
import argparse
import hashlib
import json
from pathlib import Path

from src.nand2linux.dv.platform.machine_model import Machine
from src.nand2linux.dv.platform.canonical_baremetal import check_record
from .store_miss_program import BASE, DEST, KINDS, build, image, PROFILE_SOURCES

from .store_miss_events import EVENTS, validate_counts

IDENTITY = ('clock_hz','seed','max_cycles','cache_set_bits','line_bytes','ways','environment','profile_sha256')


def validate(report):
    assert set(report['profile_sha256']) == set(PROFILE_SOURCES), 'timing source closure'
    for digest in report['profile_sha256'].values():
        assert isinstance(digest,str) and len(digest) == 64 and all(c in '0123456789abcdef' for c in digest), 'timing source hash'
    rows = report['results']
    assert [r['kernel'] for r in rows] == list(KINDS), 'missing/duplicate/reordered kernels'
    assert report['clock_hz'] == 25000000 and report['line_bytes'] == 16 and report['ways'] == 4
    assert 0 < report['cycles'] < report['max_cycles'], 'run cycle bound'
    for r in rows:
        p = build(r['kernel'],r['lines'])
        assert r['binary_sha256'] == p['binary_sha256'], ('changed binary',r['kernel'])
        assert r['image_sha256'] == hashlib.sha256(image(p).encode()).hexdigest(), ('changed image',r['kernel'])
        model = Machine(p['words'],base=BASE,size=0x10000)
        for address,value in p['initial'].items():
            model.memory[address//4] = value
        previous = -1
        count = 0
        start = end = None
        for raw in r['architectural']:
            assert model.pc != p['stop'], ('extra retirement',r['kernel'])
            assert previous < raw['cycle'] < report['cycles'], ('retirement cycle',raw)
            previous = raw['cycle']
            check_record(raw,model.step())
            if raw['pc'] == p['roi_start']-4:
                start = raw['cycle']
            if p['roi_start'] <= raw['pc'] < p['roi_end']:
                count += 1
                end = raw['cycle']
        assert model.pc == p['stop'], ('incomplete program',r['kernel'])
        assert count == r['retired'] == p['roi_instructions'], ('retired count',r['kernel'])
        assert start == r['roi_start_cycle'] and end == r['roi_end_cycle'], 'ROI boundary'
        assert r['cycles'] == end-start > 0, 'ROI duration'
        assert r['drain_tail_cycles'] == r['drained_cycle']-end >= 0, 'drain duration'
        assert r['through_drain_cycles'] == r['cycles']+r['drain_tail_cycles'], 'total duration'
        assert r['drained_cycle'] < report['cycles'], 'drain outside run'
        assert abs(r['ipc']-count/r['cycles']) < 1e-12, 'IPC arithmetic'
        assert r['readback'] == [[a,p['expected'][a]] for a in range(DEST,DEST+16*p['lines'],4)], 'readback bytes/order'
        validate_counts(r['roi_events'],r['cycles'])
        validate_counts(r['through_drain_events'],r['through_drain_cycles'])
        assert all(r['roi_events'][k] <= r['through_drain_events'][k] for k in EVENTS), 'event count disappeared'
        for name in ('reads','writes'):
            assert 0 <= r['roi_'+name] <= r['through_drain_'+name], ('traffic count',name)
    return rows


def compare(base, candidate):
    for key in IDENTITY:
        assert base[key] == candidate[key], ('changed condition',key)
    left,right = validate(base),validate(candidate)
    output = []
    for old,new in zip(left,right):
        for key in ('kernel','lines','binary_sha256','image_sha256','retired','readback'):
            assert old[key] == new[key], ('changed work',key)
        output.append(dict(kernel=new['kernel'],baseline_cycles=old['cycles'],candidate_cycles=new['cycles'],
            cycle_change_pct=100*(new['cycles']/old['cycles']-1),
            baseline_ipc=old['ipc'],candidate_ipc=new['ipc'],ipc_gain_pct=100*(new['ipc']/old['ipc']-1),
            baseline_through_drain=old['through_drain_cycles'],candidate_through_drain=new['through_drain_cycles'],
            baseline_roi_events=old['roi_events'],candidate_roi_events=new['roi_events'],
            baseline_through_drain_events=old['through_drain_events'],
            candidate_through_drain_events=new['through_drain_events'],
            baseline_roi_reads=old['roi_reads'],candidate_roi_reads=new['roi_reads'],
            baseline_roi_writes=old['roi_writes'],candidate_roi_writes=new['roi_writes']))
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline',type=Path)
    parser.add_argument('candidate',type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(json.loads(args.baseline.read_text()),json.loads(args.candidate.read_text())),indent=2))
