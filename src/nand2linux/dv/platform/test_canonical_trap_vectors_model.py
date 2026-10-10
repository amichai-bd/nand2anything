"""Address-policy equivalence and precise architectural effect adversaries."""
import ast
import asyncio
import copy
import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch

from . import canonical_trap_vectors as v
from .machine_model import Machine, SparseWords
from . import retained_machine_trace as trace
from src.nand2doom.dv.core import rv32im_model as enc

# Committed portable reference for the default-map equivalence check; replaces
# the unrecoverable Git object 8a8ba95 (see retained_machine_trace.py).
TRACE_SHA256='4e27cf1d11e33fdba6558d8e80b54a3814428f2de4e2f5931a394827ab0ab2eb'
ROOT=Path(__file__).resolve().parents[4]
MISA=0x40141101
MASK=0xffffffff


def frozen_trace(path=trace.FIXTURE):
    """Fail closed: absent fixture raises, changed bytes fail the pinned hash."""
    data=Path(path).read_bytes()
    assert hashlib.sha256(data).hexdigest()==TRACE_SHA256,f'frozen trace {path} changed'
    header,programs=trace.load(path)
    assert header['fields']==trace.FIELDS+['state_digest'] and header['seed']==trace.SEED
    return programs


def compare(programs,machine_class=Machine):
    """Every retained image, Observation and full-state digest must match."""
    images=trace.images()
    assert len(images)==len(programs)==64,(len(images),len(programs))
    for index,((words,stop),frozen) in enumerate(zip(images,programs)):
        live=trace.record(words,stop,machine_class)
        assert (live['image_sha256'],live['words'],live['stop_pc'])==(
            frozen['image_sha256'],frozen['words'],frozen['stop_pc']),f'image {index} changed'
        for step,(a,b) in enumerate(zip(live['steps'],frozen['steps'])):
            assert a==b,f'image {index} step {step}: live {a} frozen {b}'
        assert len(live['steps'])==len(frozen['steps']),f'image {index} retirement count'
        assert live['final']==frozen['final'],f'image {index} final state'


def m_spec(f3,a,b):
    """RV32M from the ISA manual, written independently of the shared oracle."""
    sa,sb=a-(a>>31<<32),b-(b>>31<<32)
    if f3<4:
        left,right=(a,b) if f3 in (0,3) else (sa,sb) if f3==1 else (sa,b)
        return (left*right if f3==0 else (left*right)>>32)&MASK
    if b==0:return (MASK if f3 in (4,5) else a)
    if f3 in (4,6) and sa==-2**31 and sb==-1:return a if f3==4 else 0
    if f3==5:return a//b
    if f3==7:return a%b
    q=abs(sa)//abs(sb)*(1 if (sa<0)==(sb<0) else -1)
    return (q if f3==4 else sa-q*sb)&MASK


class TrapVectors(unittest.TestCase):
    def test_all_retained_default_programs_equivalent_to_frozen_trace(self):
        compare(frozen_trace())

    def test_frozen_trace_architectural_anchors(self):
        """Spec-derived checks read only the fixture, never the live model."""
        p=[[dict(zip(trace.FIELDS,s)) for s in pr['steps']] for pr in frozen_trace()]
        m=zero=0
        for program in p[:9]:
            reg=[0]*32
            for e in program:
                insn=e['instruction']
                if insn&127==0x33 and insn>>25==1:
                    rd=(insn>>7)&31
                    want=m_spec((insn>>12)&7,reg[(insn>>15)&31],reg[(insn>>20)&31])
                    self.assertEqual((e['rd_write'],e['rd_write_data']),(1,want) if rd else (0,0))
                    m+=1;zero+=not rd
                if e['rd_write']:reg[e['rd_address']]=e['rd_write_data']
        self.assertEqual((m,zero),(729,81))
        # (cause, mtval) per privileged spec; illegal mtval is the instruction.
        illegal=lambda e:(2,e['instruction'])
        table=[illegal,illegal,lambda e:(11,0),lambda e:(3,e['pc'])]+[illegal]*9+[
            lambda e:(4,2),lambda e:(6,2),lambda e:(5,0x400),lambda e:(7,0x400),
            lambda e:(0,e['pc']+2),lambda e:(0,e['pc']+2),lambda e:(0,2),
            lambda e:(2,0),  # retained fetch probe lands on zero word 0x3fc of the 1 KiB map
            lambda e:(11,0)]
        for index,(program,want) in enumerate(zip(p[28:50],table)):
            traps=[e for e in program if e['trap']]
            self.assertEqual(len(traps),1,index);fault=traps[0]
            self.assertEqual((fault['cause'],fault['trap_value']),want(fault),index)
            self.assertEqual((fault['next_pc'],fault['rd_write'],fault['memory_valid']),(0x200,0,0))
            handler=[(e['rd_address'],e['rd_write_data']) for e in program if e['pc']>=0x200 and e['rd_write']]
            # Trap entry: MPP=M, MPIE=old MIE, MIE=0; MEPC/MCAUSE/MTVAL precise.
            mie=0 if index==21 else 8
            self.assertEqual(handler[:4],[(20,0x1800|mie<<4),(21,fault['pc']),*zip((22,23),want(fault))],index)
            # MRET restores MIE from MPIE and sets MPIE; the resumed read shows it.
            self.assertEqual((program[-1]['rd_address'],program[-1]['rd_write_data']),(9,0x80|mie),index)
            self.assertEqual(program[-2]['instruction'],0x30200073)
            self.assertEqual(program[-1]['pc'],program[-2]['next_pc'])
        self.assertEqual(p[48][[e['trap'] for e in p[48]].index(1)]['pc'],0x3fc)
        self.assertEqual((p[50][-2]['instruction'],p[50][-2]['next_pc']),(0x30200073,24))
        misa=[e for pr in p for e in pr if e['instruction']&0xfff0307f in (0x30102073,0x30103073,0x30106073,0x30107073,
              0x30101073,0x30105073) and e['rd_write']]
        self.assertEqual(len(misa),17)  # 1 combined + 4 read-only forms + 6 WARL writes x2
        self.assertTrue(all(e['rd_write_data']==MISA for e in misa))
        replacement=enc.encode_i(0x61,0,0,5)
        for program,fence in zip(p[62:],(0x100f,0xffff9f8f)):
            self.assertEqual([(e['memory_address'],e['memory_write_data']) for e in program if e['memory_write']],
                             [(0x100,replacement)])
            self.assertIn(fence,[e['instruction'] for e in program])
            self.assertEqual((program[-1]['pc'],program[-1]['instruction'],program[-1]['rd_write_data']),
                             (0x100,replacement,0x61))

    def test_frozen_trace_rejects_absent_changed_and_drifted_reference(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):frozen_trace(Path(tmp)/'absent.json')
            changed=Path(tmp)/'changed.json'
            changed.write_text(trace.FIXTURE.read_text().replace('"stop_pc":448','"stop_pc":452',1))
            with self.assertRaisesRegex(AssertionError,'changed'):frozen_trace(changed)
        programs=frozen_trace()
        class Observable(Machine):  # visible drift: MISA reads a different ISA
            def __init__(self,*a,**k):super().__init__(*a,**k);self.csr[0x301]=MISA|4
        class Hidden(Machine):  # state-only drift absent from every Observation
            def step(self):
                event=super().step();self.instret+=1<<40;return event
        for drift,where in ((Observable,'step'),(Hidden,'step')):
            with self.subTest(drift=drift.__name__),self.assertRaisesRegex(AssertionError,where):
                compare(programs,drift)
        bad=copy.deepcopy(programs);bad[63]['steps'].pop()
        with self.assertRaisesRegex(AssertionError,'retirement count'):compare(bad)
        bad=copy.deepcopy(programs);bad[0]['final']['reg'][1]^=1
        with self.assertRaisesRegex(AssertionError,'final state'):compare(bad)

    def test_map_and_sparse_bound(self):
        package=(ROOT/'src/nand2linux/cfg/platform.json').read_text()
        facts=json.loads(package)
        # Assert the published aperture directly, not a guessed 1 KiB fault boundary.
        self.assertEqual((facts['ram_base'],facts['ram_bytes']),(v.CODE,v.SIZE))
        package=(ROOT/'src/nand2linux/rtl/core/n2l_pkg.sv').read_text()
        def constant(name):
            match=re.search(r'\b'+name+r"\s*=\s*32'h([0-9a-fA-F_]+)",package)
            self.assertIsNotNone(match,name)
            return int(match[1].replace('_',''),16)
        for region in ('RAM','CLINT','PLIC','UART16550','N2L_VGA','N2L_PS2','N2L_WARM_RESET'):
            base=constant('N2L_'+region+'_BASE_ADDR');size=constant('N2L_'+region+'_SIZE_BYTES')
            self.assertFalse(base<=v.INVALID<base+size)
        m=Machine([0x6f],base=v.CODE,size=v.SIZE)
        self.assertEqual(m.pc,v.CODE)
        self.assertEqual(m.memory[(v.CODE+0x1000)//4],0)
        self.assertEqual(len(m.memory),1)  # absent reads do not allocate
        memory=SparseWords()
        for i in range(1024):memory[i]=i
        with self.assertRaises(AssertionError):memory[1024]=0
        self.assertEqual(Machine([0x6f]).memory,[0x6f]+[0]*255)

    def test_exact_case_causes_and_handler_effects(self):
        cases=v.cases();self.assertEqual(len(cases),25)
        causes=[2,2,11,3]+[2]*9+[4,6,5,7,0,0,0,1,11]
        for case,cause in zip(cases[:22],causes):
            trace=v.expected(case);traps=[e for e,_ in trace if e.trap]
            self.assertEqual(len(traps),1)
            fault=traps[0];self.assertEqual((fault.pc,fault.cause),(case['fault'],cause))
            self.assertEqual((fault.rd_write,fault.memory_valid),(0,0))
            if case['name'] in ('load-misaligned','store-misaligned','jalr-misaligned'):
                self.assertEqual(fault.trap_value,v.DATA+2)
            if case['name'] in ('load-access','store-access','fetch-access'):
                self.assertEqual(fault.trap_value,v.INVALID)
            if case['name'] in ('jal-misaligned','branch-misaligned'):
                self.assertEqual(fault.trap_value,case['fault']+2)
            self.assertEqual(trace[-1][0].rd_write_data,case['status'])
        mret=v.expected(cases[22]);self.assertEqual(mret[-2][0].next_pc,cases[22]['stop'])
        self.assertEqual(mret[-1][0].pc,cases[22]['stop'])
        self.assertEqual([c['fence'] for c in cases[-2:]],[0x100f,0xffff9f8f])
        for case in cases[-2:]:
            trace=v.expected(case);stores=[e for e,_ in trace if e.memory_write]
            self.assertEqual([(e.memory_address,e.memory_write_data,e.memory_write_mask) for e in stores],
                             [(v.MODIFIED,case['replacement'],15)])
            self.assertEqual((trace[-1][0].instruction,trace[-1][0].rd_write_data),(case['replacement'],0x61))

    def test_missing_duplicate_wrong_effect_and_order_reject(self):
        for case in v.cases():
            rows=[row for _,row in v.expected(case)]
            v.check(rows,case)
            for index,row in enumerate(rows):
                for field in row:
                    bad=copy.deepcopy(rows);bad[index][field]^=1
                    with self.subTest(case=case['name'],index=index,field=field),self.assertRaises(AssertionError):
                        v.check(bad,case)
            for bad in (rows[:-1],rows+[rows[-1]],list(reversed(rows))):
                with self.assertRaises(AssertionError):v.check(bad,case)
            guard=dict(pc=case['guard'],instruction=0x6f,rf_write_en=0,mem_valid=0,csr_valid=0,csr_write=0,trap=0,priv=3)
            v.check_guard(guard,case)
            for field in guard:
                bad=dict(guard);bad[field]^=1
                with self.assertRaises(AssertionError):v.check_guard(bad,case)

    def test_shared_actual_sampler_preedge_and_count_tail(self):
        from . import test_canonical_trap_vectors as t
        from . import test_canonical_baremetal as sampler
        self.assertIs(t.edge,sampler.edge)
        raw=dict(pc=v.CODE,instruction=0x13);tail=(v.CODE<<32)|0x13
        dut=SimpleNamespace(clk=object(),**{k:SimpleNamespace(value=value) for k,value in dict(
            halt=0,halted=0,retire_count=0,retire_tail=0,retire_valid=1,host_status=0,host_read_data=0).items()})
        async def pause(*a,**kw):pass
        async def rise(_):
            dut.retire_valid.value=0;dut.retire_count.value=1;dut.retire_tail.value=tail
        with patch.object(sampler,'FallingEdge',pause),patch.object(sampler,'Timer',pause), \
             patch.object(sampler,'ReadOnly',pause),patch.object(sampler,'RisingEdge',rise), \
             patch.object(sampler,'retire',lambda _:raw):
            got=asyncio.run(t.edge(dut));self.assertEqual((got[0],got[3]),(raw,[0,1]))
            dut.retire_count.value=0;dut.retire_tail.value=0;dut.retire_valid.value=0
            with self.assertRaises(AssertionError):asyncio.run(t.edge(dut))

    def test_registry_bounds_and_unchanged_closure(self):
        targets=json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        target=targets['n2l_canonical_trap_vectors']
        self.assertEqual(target['sources'],targets['n2l_canonical_baremetal']['sources'])
        self.assertEqual((target['clock_hz'],target['max_cycles'],target['timeout_seconds'],target['default_seed']),
                         (25000000,v.MAX_CYCLES,120,85))
        self.assertEqual(v.MAX_CYCLES,362700)


if __name__=='__main__':unittest.main()
