"""Host-only adversaries for epoch sampling and real-wire reset observation."""
import copy
import asyncio
import json
from pathlib import Path
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from .warm_rom_oracle import FIELDS, EpochWitness, WireReceiver
from .warm_rom_program import program, ENTRY, KEY, WARM, check_tx_store

WORD=0x00110117

def positive():
    rows=[]
    state=dict.fromkeys(FIELDS,0)
    state.update(platform_ready=1,dram_cke_o=1,phy_tx=1,console_bit_clks=108,
                 epoch_first_seen=1,epoch_first_pc=0x80000000,
                 epoch_first_instruction=WORD,epoch_retire_count=10)
    def edge(pre_changes=None,post_changes=None):
        nonlocal state
        pre=dict(state,**(pre_changes or {}));post=dict(pre,**(post_changes or {}))
        rows.append((pre,post));state=post
    for epoch in range(2):
        edge(dict(warm_request_accept=1,phy_frame_errors=2 if epoch==0 else 0,
                  phy_tx_busy=epoch),
             dict(warm_accept_count=epoch+1,warm_busy=1,warm_phase=1))
        edge(dict(warm_request_accept=0),dict(warm_phase=2))
        edge(post_changes=dict(warm_phase=3,rst_func=1))
        cleared=dict(epoch_retire_count=0,epoch_first_seen=0,epoch_first_pc=0,
                     epoch_first_instruction=0,epoch_first_trap=0,
                     phy_tx_busy=0,phy_rx_busy=0,phy_rx_valid=0,phy_frame_errors=0,phy_tx=1)
        for pulse in range(16):
            edge(post_changes=dict(cleared,**(dict(warm_phase=4,rst_func=0) if pulse==15 else {})))
        edge(post_changes=dict(warm_phase=0,warm_busy=0))
        edge(dict(retire_valid=1,retire_pc=0x80000000,retire_instruction=WORD),
             dict(epoch_retire_count=1,epoch_first_seen=1,epoch_first_pc=0x80000000,
                  epoch_first_instruction=WORD))
        edge(dict(retire_valid=0))
    return rows

def run(rows):
    w=EpochWitness(WORD)
    for n,(pre,post) in enumerate(rows):w.step(n,pre,post)
    return w.finish()

class WarmRom(unittest.TestCase):
    def test_actual_sampler_preserves_pre_edge_offer_and_post_reset(self):
        from . import test_warm_rom as observer
        pre=dict.fromkeys(FIELDS,0);post=dict(pre)
        pre.update(rst_func=1,retire_valid=1,retire_pc=0x80000400,
                   phy_tx_busy=1,phy_frame_errors=2)
        post.update(rst_func=1,retire_pc=0xdeadbeef)
        dut=SimpleNamespace(clk=object(),**{k:SimpleNamespace(value=v) for k,v in pre.items()})
        events=[]
        async def falling(_):events.append('falling')
        async def timer(n,unit):events.append(('timer',n,unit))
        async def readonly():events.append('readonly')
        async def rising(_):
            events.append('rising')
            for k,v in post.items():getattr(dut,k).value=v
        with patch.object(observer,'FallingEdge',falling),patch.object(observer,'Timer',timer), \
             patch.object(observer,'RisingEdge',rising),patch.object(observer,'ReadOnly',readonly):
            a,b=asyncio.run(observer.sample_edge(dut))
        self.assertEqual((a,b),(pre,post))
        self.assertEqual(events,['falling',('timer',1,'ns'),'readonly','rising','readonly'])

    def test_positive_two_independent_epochs(self):
        result=run(positive())
        self.assertEqual(len(result['events']),6)
        self.assertEqual([e['reset_edges'] for e in result['epochs']],[16,16])

    def test_wrong_first_pc_instruction_trap_or_late_latch(self):
        rows=positive()
        for i,(pre,post) in enumerate(rows):
            if pre['retire_valid']:
                for side,field,value in [(0,'retire_pc',0x80000004),
                        (0,'retire_instruction',0x13),(0,'retire_trap',1),
                        (1,'epoch_retire_count',2),(1,'epoch_first_pc',0x80000004),
                        (1,'epoch_first_seen',0)]:
                    bad=copy.deepcopy(rows);bad[i][side][field]=value
                    with self.subTest(i=i,field=field),self.assertRaises(AssertionError):run(bad)

    def test_nonvacuous_phy_and_exact_reset_consumption(self):
        rows=positive()
        for i,(pre,post) in enumerate(rows):
            if pre['rst_func']:
                for field,value in [('phy_tx_busy',1),('phy_rx_busy',1),('phy_rx_valid',1),
                                    ('phy_frame_errors',2),('phy_tx',0),('epoch_retire_count',1)]:
                    bad=copy.deepcopy(rows);bad[i][1][field]=value
                    with self.assertRaises(AssertionError):run(bad)
        bad=copy.deepcopy(rows);bad[0][0]['phy_frame_errors']=0
        with self.assertRaises(AssertionError):run(bad)
        i=next(i for i,(p,_) in enumerate(rows) if p['warm_request_accept'] and p['warm_accept_count']==1)
        bad=copy.deepcopy(rows);bad[i][0]['phy_tx_busy']=0
        with self.assertRaises(AssertionError):run(bad)
        i=next(i for i,(p,_) in enumerate(rows) if p['rst_func'] and p['phy_tx_busy'])
        bad=copy.deepcopy(rows);bad[i][0]['phy_tx_busy']=0
        with self.assertRaises(AssertionError):run(bad)

    def test_short_pulse_missing_epoch_duplicate_and_fault(self):
        rows=positive()
        i=next(i for i,(p,_) in enumerate(rows) if p['rst_func'])
        with self.assertRaises(AssertionError):run(rows[:i]+rows[i+1:])
        with self.assertRaises(AssertionError):run(rows[:len(rows)//2])
        bad=copy.deepcopy(rows);bad[0][1]['warm_accept_count']=2
        with self.assertRaises(AssertionError):run(bad)
        bad=copy.deepcopy(rows);bad[0][1]['warm_failed']=1
        with self.assertRaises(AssertionError):run(bad)
        w=EpochWitness(WORD)
        with self.assertRaises(AssertionError):w.step(1,*rows[0])

    def test_uart_frame_only_actual_reset_aborts(self):
        def frame(receiver,value,start=0,period=4):
            result=[]
            for c in range(start,start+period*11):
                bit=(c-start)//period
                level=0 if bit==0 else ((value>>(bit-1))&1 if bit<=8 else 1)
                x=receiver.step(c,level,False,period)
                if x is not None:result.append(x)
            return result
        w=WireReceiver();self.assertEqual(frame(w,0x55),[0x55])
        w=WireReceiver()
        for c in range(12):w.step(c,0,False,4)
        w.step(12,1,True,108)
        self.assertEqual(len(w.aborted),1)
        self.assertEqual(frame(w,0x06,start=13),[0x06])
        self.assertEqual(len(w.frames),1)
        w=WireReceiver()
        with self.assertRaises(AssertionError):
            for c in range(45):w.step(c,0,False,4)

    def test_actual_thr_retirement_rejects_word_store_and_adjacent_lanes(self):
        words,names=program()
        store=dict(pc=names['tx'],instruction=words[(names['tx']-ENTRY)//4],
                   address=0x10000000,data=0x55,mask=1)
        check_tx_store(store,names)
        for field,value in [('instruction',0x0054a023),('mask',15),('mask',3),
                            ('address',0x10000002),('data',0x550000),
                            ('pc',names['tx']+4)]:
            with self.subTest(field=field,value=value),self.assertRaises(AssertionError):
                check_tx_store(dict(store,**{field:value}),names)
        with self.assertRaises(AssertionError):
            check_tx_store(dict(store,instruction=0x0054a023,mask=15),names)
        tx=(names['tx']-ENTRY)//4;request=(names['request']-ENTRY)//4
        self.assertEqual(words[tx+1:request],[0x13]*32)
        self.assertEqual(words[request],0x00642423)  # REQUEST stays full-word SW.

    def test_literal_tx_then_request_and_fixture_bindings(self):
        words,n=program()
        self.assertEqual(words[(n['tx']-ENTRY)//4],0x00548023)
        self.assertEqual(words[(n['request']-ENTRY)//4],0x00642423)
        self.assertEqual(words[(n['poll']-ENTRY)//4],0x00442503)
        self.assertEqual(n['request']-n['tx'],33*4)
        root=Path(__file__).resolve().parents[4]
        fixture=(root/'src/nand2linux/dv/fpga/n2l_loader_fixture.sv').read_text()
        self.assertIn('.clk (clk), .rst (rst_func), .bit_clks (console_bit_clks)',fixture)
        self.assertIn('assign warm_request_accept = u_n2l_soc.u_n2l_warm_reset.request_accept;',fixture)
        self.assertIn('!epoch_first_seen && retire_valid_Q104H, rst_func',fixture)
        self.assertIn('.SOC_CLK_HZ                 (SOC_CLK_HZ)',fixture)
        self.assertNotIn('force ',fixture)
        target=json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']['n2l_warm_rom_handshake']
        self.assertEqual(target['top'],'n2l_warm_rom_fixture')
        wrapper=(root/'src/nand2linux/dv/reset/n2l_warm_rom_fixture.sv').read_text()
        self.assertIn('.SOC_CLK_HZ(12_500_000), .REFRESH_INTERVAL(62), .REFRESH_DEADLINE(97)',wrapper)
        self.assertEqual((target['clock_hz'],target['max_cycles'],target['timeout_seconds'],target['default_seed']),
                         (12500000,6000000,300,88))
        self.assertEqual([s for s in target['sources'] if s.endswith('_lint.v')],
                         ['src/nand2linux/dv/reset/n2l_warm_rom_lint.v'])

if __name__=='__main__':unittest.main()
