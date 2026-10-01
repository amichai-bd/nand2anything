"""Host adversaries for the CPU consumer; no simulator or compiler."""
import copy
import asyncio
import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from .software_console import (PLAN, BYTES, BASE, DATA, STATUS, CLAIM,
    VALUE, MAX_CYCLES, expected, check, frame)
from .ps2_model import decode_frame


def wrapper_ports(source):
    code=re.sub(r'//[^\n]*','',source)
    assert len(re.findall(r'\bmodule\b',code))==1
    assert len(re.findall(r'\bendmodule\b',code))==1
    assert '`include' not in code and 'parameter' not in code
    ports=code.split('module n2l_software_console_fixture (',1)[1].split(');',1)[0]
    names=[]
    for line in ports.splitlines():
        line=line.strip()
        if not line:continue
        match=re.fullmatch(r'(?:input|output)\s+(?:logic|bit|int|n2l_pkg::t_retire)\s+(?:\[[0-9:]+\]\s*)?([a-zA-Z0-9_, ]+),?',line)
        assert match,line
        names.extend(n.strip() for n in match[1].rstrip(',').split(','))
    body=code.split('u_fixture (',1)[1].split(');',1)[0]
    bindings=re.findall(r'\.([A-Za-z_][A-Za-z_0-9]*)\(([A-Za-z_][A-Za-z_0-9]*)\)',body)
    assert re.sub(r'\s|,','',re.sub(r'\.[A-Za-z_][A-Za-z_0-9]*\([A-Za-z_][A-Za-z_0-9]*\)','',body))==''
    assert bindings==[(n,n) for n in names]
    assert len(names)==len(set(names))
    return names


class SoftwareConsoleTests(unittest.TestCase):
    def setUp(self):
        self.rows = expected()
        self.pause = next(i+1 for i, r in enumerate(self.rows) if r['pc']==PLAN['marker'])

    def test_complete_reference(self):
        result = check(self.rows, (1, VALUE), self.pause)
        self.assertEqual((result['retirements'], result['memory_effects']), (71, 26))
        self.assertEqual(result['data'], list(BYTES))
        reads = lambda addr: [r['mem_rdata'] for r in self.rows
            if r['mem_valid'] and not r['mem_write'] and r['mem_addr']==addr]
        self.assertEqual(reads(BASE+STATUS), [0x831, 0x802, 2])
        self.assertEqual(reads(CLAIM), [2, 0])
        self.assertEqual(PLAN['words'][(PLAN['marker']-0x80000000)//4+1:
            (PLAN['consume']-0x80000000)//4], [0x13]*16)

    def test_each_observed_field_is_required(self):
        for index, row in enumerate(self.rows):
            for field in row:
                with self.subTest(index=index, field=field):
                    bad = copy.deepcopy(self.rows)
                    bad[index][field] ^= 1
                    with self.assertRaises(AssertionError): check(bad, (1, VALUE), self.pause)

    def test_duplicate_drop_reorder(self):
        for bad in (self.rows[:-1], self.rows+[self.rows[-1]], self.rows[::-1]):
            with self.assertRaises(AssertionError): check(bad, (1, VALUE), self.pause)

    def test_pause_before_setup_or_after_consumer_is_rejected(self):
        for paused in (0, self.pause-1, len(self.rows), len(self.rows)-1):
            with self.assertRaises(AssertionError): check(self.rows, (1, VALUE), paused)

    def test_bad_signature_or_response_is_rejected(self):
        for signature in ((0, VALUE), (2, VALUE), (1, VALUE^1)):
            with self.assertRaises(AssertionError): check(self.rows, signature, self.pause)

    def test_serial_bytes_and_error_tags(self):
        for byte in BYTES:
            bits = frame(byte)
            self.assertEqual(decode_frame(bits), (byte, False, False))
            bits[9] ^= 1
            self.assertEqual(decode_frame(bits), (byte, True, False))

    def test_actual_edge_samples_before_commit_and_rejects_lost_commit(self):
        from . import software_console_driver as driver
        row=self.rows[0]
        for lost in (False, True):
            values=dict(retire_count=0,retire_tail=0,retire_valid=1,cycles=8,
                        host_status=1,host_read_data=VALUE,halted=0)
            dut=SimpleNamespace(clk=object(), **{k:SimpleNamespace(value=v) for k,v in values.items()})
            async def wait(*args,**kwargs): pass
            async def rising(*args):
                dut.cycles.value+=1
                dut.retire_count.value=int(not lost)
                dut.retire_tail.value=(row['pc']<<32)|row['instruction']
                dut.retire_valid.value=0
                dut.host_status.value=0;dut.host_read_data.value=0
            with patch.object(driver,'FallingEdge',wait),patch.object(driver,'Timer',wait), \
                 patch.object(driver,'ReadOnly',wait),patch.object(driver,'RisingEdge',rising), \
                 patch.object(driver,'retire',lambda _:row):
                if lost:
                    with self.assertRaises(AssertionError): asyncio.run(driver.edge(dut))
                else:
                    sample=asyncio.run(driver.edge(dut))
                    self.assertEqual(sample['raw'],row)
                    self.assertEqual(sample['response'],(1,VALUE))
                    self.assertEqual(sample['counts'],[0,1])

    def test_source_opt_in_and_finite_registry(self):
        root = Path(__file__).resolve().parents[4]
        targets = json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']
        target = targets['n2l_software_console']
        old = {k:v for k,v in targets.items() if k!='n2l_software_console'}
        self.assertEqual(hashlib.sha256(json.dumps(old,sort_keys=True).encode()).hexdigest(),
            '704bc70bd175f1cc460678a51e07c110a68974ca7ab005beb7aa2806b79617a4')
        self.assertEqual((target['clock_hz'],target['default_seed'],target['max_cycles'],
                          target['timeout_seconds']), (25000000,74,MAX_CYCLES,120))
        self.assertEqual(len([p for p in target['sources'] if p.endswith('.sv')]),51)
        self.assertEqual(target['sources'][:2], ['src/nand2linux/dv/platform/n2l_halt_lint.v',
            'src/nand2linux/dv/input/n2l_software_console_lint.v'])
        fixture = (root/'src/nand2linux/dv/platform/n2l_halt_fixture.sv').read_text()
        self.assertIn("parameter bit DV_PS2_INPUTS = 1'b0", fixture)
        for pin in ('clk','data'):
            self.assertIn(f"DV_PS2_INPUTS ? dv_ps2_{pin} : 1'b1", fixture)
        wrapper = (root/target['sources'][-1]).read_text()
        self.assertIn(".DV_PS2_INPUTS(1'b1)", wrapper)
        self.assertIn('timeunit 1ns;', wrapper)
        self.assertIn('timeprecision 1ps;', wrapper)
        names=wrapper_ports(wrapper)
        child=fixture[fixture.index('module n2l_halt_fixture #('):].split(') (',1)[1].split('\n);',1)[0]
        public=wrapper.split('module n2l_software_console_fixture (',1)[1].split('\n);',1)[0]
        self.assertEqual(public,child)
        self.assertIn('dv_ps2_clk',names)
        self.assertIn('rst_func',names)
        for bad in (wrapper.replace('fixture (','fixture (the part has no',1),
                    wrapper+'\nmodule bogus; endmodule',
                    wrapper.replace('.clk(clk)', '.the part has no(clk)'),
                    wrapper.replace('.clk(clk)', '.clk(rst)')):
            with self.assertRaises((AssertionError,IndexError)):wrapper_ports(bad)
        for name in ('n2l_rom_shell_fixture','n2l_g2_composed_fixture'):
            source = (root/f'src/nand2linux/dv/platform/{name}.sv').read_text()
            for pin in ('clk','data'): self.assertIn(f".dv_ps2_{pin}(1'b1)", ''.join(source.split()))
