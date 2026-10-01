"""CSR preservation, counter boundaries and actual pre-edge sampler negatives."""
import ast
import asyncio
import copy
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import canonical_csr_vectors as m
from src.nand2doom.dv.core.rv32im_model import encode_i, encode_csr, load_immediate


def synthetic(case):
    oracle = m.Oracle(case['words'])
    rows = []
    # Independent scheduling only: every third cycle retires one instruction;
    # snapshots include null edges and cannot depend on a DUT observation.
    for index in range(len(case['words'])):
        instruction=case['words'][index]
        accept=(m.CODE+4*index,instruction,0) if instruction & 127 == 0x73 else None
        oracle.tick(oracle.epoch.edge,None,accept=accept)
        for _ in range(2):
            oracle.tick(oracle.epoch.edge,None)
        prediction = copy.deepcopy(oracle)
        prediction.epoch.sample(prediction.epoch.edge)
        raw, _ = prediction.retirement(prediction.pipeline[-1])
        rows.append((oracle.epoch.edge, raw))
        oracle.tick(oracle.epoch.edge, raw)
    return rows, oracle


class CsrVectors(unittest.TestCase):
    def test_retained_thirty_programs_are_word_identical(self):
        source = Path(__file__).with_name('test_machine_checkpoint.py').read_text()
        tree = ast.parse(source)
        old = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'machine_vectors')
        # Exact retained CSR sections, excluding separately owned M/trap/FENCE.
        selected = old.body[8:14] + old.body[24:28]
        fn = ast.AsyncFunctionDef(name='collect', args=ast.arguments(posonlyargs=[], args=[],
            kwonlyargs=[], kw_defaults=[], defaults=[]), body=selected, decorator_list=[])
        words = []
        async def collect(program, stop_pc=None):
            self.assertEqual(stop_pc, (len(program)-1)*4)
            words.append(program)
        env = dict(CSR=encode_csr, encode_i=encode_i, load_immediate=load_immediate,
                   terminated=lambda p: (p+[0x6f],len(p)*4), run=SimpleNamespace(run=collect))
        exec(compile(ast.fix_missing_locations(ast.Module(body=[fn], type_ignores=[])), '<retained>', 'exec'), env)
        asyncio.run(env['collect']())
        self.assertEqual(words, [c['words'] for c in m.cases()])
        self.assertEqual(len(words), 30)

    def test_counter_epoch_sampling_wrap_and_write_priority(self):
        e=m.CounterEpoch()
        snapshots=[]
        for cycle in range(3):snapshots.append(e.sample(cycle));e.commit(False)
        self.assertEqual(snapshots[0],(0,0))
        self.assertEqual(e.mcycle,3)
        # Low write keeps high and suppresses exactly its increment, not minstret.
        before_write=e.sample(3);e.commit(True,(0xb00,0xffffffff))
        self.assertEqual((e.mcycle,e.minstret),(0xffffffff,1))
        e.sample(4);e.commit(True)
        self.assertEqual((e.mcycle,e.minstret),(0x100000000,2))
        e.sample(5)
        self.assertEqual(before_write,(3,0))  # preserved snapshot, not current minus a lag
        e.commit(True,(0xb82,0xffffffff))
        self.assertEqual(e.minstret,0xffffffff00000002)
        e.sample(6);e.commit(True,(0xb02,0))
        self.assertEqual(e.minstret,0xffffffff00000000)
        with self.assertRaises(AssertionError):e.sample(6)
        with self.assertRaises(AssertionError):m.CounterEpoch().sample(1)

    def test_golden_csr_forms_alias_zero_and_warl(self):
        for case in m.cases():
            rows, oracle=synthetic(case)
            self.assertEqual(oracle.retired,len(case['words']))
            if case['name'].startswith('form'):
                form=int(case['name'][4]);operand=int(case['name'].split('operand')[1])
                selected=rows[3][1]
                self.assertEqual((selected['rf_rd'],selected['rf_data']),(2,0x55))
                self.assertEqual(selected['csr_write'],int(form in (1,5) or form<5 or operand!=0))
                value=operand if form in (1,5) else 0x55|operand if form in (2,6) else 0x55&~operand
                self.assertEqual(rows[4][1]['rf_data'],value)
                self.assertEqual(rows[5][1]['csr_write'],0)
            if case['name'].startswith('misa'):
                for _,row in rows:
                    if row['csr_valid']:
                        self.assertEqual(row['csr_rdata'],0x40141101)
                        if row['csr_write']:self.assertEqual(row['csr_wdata'],0x40141101)
            if case['name'].startswith('mpp'):
                mpp=int(case['name'][-1]);self.assertEqual(rows[-2][1]['rf_data'],(0 if mpp==2 else mpp)<<11)
            if case['name']=='counters-warl':
                status=[r for _,r in rows if r.get('csr_addr')==0x300 and r.get('csr_write')]
                self.assertEqual([r['csr_wdata'] for r in status],[0x807e79aa,0])
                mtvec=[r for _,r in rows if r.get('csr_addr')==0x305 and r.get('csr_write')]
                mepc=[r for _,r in rows if r.get('csr_addr')==0x341 and r.get('csr_write')]
                self.assertEqual([r['csr_wdata'] for r in mtvec],[0xfffffffd,0])
                self.assertEqual([r['csr_wdata'] for r in mepc],[0xfffffffc,0])
                # Nonzero source register containing zero remains a write.
                self.assertEqual(rows[-5][1]['csr_write'],1)
                self.assertEqual(rows[-3][1]['csr_write'],1)

    def test_full_trace_mutations_and_counter_timing_reject(self):
        case=next(c for c in m.cases() if c['name']=='counters-warl')
        rows,_=synthetic(case)
        def replay(trace):
            oracle=m.Oracle(case['words'])
            accepts={cycle-3:(m.CODE+4*i,case['words'][i],0)
                     for i,(cycle,_) in enumerate(trace) if case['words'][i] & 127 == 0x73}
            for cycle,raw in trace:
                while oracle.epoch.edge<cycle:
                    edge=oracle.epoch.edge
                    oracle.tick(edge,None,accept=accepts.get(edge))
                oracle.tick(cycle,raw,accept=accepts.get(cycle))
            return oracle
        replay(rows)
        for index,(_,raw) in enumerate(rows):
            for field in raw:
                bad=copy.deepcopy(rows);bad[index][1][field]^=1
                with self.subTest(index=index,field=field),self.assertRaises(AssertionError):replay(bad)
        bad=copy.deepcopy(rows)
        # One extra live clock changes a real mcycle sample, not just an output label.
        bad=[(cycle+1,raw) for cycle,raw in bad]
        with self.assertRaises(AssertionError):replay(bad)

    def test_accepted_snapshot_holds_and_identity_rejects(self):
        words=[encode_csr(0xb00,0,2,5),0x6f]
        o=m.Oracle(words)
        for _ in range(7):o.tick(o.epoch.edge,None)
        o.tick(7,None,accept=(m.CODE,words[0],0))
        o.tick(8,None)
        for _ in range(5):o.tick(o.epoch.edge,None,advance=False)
        o.tick(o.epoch.edge,None)
        predicted=copy.deepcopy(o)
        raw,_=predicted.retirement(predicted.pipeline[-1])
        self.assertEqual(raw['rf_data'],7)
        self.assertEqual(o.epoch.edge,15)  # wall lag8, but three pipeline transfers
        bad=copy.deepcopy(raw);bad['rf_data']=12  # wall clock minus3 is wrong
        with self.assertRaises(AssertionError):copy.deepcopy(o).tick(15,bad)
        with self.assertRaises(AssertionError):copy.deepcopy(o).tick(15,None)
        with self.assertRaises(AssertionError):copy.deepcopy(o).tick(15,raw,advance=False)
        o.tick(15,raw)
        self.assertEqual(o.epoch.mcycle,16)
        for kw in (dict(advance=False),dict(trap=True)):
            with self.assertRaises(AssertionError):m.Oracle(words).tick(0,None,accept=(m.CODE,words[0],0),**kw)
        with self.assertRaises(AssertionError):m.Oracle(words).tick(0,None,accept=(m.CODE,words[0],1))
        altered=m.Oracle(words)
        altered.tick(0,None,accept=(m.CODE,words[0],0))
        altered.tick(1,None);altered.tick(2,None)
        altered.pipeline[-1]['pc']+=4
        with self.assertRaises(AssertionError):altered.tick(3,raw)

    def test_actual_sampler_first_epoch_and_postedge_poison(self):
        from . import test_canonical_csr_vectors as t
        raw=dict(pc=m.CODE,instruction=0x13)
        tail=(m.CODE<<32)|0x13
        d=SimpleNamespace(clk=object(),**{k:SimpleNamespace(value=v) for k,v in dict(
            rst=0,rst_func=0,cycles=10,retire_count=0,retire_tail=0,
            retire_valid=1,halt=0,halted=0,csr_observe=1<<69).items()})
        async def pause(*a,**kw):pass
        async def rise(_):
            d.cycles.value+=1;d.retire_count.value=1;d.retire_tail.value=tail
            d.retire_valid.value=0
        with patch.object(t,'FallingEdge',pause),patch.object(t,'Timer',pause), \
             patch.object(t,'ReadOnly',pause),patch.object(t,'RisingEdge',rise),patch.object(t,'retire',lambda _:raw):
            sample=asyncio.run(t.edge(d))
            self.assertEqual((sample['raw'],sample['counts'],sample['cycle']),(raw,[0,1],10))
            with self.assertRaises(AssertionError):asyncio.run(t.edge(d,first=True))
        d.cycles.value=d.retire_count.value=d.retire_tail.value=0
        async def first_rise(_):d.cycles.value=1
        def forbidden(_):raise AssertionError('first sample must not skip to another falling edge')
        with patch.object(t,'FallingEdge',forbidden),patch.object(t,'Timer',pause), \
             patch.object(t,'ReadOnly',pause),patch.object(t,'RisingEdge',first_rise):
            self.assertEqual(asyncio.run(t.edge(d,first=True))['cycle'],0)

    def test_target_and_derived_budget(self):
        root=Path(__file__).resolve().parents[4]
        targets=json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']
        target=targets['n2l_canonical_csr_vectors']
        self.assertEqual(target['sources'],targets['n2l_canonical_baremetal']['sources'])
        self.assertEqual((target['clock_hz'],target['default_seed'],target['max_cycles'],target['timeout_seconds']),
                         (25000000,85,260480,120))
        self.assertEqual(m.MAX_CYCLES,sum(c['budget'] for c in m.cases()))


if __name__=='__main__':unittest.main()
