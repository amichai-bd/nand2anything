"""Actual shared observer coroutine phase adversaries; no simulator."""
import asyncio
import ast
import hashlib
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from . import test_loader as driver


class ObserverTests(unittest.TestCase):
    def test_shared_protocol_vectors_and_explicit_current_rom_bindings(self):
        source = Path(driver.__file__).read_text()
        tree = ast.parse(source)
        helper = next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='run_protocol_smoke')
        sequence = next(n for n in helper.body if isinstance(n,ast.Try))
        # Complete protocol sequence, with the initial rate selected explicitly per ROM.
        # Hash ast.unparse (stable across Python 3.12/3.13), not ast.dump (#521).
        self.assertEqual(hashlib.sha256(ast.unparse(sequence).encode()).hexdigest(),
                         '10950085adb5039d32e3b6a04d86101778690ad4e366f0bb356663789fffb918')
        for name in ('cached_loader_smoke', 'new_rom_loader_smoke'):
            wrapper = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
            self.assertEqual(ast.unparse(wrapper.body[-1]),
                             'await run_protocol_smoke(dut, ROM_SHA, initial_bit_clks=25)')
            self.assertEqual(ast.unparse(wrapper.body[-2]),
                             'from .loader_oe_oracle import ROM_SHA')

    def test_preedge_valid_and_payload_survive_postedge_poison(self):
        fields = ('retire_pc','retire_mem_valid','retire_mem_write','retire_mem_addr','retire_mem_wdata')
        dut = SimpleNamespace(**{n: SimpleNamespace(value=0) for n in ('clk','rst','retire_valid')+fields})
        before = [(1,(0x80400000,1,1,0x82400000,0x600dc0de)),
                  (0,(0,0,0,0,0)),(1,(0x80400004,0,0,0,0))]
        emitted=[]; index=[-1]; phase=['initial']
        class Done(Exception): pass
        async def falling(_):
            self.assertIn(phase[0],('initial','committed'))
            index[0]+=1
            if index[0]==len(before):raise Done
            phase[0]='falling'
            dut.retire_valid.value=before[index[0]][0]
            for n,v in zip(fields,before[index[0]][1]):getattr(dut,n).value=v
        async def timer(n,unit):
            self.assertEqual((n,unit,phase[0]),(1,'ns','falling'));phase[0]='settled'
        async def readonly():self.assertIn(phase[0],('settled','committed'))
        async def rising(_):
            self.assertEqual(phase[0],'settled');phase[0]='committed'
            dut.retire_valid.value=1-before[index[0]][0]
            for n in fields:getattr(dut,n).value=0xdeadbeef
        with patch.object(driver,'FallingEdge',falling),patch.object(driver,'RisingEdge',rising), \
             patch.object(driver,'Timer',timer),patch.object(driver,'ReadOnly',readonly):
            with self.assertRaises(Done):asyncio.run(driver.observe_commits(dut,lambda:True,emitted.append))
        self.assertEqual(emitted,[before[0][1],before[2][1]])


if __name__=='__main__':unittest.main()
