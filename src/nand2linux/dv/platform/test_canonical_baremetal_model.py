"""Host adversaries for C6 exact retained-property relocation and sampling."""
import asyncio
from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from src.nand2linux.tools.tests.test_split_dq_compatibility import check_soc_controls
from . import canonical_baremetal as m
from .baremetal_model import baremetal_program,expected_baremetal

def raw(event):
    return dict(pc=event.pc,instruction=event.instruction,rf_write_en=event.rd_write,
        rf_rd=event.rd_address,rf_data=event.rd_write_data,mem_valid=event.memory_valid,
        mem_write=event.memory_write,mem_addr=event.memory_address,
        mem_byte_en=event.memory_write_mask or event.memory_read_mask,
        mem_wdata=event.memory_write_data,mem_rdata=event.memory_read_data,
        trap=0,csr_valid=0,priv=3)

class CanonicalBaremetal(unittest.TestCase):
    def test_relocation_preserves_every_retained_observation(self):
        words=m.program();old=baremetal_program()
        self.assertEqual(tuple(words[1:12]),old[1:])
        self.assertEqual(words[0],0x800013b7)
        self.assertEqual(words[12],0x6f)
        self.assertEqual(words[(m.DATA-m.CODE)//4:], [0]*4)
        restored=[]
        for event in m.expected():
            changes=dict(pc=event.pc-m.CODE,next_pc=event.next_pc-m.CODE)
            if event.order==0:changes.update(instruction=old[0],rd_write_data=0x100)
            if event.memory_valid:changes['memory_address']=event.memory_address-m.DATA+0x100
            restored.append(replace(event,**changes))
        self.assertEqual(tuple(restored),expected_baremetal())
        rows=[raw(e) for e in m.expected()]
        self.assertEqual(m.check(rows,(1,0x24))['memory_effects'],3)
        self.assertNotIn(m.CODE+28,[r['pc'] for r in rows])
        self.assertEqual([r['pc'] for r in rows][6:],[m.CODE+x for x in (24,32,36,40,44)])

    def test_every_architectural_payload_mutation_rejected(self):
        rows=[raw(e) for e in m.expected()]
        for i,r in enumerate(rows):
            keys=['pc','instruction','rf_write_en','mem_valid','trap','csr_valid','priv']
            if r['rf_write_en']:keys+=['rf_rd','rf_data']
            if r['mem_valid']:keys+=['mem_write','mem_addr','mem_byte_en',
                                     'mem_wdata' if r['mem_write'] else 'mem_rdata']
            for key in keys:
                bad=[dict(x) for x in rows];bad[i][key]^=1
                with self.subTest(i=i,key=key),self.assertRaises(AssertionError):m.check(bad,(1,0x24))
        for bad in (rows[:-1],rows+[rows[-1]],rows[:7]+[rows[7]]+rows[7:]):
            with self.assertRaises(AssertionError):m.check(bad,(1,0x24))
        for response in ((0,0x24),(2,0x24),(1,0),(1,0x25)):
            with self.assertRaises(AssertionError):m.check(rows,response)

    def test_committed_count_tail_and_guard(self):
        r=raw(m.expected()[0]);tail=(r['pc']<<32)|r['instruction']
        m.check_commit(0,1,0,tail,r)
        m.check_commit(1,1,tail,tail,None)
        for after,newtail in ((0,tail),(2,tail),(1,0),(1,tail^1)):
            with self.assertRaises(AssertionError):m.check_commit(0,after,0,newtail,r)
        with self.assertRaises(AssertionError):m.check_commit(1,2,tail,tail,None)
        guard=dict(r,pc=m.GUARD,instruction=0x6f,rf_write_en=0)
        m.check_guard(guard)
        for key in ('pc','instruction','rf_write_en','mem_valid','csr_valid','trap','priv'):
            with self.assertRaises(AssertionError):m.check_guard(dict(guard,**{key:guard[key]^1}))

    def test_actual_edge_preserves_precommit_and_response_pair(self):
        from . import test_canonical_baremetal as t
        r=raw(m.expected()[0])
        d=SimpleNamespace(clk=object(),**{key:SimpleNamespace(value=value) for key,value in
            dict(halt=0,host_cmd=0,host_address=0,host_mask=0,host_data=0,retire_count=0,
                 retire_tail=0,retire_valid=1,host_status=1,host_read_data=0x24,halted=0).items()})
        events=[]
        async def falling(_):events.append('fall')
        async def timer(n,unit):events.append(n)
        async def readonly():pass
        async def rising(_):
            events.append('rise');d.retire_count.value=1
            d.retire_tail.value=(r['pc']<<32)|r['instruction']
            d.retire_valid.value=0;d.host_status.value=0;d.host_read_data.value=0
        with patch.object(t,'FallingEdge',falling),patch.object(t,'Timer',timer), \
             patch.object(t,'ReadOnly',readonly),patch.object(t,'RisingEdge',rising), \
             patch.object(t,'retire',lambda _:r):
            result=asyncio.run(t.edge(d,halt=1,command=1))
        self.assertEqual(result,(r,(1,0x24),0,[0,1]))
        self.assertEqual(events,['fall',1,'rise'])
        self.assertEqual((d.host_cmd.value,d.host_address.value),(1,m.SIGNATURE_ADDRESS))

    def test_target_unchanged_product_closure_and_bound(self):
        root=Path(__file__).resolve().parents[4]
        targets=json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']
        t=targets['n2l_canonical_baremetal'];base=targets['n2l_reset_reservation']
        # Replace only reset-reservation's own control; preserve the exact
        # shared split-DQ and idle-JTAG controls and the full ordered closure.
        check_soc_controls(base['sources'], 'src/nand2linux/dv/platform/n2l_reset_reservation_lint.v')
        check_soc_controls(t['sources'], 'src/nand2linux/dv/platform/n2l_halt_lint.v')
        self.assertEqual(t['sources'], ['src/nand2linux/dv/platform/n2l_halt_lint.v'] +
                         base['sources'][1:])
        self.assertEqual((t['top'],t['clock_hz'],t['max_cycles'],t['timeout_seconds'],t['default_seed']),
                         ('n2l_halt_fixture',25000000,m.MAX_CYCLES,120,85))
        self.assertEqual(m.MAX_CYCLES,7864)
        self.assertRegex((root/'src/nand2linux/rtl/ls/n2l_sdram_pkg.sv').read_text(),
                         r'SDRAM_POWERUP_CYCLES\s*=\s*5000;')

if __name__=='__main__':unittest.main()
