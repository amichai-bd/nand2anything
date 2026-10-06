"""Synthetic report adversaries; these fixtures are not RTL performance results."""
import copy
import hashlib
import unittest

from src.nand2linux.dv.platform.machine_model import Machine
from src.nand2linux.dv.platform.test_canonical_baremetal_model import raw
from .store_miss_program import BASE, DEST, KINDS, build, image, PROFILE_SOURCES
from .store_miss_events import EVENTS
from .store_miss_compare import compare, validate, IDENTITY


def synthetic(step=2):
    report = dict(clock_hz=25000000,seed=175,max_cycles=200000,cache_set_bits=8,
                  line_bytes=16,ways=4,environment='synthetic checker fixture',profile_sha256={p:'a'*64 for p in PROFILE_SOURCES},results=[])
    cycle = 0
    for kind in KINDS:
        p = build(kind,4)
        model = Machine(p['words'],base=BASE,size=0x10000)
        for address,value in p['initial'].items():
            model.memory[address//4] = value
        records = []
        start = end = None
        while model.pc != p['stop']:
            event = model.step()
            cycle += step
            records.append(dict(raw(event),cycle=cycle))
            if event.pc == p['roi_start']-4:
                start = cycle
            if p['roi_start'] <= event.pc < p['roi_end']:
                end = cycle
        duration = end-start
        report['results'].append(dict(kernel=kind,lines=4,binary_sha256=p['binary_sha256'],
            image_sha256=hashlib.sha256(image(p).encode()).hexdigest(),
            architectural=records,roi_start_cycle=start,roi_end_cycle=end,drained_cycle=end+7,
            cycles=duration,retired=p['roi_instructions'],ipc=p['roi_instructions']/duration,
            drain_tail_cycles=7,through_drain_cycles=duration+7,roi_reads=1,through_drain_reads=2,
            roi_writes=0,through_drain_writes=0,
            roi_events=dict.fromkeys(EVENTS,1),through_drain_events=dict.fromkeys(EVENTS,2),
            readback=[[a,p['expected'][a]] for a in range(DEST,DEST+64,4)]))
        cycle += 8
    report['cycles'] = cycle
    return report


class CompareTests(unittest.TestCase):
    def test_reports_regressions_without_selection(self):
        result = compare(synthetic(2),synthetic(3))
        self.assertEqual([r['kernel'] for r in result],list(KINDS))
        for r in result:
            self.assertAlmostEqual(r['cycle_change_pct'],50)
            self.assertAlmostEqual(r['ipc_gain_pct'],-100/3)

    def test_rejects_changed_conditions(self):
        for key in IDENTITY:
            b,c = synthetic(),synthetic()
            c[key] = 'changed'
            with self.subTest(key=key),self.assertRaises(AssertionError):
                compare(b,c)

    def test_rejects_invalid_reports(self):
        mutations = {
            'missing event': lambda r:r['results'][0]['roi_events'].pop(EVENTS[0]),
            'excess event': lambda r:r['results'][0]['roi_events'].__setitem__(EVENTS[0],1000000),
            'fractional event': lambda r:r['results'][0]['roi_events'].__setitem__(EVENTS[0],0.5),
            'disappearing event': lambda r:r['results'][0]['through_drain_events'].__setitem__(EVENTS[0],0),
            'missing timing source': lambda r:r['profile_sha256'].pop(PROFILE_SOURCES[0]),
            'invalid timing hash': lambda r:r['profile_sha256'].__setitem__(PROFILE_SOURCES[0],'invalid'),
            'missing kernel': lambda r:r['results'].pop(),
            'duplicate kernel': lambda r:r['results'].__setitem__(1,r['results'][0]),
            'missing instruction': lambda r:r['results'][0]['architectural'].pop(1),
            'duplicate instruction': lambda r:r['results'][0]['architectural'].insert(1,r['results'][0]['architectural'][0]),
            'wrong instruction': lambda r:r['results'][0]['architectural'][0].__setitem__('instruction',0),
            'wrong register': lambda r:r['results'][0]['architectural'][0].__setitem__('rf_data',1),
            'wrong readback': lambda r:r['results'][0]['readback'][0].__setitem__(1,123),
        }
        for field in ('binary_sha256','image_sha256','retired','cycles','roi_start_cycle','roi_end_cycle',
                      'drain_tail_cycles','through_drain_cycles','ipc'):
            mutations[field] = lambda r,k=field:r['results'][0].__setitem__(k,0)
        mutations['negative traffic'] = lambda r:r['results'][0].__setitem__('roi_reads',-1)
        mutations['traffic disappeared'] = lambda r:r['results'][0].__setitem__('through_drain_reads',0)
        for name,change in mutations.items():
            report = copy.deepcopy(synthetic())
            change(report)
            with self.subTest(name=name),self.assertRaises(AssertionError):
                validate(report)


if __name__ == '__main__':
    unittest.main()
