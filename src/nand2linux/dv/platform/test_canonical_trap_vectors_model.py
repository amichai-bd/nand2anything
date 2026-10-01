"""Address-policy equivalence and precise architectural effect adversaries."""
import ast
import asyncio
import copy
import json
import re
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import canonical_trap_vectors as v
from .machine_model import Machine, SparseWords
from src.nand2doom.dv.core import rv32im_model as enc

BASE='8a8ba95954b0e4238c5461fb221fa5bdc27c5fae'
ROOT=Path(__file__).resolve().parents[4]


class TrapVectors(unittest.TestCase):
    def test_all_retained_default_programs_equivalent_to_frozen_model(self):
        source=subprocess.check_output(['git','show',BASE+':src/nand2linux/dv/platform/machine_model.py'],cwd=ROOT)
        old={'__package__':'src.nand2linux.dv.platform'}
        exec(compile(source,'<frozen-retained-model>','exec'),old)
        previous=old['Machine'];images=[]
        class Runner:
            cycles=0
            async def run(self,words,*,stop_pc=None,**kwargs):
                left,right=previous(words),Machine(words)
                left.cycles=right.cycles=1
                events=[]
                for _ in range(1500):
                    a,b=left.step(),right.step()
                    self.cycles+=1;events.append(a)
                    assert a==b
                    assert vars(left)=={k:v for k,v in vars(right).items() if k not in ('base','size')}
                    if a.pc==stop_pc:break
                    left.cycles+=4;right.cycles+=4
                else:raise AssertionError('retained model bound')
                images.append(tuple(words))
                return events
        tree=ast.parse(Path(__file__).with_name('test_machine_checkpoint.py').read_text())
        nodes=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))
               and n.name in ('terminated','trap_program','machine_vectors')]
        for n in nodes:n.decorator_list=[]
        import random
        env={name:getattr(enc,name) for name in ('encode_i','encode_s','encode_j','encode_b','encode_r','load_immediate')}
        env.update(CSR=enc.encode_csr,NOP=0x13,Runner=lambda _:Runner(),random=random,
                   os=SimpleNamespace(environ={'DV_SEED':'85'}),cocotb=SimpleNamespace(log=SimpleNamespace(info=lambda *a:None)))
        exec(compile(ast.fix_missing_locations(ast.Module(body=nodes,type_ignores=[])),'<retained-vectors>','exec'),env)
        asyncio.run(env['machine_vectors'](None))
        self.assertEqual(len(images),64)  # 9 M +30 CSR +25 traps/MRET/fences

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
