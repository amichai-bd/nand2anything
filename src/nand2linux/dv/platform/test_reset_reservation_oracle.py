"""Reset-edge, destination, SC and fresh-owner adversaries; no HDL."""
import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from .reset_reservation_program import BASE,DATA,images
from .reset_reservation_oracle import check_boundary,check_records
from . import test_reset_reservation as observer

def check_registry_sources(sources, cache_sources):
    own = 'src/nand2linux/dv/platform/n2l_reset_reservation_lint.v'
    halt = 'src/nand2linux/dv/platform/n2l_halt_lint.v'
    jtag = 'src/nand2linux/dv/input/n2l_jtag_soc_lint.v'
    assert [p for p in sources if p.endswith('_lint.v')] == [own, jtag]
    assert [p for p in cache_sources if p.endswith('_lint.v')] == [halt, jtag]
    assert sources[0] == own and cache_sources[0] == halt
    # Replace only the target-specific control, retaining the shared JTAG control
    # and every source in order. Stripping all *_lint.v loses that contract.
    assert sources[1:] == cache_sources[1:]
    assert sources[sources.index(jtag) - 1] == 'src/common/rtl/n2a_jtag_keyboard.sv'


def positive():
    pair,n=images();out=[]
    for words,count in zip(pair,(3,8)):
        rows=[]
        for i in range(count):
            w=words[i]
            rows.append((10+i,dict(pc=BASE+4*i,instruction=w,trap=0,csr_valid=0,
                rf_write_en=0,rf_rd=(w>>7)&31,rf_data=0,
                mem_valid=0,mem_write=0,mem_addr=0,mem_wdata=0,mem_byte_en=0)))
        out.append(rows)
    out[0][-1][1].update(rf_write_en=1,rf_data=7,mem_valid=1,mem_addr=DATA,mem_byte_en=15)
    for index,value in ((3,9),(4,7),(5,0),(6,27)):
        out[1][index][1].update(rf_write_en=1,rf_data=value)
    for index in (4,6):out[1][index][1].update(mem_valid=1,mem_addr=DATA,mem_byte_en=15)
    out[1][5][1].update(mem_valid=1,mem_write=1,mem_addr=DATA,mem_wdata=27,mem_byte_en=15)
    return out

class Oracle(unittest.TestCase):
    def test_positive_and_nonzero_failure(self):
        a,b=positive();self.assertEqual(check_records(a,b)['stores'],1)
        b[3][1]['rf_data']=0xffffffff;check_records(a,b)
    def test_no_reservation_absent_reset_or_stale_epoch(self):
        before=dict(reservation=1,rst=0,rst_func=0,count=3,tail=123)
        edge=dict(reservation=0,rst=1,rst_func=1,count=0,tail=0)
        release=dict(reservation=0,rst=0,rst_func=0,count=0,tail=0)
        check_boundary(before,[edge,edge],release)
        for key,value in [('reservation',0),('count',2),('rst',1),('rst_func',1)]:
            with self.assertRaises(AssertionError):check_boundary(dict(before,**{key:value}),[edge,edge],release)
        for key,value in [('rst',0),('rst_func',0),('reservation',1),('count',1),('tail',123)]:
            with self.assertRaises(AssertionError):check_boundary(before,[dict(edge,**{key:value}),edge],release)
        for key,value in [('reservation',1),('count',1),('tail',123),('rst_func',1)]:
            with self.assertRaises(AssertionError):check_boundary(before,[edge,edge],dict(release,**{key:value}))
        with self.assertRaises(AssertionError):check_boundary(before,[edge],release)
    def test_register_destination_stale_payload_and_sc_mutants(self):
        a,b=positive()
        for epoch,records in enumerate((a,b)):
            for index,(_,r) in enumerate(records):
                if not r['rf_write_en']:continue
                x,y=copy.deepcopy((a,b));(x,y)[epoch][index][1]['rf_rd']=0
                with self.assertRaises(AssertionError):check_records(x,y)
        for index,field,value in [(3,'rf_data',0),(3,'mem_valid',1),(4,'rf_data',27),
                                 (5,'rf_data',1),(5,'mem_wdata',28),(6,'rf_data',7),
                                 (0,'mem_valid',1),(0,'csr_valid',1),(0,'trap',1)]:
            x,y=copy.deepcopy((a,b));y[index][1][field]=value
            with self.assertRaises(AssertionError):check_records(x,y)
        with self.assertRaises(AssertionError):check_records(a,b+b[-1:])
        with self.assertRaises(AssertionError):check_records(a,b[1:])
    def test_prefix_encodings_no_other_clear_and_exact_old_closure(self):
        pair,n=images()
        self.assertEqual(pair[0][2],0x1004252f)  # lr.w a0,(s0)
        self.assertEqual([w&127 for w in pair[1][:3]],[0x37,0x13,0x13])
        self.assertEqual(pair[1][3],0x185425af)  # sc.w a1,t0,(s0)
        root=Path(__file__).resolve().parents[4]
        for p,digest in {
            'src/nand2linux/dv/platform/linux_driver.py':'3852771a0cc635aa3e16860b5a1f0f7f998076cc2b85130ea80a9c21ac42af0b',
            'src/nand2linux/dv/platform/n2l_halt_fixture.sv': 'c4f5d2e72b68e47734008abf1e075b31424476266fdea7a4b0d93515b3d4c059',
            'src/nand2linux/rtl/ls/n2l_atomic.sv': 'f8c94213d5765596a822474254419965bdd3cd98b1dda3a3722c3396e19041b4',
        }.items():self.assertEqual(hashlib.sha256((root/p).read_bytes()).hexdigest(),digest)
        targets=json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']
        target=targets['n2l_reset_reservation']
        check_registry_sources(target['sources'], targets['n2l_g2_cache_events']['sources'])
        self.assertEqual((target['top'],target['clock_hz'],target['max_cycles'],target['timeout_seconds'],target['default_seed']),('n2l_halt_fixture',25000000,53000,120,85))

    def test_registry_rejects_control_and_closure_drift(self):
        root=Path(__file__).resolve().parents[4]
        targets=json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']
        sources=targets['n2l_reset_reservation']['sources']
        cache=targets['n2l_g2_cache_events']['sources']
        for original, other, baseline in ((sources,cache,False),(cache,sources,True)):
            for index in range(len(original)):
                bad=original[:index]+original[index+1:]
                args=(other,bad) if baseline else (bad,other)
                with self.subTest(baseline=baseline,removed=original[index]),self.assertRaises(AssertionError):
                    check_registry_sources(*args)
            for bad in (original+[original[0]],original+['foreign_lint.v'],
                        original[:1]+list(reversed(original[1:]))):
                args=(other,bad) if baseline else (bad,other)
                with self.assertRaises(AssertionError):check_registry_sources(*args)

class Sampling(unittest.IsolatedAsyncioTestCase):
    async def test_actual_retirement_coroutine_samples_preedge_not_new_offer(self):
        expected=positive()[0]
        dut=SimpleNamespace(clk=0,retire_count=SimpleNamespace(value=0),retire_valid=SimpleNamespace(value=0))
        state=dict(index=-1,record=None)
        async def falling(*a):
            state['index']+=1;state['record']=copy.deepcopy(expected[state['index']][1])
            dut.retire_valid.value=1
        async def rising(*a):
            dut.retire_count.value+=1
            state['record']=dict(state['record'],pc=0xdeadbeef,rf_data=999)
        async def noop(*a,**kw):pass
        with patch.object(observer,'FallingEdge',falling),patch.object(observer,'RisingEdge',rising),patch.object(observer,'ReadOnly',noop),patch.object(observer,'Timer',noop),patch.object(observer,'retire',lambda d:copy.deepcopy(state['record'])):
            cycles,records=await observer.run_image(dut,expected[-1][1]['pc'])
        self.assertEqual(cycles,3)
        self.assertEqual([r for _,r in records],[r for _,r in expected])
    async def test_actual_retirement_coroutine_rejects_missing_commit(self):
        expected=positive()[0][0][1]
        dut=SimpleNamespace(clk=0,retire_count=SimpleNamespace(value=0),retire_valid=SimpleNamespace(value=1))
        async def noop(*a,**kw):pass
        with patch.object(observer,'FallingEdge',noop),patch.object(observer,'RisingEdge',noop),patch.object(observer,'ReadOnly',noop),patch.object(observer,'Timer',noop),patch.object(observer,'retire',lambda d:expected):
            with self.assertRaises(AssertionError):await observer.run_image(dut,expected['pc'])

if __name__=='__main__':unittest.main()
