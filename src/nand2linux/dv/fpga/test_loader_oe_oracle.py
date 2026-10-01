"""Host-only adversaries for actual observed-OE witness and coroutine phase."""
import asyncio
import copy
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from .loader_oe_oracle import Witness,PhaseWitness,PHASE_ANCHORS,FIELDS,LSR_PC,LSR,STICKY_PC,STICKY,PARK_PC,TERMINAL_PATH


def event(pc,**updates):
    row={name:0 for name in FIELDS};row.update(pc=pc,instruction=TERMINAL_PATH.get(pc,0));row.update(updates)
    return row


def trace():
    rows=[event(LSR_PC,instruction=0x0007c783,mem_valid=1,mem_addr=LSR,mem_byte_en=1,
                rf_write_en=1,rf_rd=15,rf_data=0x63,mem_rdata=0x63)]
    for pc in TERMINAL_PATH:
        row=event(pc)
        rf={0x800000a4:(14,0x80100000),0x800000a8:(13,0),0x800000ac:(10,0x63),
            0x800000b0:(15,2),0x800000b4:(15,2)}.get(pc)
        if rf:row.update(rf_write_en=1,rf_rd=rf[0],rf_data=rf[1])
        if pc==0x800000a8:row.update(mem_valid=1,mem_addr=STICKY,mem_byte_en=1,rf_write_en=1,rf_rd=13)
        if pc==STICKY_PC:row.update(mem_valid=1,mem_write=1,mem_addr=STICKY,mem_byte_en=1,mem_wdata=2)
        rows.append(row)
    rows += [event(PARK_PC) for _ in range(64)]
    return rows


def replay(rows):
    w=Witness()
    for i,row in enumerate(rows):w.observe(100+i*10,row)
    return w,w.finish(30000,1000)


class OracleTests(unittest.TestCase):
    def test_positive_phase_and_phase_miss_adversaries(self):
        def phase_trace(phase):
            if phase=='w_receive':
                return [event(pc,instruction=PHASE_ANCHORS[pc],rf_write_en=1,rf_rd=1,rf_data=pc+4) for pc in (0x80000448,0x800000f8)]
            return [event(0x8000051c,instruction=PHASE_ANCHORS[0x8000051c],mem_valid=1,
                          mem_addr=0x824003e8,mem_byte_en=1,rf_write_en=1,rf_rd=27),
                    event(0x8000053c,instruction=PHASE_ANCHORS[0x8000053c],rf_write_en=1,rf_rd=1,rf_data=0x80000540),
                    event(0x80000128,instruction=PHASE_ANCHORS[0x80000128],rf_write_en=1,rf_rd=1,rf_data=0x8000012c)]
        def run(phase,rows):
            w=PhaseWitness(phase)
            for i,row in enumerate(rows+trace()):w.observe(100+i*10,row)
            return w.finish(30000,1000)
        for phase in ('w_receive','late_r'):
            self.assertEqual(run(phase,phase_trace(phase))['phase']['phase'],phase)
            with self.assertRaises(AssertionError):run(phase,[])
            wrong='late_r' if phase=='w_receive' else 'w_receive'
            with self.assertRaises(AssertionError):run(phase,phase_trace(wrong))
        for address in (0x824003e7,0x82400400,0xdeadbeef):
            rows=phase_trace('late_r');rows[0]['mem_addr']=address
            with self.assertRaises(AssertionError):run('late_r',rows)
        for key,value in [('rf_write_en',0),('rf_rd',26),('mem_write',1),('mem_byte_en',2),('mem_rdata',1)]:
            rows=phase_trace('late_r');rows[0][key]=value
            with self.subTest(key=key),self.assertRaises(AssertionError):run('late_r',rows)
        # A W CRC/final-status call is not the requested W payload receive.
        rows=phase_trace('w_receive');rows.insert(1,event(0x800004c8))
        with self.assertRaises(AssertionError):run('w_receive',rows)
        rows=phase_trace('w_receive');rows[0]['rf_write_en']=0
        with self.assertRaises(AssertionError):run('w_receive',rows)

    def test_positive(self):
        w,result=replay(trace());self.assertEqual(w.park_count,65)
        self.assertLess(result['oe'],result['sticky'])

    def test_every_lsr_predicate(self):
        for key,value in [('instruction',0),('mem_valid',0),('mem_write',1),('mem_addr',LSR+1),
                          ('mem_byte_en',2),('rf_write_en',0),('rf_rd',14),('rf_data',0x61),
                          ('mem_rdata',0x62),('trap',1),('rf_data',0x163)]:
            rows=trace();rows[0][key]=value
            with self.subTest(key=key,value=value),self.assertRaises(AssertionError):replay(rows)

    def test_sticky_and_terminal_predicates(self):
        index=next(i for i,r in enumerate(trace()) if r['pc']==STICKY_PC)
        for key,value in [('mem_valid',0),('mem_write',0),('mem_addr',STICKY+1),('mem_byte_en',2),
                          ('mem_wdata',0),('instruction',0),('rf_write_en',1)]:
            rows=trace();rows[index][key]=value
            with self.subTest(key=key),self.assertRaises(AssertionError):replay(rows)
        for mutation in ('missing_oe','missing_store','short_park','wrong_loop','no_progress'):
            rows=trace()
            if mutation=='missing_oe':rows=rows[1:]
            elif mutation=='missing_store':rows.pop(index)
            elif mutation=='short_park':rows=rows[:10]
            elif mutation=='wrong_loop':rows[-1]['instruction']=0
            else:rows=rows[:1]
            with self.subTest(mutation=mutation),self.assertRaises(AssertionError):replay(rows)

    def test_prohibited_effects_after_oe(self):
        for bad in [event(0x80000050),event(0x80400000),
                    event(PARK_PC,mem_valid=1,mem_addr=0x10000000),
                    event(PARK_PC,mem_valid=1,mem_write=1,mem_addr=0x10000001),
                    event(PARK_PC,mem_valid=1,mem_write=1,mem_addr=0x82400000),
                    event(PARK_PC,rf_write_en=1),event(PARK_PC,trap=1)]:
            with self.subTest(bad=bad),self.assertRaises(AssertionError):replay(trace()+[bad])

    def test_every_terminal_path_register_effect(self):
        for index,row in enumerate(trace()[1:9],1):
            for key,value in [('rf_write_en',1-row['rf_write_en']),
                              ('instruction',row['instruction']^0x1000),
                              ('mem_valid',1-row['mem_valid'])]:
                rows=trace();rows[index][key]=value
                with self.subTest(index=index,key=key),self.assertRaises(AssertionError):replay(rows)
            if row['rf_write_en']:
                rows=trace();rows[index]['rf_data']^=1
                with self.subTest(index=index),self.assertRaises(AssertionError):replay(rows)

    def test_order_deadline_and_window(self):
        w,_=replay(trace())
        with self.assertRaises(AssertionError):w.observe(w.last_cycle,event(PARK_PC))
        with self.assertRaises(AssertionError):w.finish(1001,1000)
        with self.assertRaises(AssertionError):w.finish(6000001,1000)
        rows=trace();rows[1],rows[2]=rows[2],rows[1]
        with self.assertRaises(AssertionError):replay(rows)

    def test_actual_coroutine_samples_preedge(self):
        from . import test_loader_observed_oe as driver
        rows=trace(); emitted=[];index=[-1];phase=['initial']
        dut=SimpleNamespace(**{n:SimpleNamespace(value=0) for n in
                            ('clk','rst','retire_valid')+tuple('retire_'+x for x in FIELDS)})
        class Done(Exception):pass
        async def falling(_):
            self.assertIn(phase[0],('initial','committed'));index[0]+=1
            if index[0]==len(rows):raise Done
            phase[0]='falling';dut.retire_valid.value=1
            for name,value in rows[index[0]].items():getattr(dut,'retire_'+name).value=value
        async def timer(n,unit):
            self.assertEqual((n,unit,phase[0]),(1,'ns','falling'));phase[0]='settled'
        async def readonly():self.assertIn(phase[0],('settled','committed'))
        async def rising(_):
            self.assertEqual(phase[0],'settled');phase[0]='committed';dut.retire_valid.value=0
            for name in FIELDS:getattr(dut,'retire_'+name).value=0xdeadbeef
        fake=SimpleNamespace(observe=lambda cycle,row:emitted.append((cycle,row)))
        with patch.object(driver,'FallingEdge',falling),patch.object(driver,'RisingEdge',rising), \
             patch.object(driver,'Timer',timer),patch.object(driver,'ReadOnly',readonly):
            with self.assertRaises(Done):asyncio.run(driver.observe(dut,fake,lambda:index[0]))
        self.assertEqual([row for _,row in emitted],rows)


if __name__=='__main__':unittest.main()
