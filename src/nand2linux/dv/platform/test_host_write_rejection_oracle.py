"""Host-only adversaries; synthetic observations are not executed RTL proof."""
import ast
import asyncio
import json
import re
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from pathlib import Path
from src.nand2linux.tools.tests.test_split_dq_compatibility import check_soc_controls
from .host_write_rejection import BASE, WORD, INITIAL, FINAL, POISON, UNMAPPED, program, check

ROOT = Path(__file__).resolve().parents[4]


def example():
    words, labels = program()
    rows = [dict(pc=BASE+4*i, instruction=w, trap=0, rf_write_en=0, rf_rd=0,
                 rf_data=0, mem_valid=0, mem_write=0, mem_addr=0, mem_byte_en=0,
                 mem_wdata=0, mem_rdata=0, cycle=i+1 if i<5 else 200+i)
            for i,w in enumerate(words)]
    for name, rd, val in [('lr',7,INITIAL), ('sc',9,0), ('load',10,FINAL)]:
        rows[(labels[name]-BASE)//4].update(rf_write_en=1,rf_rd=rd,rf_data=val)
    for name, wr, val in [('store',1,INITIAL), ('lr',0,INITIAL), ('sc',1,FINAL), ('load',0,FINAL)]:
        r = rows[(labels[name]-BASE)//4]
        r.update(mem_valid=1,mem_write=wr,mem_addr=WORD,mem_byte_en=15)
        r['mem_wdata' if wr else 'mem_rdata'] = val
    calls=[]
    def call(cmd, addr=WORD, mask=15, status=1, value=INITIAL):
        calls.append(dict(cmd=cmd,address=addr,mask=mask,status=status,value=value,
                          data=POISON,cycle=11+len(calls),reservation_before=1,reservation_after=1))
    call(1)
    for mask in range(16):
        call(2,mask=mask,status=2);call(1)
    call(1,UNMAPPED,status=2);call(2,UNMAPPED,status=2)
    call(1,value=FINAL);calls[-1]['cycle']=300
    return dict(retire=rows,host=calls,held=dict(cycle=10,halted=1,reservation=1),released=100,cycles=310)


class OracleTests(unittest.TestCase):
    def test_actual_preedge_collector(self):
        # Execute the actual Driver class with phase triggers, not a copied
        # sampling implementation. The record disappears after the edge.
        source=ROOT/'src/nand2linux/dv/platform/test_host_write_rejection.py'
        node=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.ClassDef))
        for increment in (1,0,2):
            d=SimpleNamespace(clk=0,retire_count=SimpleNamespace(value=0),
                              retire_valid=SimpleNamespace(value=1))
            for name in ('host_status','host_read_data','host_cmd','host_address','host_data','host_mask','warm_live','halted'):
                setattr(d,name,SimpleNamespace(value=0))
            d.host_status.value=1;d.host_read_data.value=INITIAL
            offer=dict(pc=BASE,instruction=program()[0][0],trap=0)
            class Trigger:
                def __init__(self, action=lambda:None):self.action=action
                def __await__(self):
                    self.action()
                    yield from ()
            def rising(_):
                def commit():
                    d.retire_count.value+=increment;d.retire_valid.value=0
                    d.host_status.value=0;d.host_read_data.value=POISON
                    offer['pc']=0xBAD
                return Trigger(commit)
            namespace=dict(FallingEdge=lambda _:Trigger(),RisingEdge=rising,
                           Timer=lambda *a,**kw:Trigger(),ReadOnly=lambda:Trigger(),
                           retire=lambda _:dict(offer),POISON=POISON)
            exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),'exec'),namespace)
            driver=namespace['Driver'](d)
            if increment==1:
                row=asyncio.run(driver.edge())
                self.assertEqual(row['pc'],BASE)
                self.assertEqual(driver.rows[0]['pc'],BASE)
                self.assertEqual(driver.host_sample['pre'],dict(status=1,value=INITIAL))
                self.assertEqual(driver.host_sample['post'],dict(status=0,value=POISON))
            else:
                with self.assertRaises(AssertionError):asyncio.run(driver.edge())

    def test_actual_host_read_wait_and_single_request(self):
        source=ROOT/'src/nand2linux/dv/platform/test_host_write_rejection.py'
        node=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.ClassDef))
        namespace=dict(POISON=POISON)
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),'exec'),namespace)
        # Initially blocked admission, then a single probe. Both legal response
        # phases carry their own data; poisoned other-phase data must not win.
        for phase,cmd in [('pre',1),('post',1),('pre',2),('post',2),('invalid',1),('conflict',1)]:
            d=SimpleNamespace()
            driver=namespace['Driver'](d);drives=[];offered=[];command=[0]
            async def halted(_):pass
            async def drive(**values):
                drives.append(values);command[0]=values['host_cmd']
            async def edge():
                offered.append(command[0]);driver.cycles+=1
                sample={k:dict(status=0,value=POISON) for k in ('pre','post')}
                if driver.cycles==3:
                    if phase=='invalid':sample['post']['status']=3
                    elif phase=='conflict':
                        sample['pre']=dict(status=1,value=INITIAL)
                        sample['post']=dict(status=1,value=POISON)
                    else:sample[phase]=dict(status=1 if cmd==1 else 2,value=INITIAL)
                driver.host_sample=sample
            driver.halted=halted;driver.drive=drive;driver.edge=edge;driver.reservation=lambda:1
            if phase in ('pre','post'):
                asyncio.run(driver.host(cmd,WORD))
                self.assertEqual(driver.calls[0]['value'],INITIAL)
                self.assertEqual(driver.cycles,3)
                self.assertEqual(command[0],0)
                self.assertEqual(offered,[1,1,1] if cmd==1 else [2,0,0])
            else:
                with self.assertRaises(AssertionError):asyncio.run(driver.host(cmd,WORD))
            self.assertEqual(sum(v['host_cmd']!=0 for v in drives),1)

    def test_pending_prevents_duplicate_probe_binding(self):
        text=(ROOT/'src/nand2linux/rtl/ls/n2l_dcache.sv').read_text()
        self.assertIn('host_rd_req.rd_en && !host_pending_Q1H && !core_issue',text)
        self.assertIn('(host_issue || host_bypass_issue) ? 1\'b1 : (host_rd_done ? 1\'b0 : host_pending_Q1H)',text)

    def test_actual_release_requires_consuming_idle_edge(self):
        source=ROOT/'src/nand2linux/dv/platform/test_host_write_rejection.py'
        node=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.ClassDef))
        namespace={}
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(source),'exec'),namespace)
        for bad in (None,'deferred_deposit','immediate','request','response','unhalted','reservation','sc'):
            with self.subTest(bad=bad):
                # A real cocotb deposit can leave the old command readable
                # until the next scheduler write phase, before device capture.
                d=SimpleNamespace(host_cmd=SimpleNamespace(value=2 if bad=='deferred_deposit' else 0),halted=SimpleNamespace(value=1),
                                  warm_live=SimpleNamespace(value=1))
                driver=namespace['Driver'](d);driver.cycles=5179
                driver.calls=[dict(cycle=5179)];drives=[]
                async def edge():
                    self.assertTrue(driver.host_active)
                    if bad=='deferred_deposit':
                        self.assertEqual(d.host_cmd.value,2)
                        d.host_cmd.value=0  # scheduler write phase, then sample
                    driver.cycles += 0 if bad=='immediate' else 1
                    driver.host_sample=dict(command=dict(cmd=1 if bad=='request' else 0),
                                            post=dict(status=2 if bad=='response' else 0))
                    if bad=='unhalted':d.halted.value=0
                    if bad=='reservation':d.warm_live.value=0
                    if bad=='sc':driver.rows.append(dict(pc=1234))
                async def drive(**values):drives.append(values)
                driver.edge=edge;driver.drive=drive
                if bad in (None,'deferred_deposit'):
                    self.assertEqual(asyncio.run(driver.release_after_host(1234)),5180)
                    self.assertEqual(drives,[dict(halt=0)])
                else:
                    with self.assertRaises(AssertionError):asyncio.run(driver.release_after_host(1234))
                    self.assertEqual(drives,[])

    def test_positive_and_all_masks(self):
        self.assertEqual(check(example()),dict(rejected_masks=16,unchanged_reads=17,error_controls=2,sc_success=1,final=27))
        self.assertEqual([c['mask'] for c in example()['host'] if c['cmd']==2 and c['address']==WORD],list(range(16)))

    def test_bad_host_observations(self):
        for index, key, val in [(1,'status',1),(2,'value',POISON),(1,'reservation_before',0),
                                (1,'reservation_after',0),(1,'mask',1),(0,'status',2),
                                (33,'status',1),(-1,'value',INITIAL),(1,'data',INITIAL)]:
            with self.subTest(index=index,key=key):
                r=example();r['host'][index][key]=val
                with self.assertRaises(AssertionError):check(r)
        r=example();del r['host'][1]
        with self.assertRaises(AssertionError):check(r)

    def test_bad_architectural_effects(self):
        _,labels=program()
        for name,key,val in [('lr','rf_data',0),('lr','rf_write_en',0),('sc','rf_data',1),
                             ('sc','rf_rd',0),('sc','rf_rd',8),('sc','cycle',50),
                             ('sc','mem_wdata',INITIAL),('load','mem_rdata',INITIAL),
                             ('lr','mem_addr',WORD+4),('sc','mem_byte_en',7)]:
            with self.subTest(name=name,key=key):
                r=example();r['retire'][(labels[name]-BASE)//4][key]=val
                with self.assertRaises(AssertionError):check(r)
        for transform in (lambda r:r['retire'].pop(4),lambda r:r.update(released=4),
                          lambda r:r['held'].update(halted=0),lambda r:r.update(cycles=26501)):
            r=example();transform(r)
            with self.assertRaises(AssertionError):check(r)

    def test_product_fail_closed_binding(self):
        bus=(ROOT/'src/nand2linux/rtl/other/n2l_bus.sv').read_text()
        soc=(ROOT/'src/nand2linux/rtl/other/n2l_soc.sv').read_text()
        for s in ["assign host_ram_req.wr_en      = 1'b0;",
                  'assign host_ram_req.lane_wr_en = n2l_pkg::MEM_BYTE_EN_NONE;',
                  "assign host_ram_req.wr_word    = '0;",
                  'host_error_q, host_error_q_next, clk, rst',
                  'host_done_q, host_done_q_next, clk, rst']:
            self.assertIn(s,bus)
        # Match whole assignments, not an allowed prefix that could hide a
        # newly admitted window or a RAM WRITE arm. Whitespace is not policy.
        for name, expected in {
            'host_mapped': '(host_ram && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ)) || '
                           'host_clint || host_plic || host_uart || host_vga || host_warm_reset || '
                           'host_hostwin || host_mailbox',
            'host_admit': 'host_valid && !quiesce && host_mem_req_ready',
            'host_error_q_next': 'host_valid && host_mem_req_ready && !host_mapped',
            'host_done_q_next': 'host_mapped && !host_ram_req.rd_en',
        }.items():
            assignments = re.findall(r'\bassign\s+' + name + r'\s*=\s*([^;]+);', bus)
            self.assertEqual([' '.join(value.split()) for value in assignments], [expected], name)
        self.assertIn('n2l_soc_host_ram_write_unsupported, clk, rst,\n                       host_ram_req.wr_en)',soc)

    def test_target_only_exact_admission(self):
        targets=json.loads((ROOT/'src/nand2linux/cfg/targets.json').read_text())['targets']
        t=targets['n2l_host_write_rejection']
        self.assertEqual(t['sources'][0], 'src/nand2linux/dv/platform/n2l_host_write_rejection_lint.v')
        halt_sources = targets['n2l_halt_regression']['sources']
        self.assertEqual(halt_sources[0], 'src/nand2linux/dv/platform/n2l_halt_lint.v')
        # Replace only the named target-local control, preserving the ordered
        # product/fixture closure and shared split-DQ/JTAG composition diagnostics.
        self.assertEqual(t['sources'][1:], halt_sources[1:])
        check_soc_controls(t['sources'], 'src/nand2linux/dv/platform/n2l_host_write_rejection_lint.v')
        check_soc_controls(halt_sources, 'src/nand2linux/dv/platform/n2l_halt_lint.v')
        self.assertEqual([s for s in t['sources'] if s.endswith('.v')],
                         [s for s in t['sources'] if s.endswith('_lint.v')])
        self.assertEqual((t['top'],t['clock_hz'],t['default_seed'],t['max_cycles'],t['timeout_seconds']),
                         ('n2l_halt_fixture',25000000,85,26500,120))
        self.assertEqual(t['testcase'],'rejected_host_write_preserves_reservation')

    def test_binding_rejects_permission_drift(self):
        bus_path = ROOT/'src/nand2linux/rtl/other/n2l_bus.sv'
        bus = bus_path.read_text()
        read_text = Path.read_text
        for old, new in [
            ('host_hostwin || host_mailbox;', 'host_hostwin || host_mailbox || host_ps2;'),
            ('host_hostwin || host_mailbox;', 'host_hostwin;'),
            ('(host_ram && (host_mem_req.cmd == n2l_pkg::MEM_CMD_READ)) ||', 'host_ram ||'),
            ("assign host_ram_req.wr_en      = 1'b0;", "assign host_ram_req.wr_en      = 1'b1;"),
            ('host_valid && !quiesce && host_mem_req_ready;', 'host_valid && host_mem_req_ready;'),
            ('host_valid && host_mem_req_ready && !host_mapped;', 'host_valid && !host_mapped;'),
            ('host_mapped && !host_ram_req.rd_en;', 'host_mapped;'),
        ]:
            with self.subTest(mutation=new):
                self.assertIn(old, bus)
                def mutated(path, *args, **kwargs):
                    return bus.replace(old, new) if path == bus_path else read_text(path, *args, **kwargs)
                with patch.object(Path, 'read_text', mutated):
                    with self.assertRaises(AssertionError):
                        self.test_product_fail_closed_binding()

    def test_admission_rejects_source_drift(self):
        registry = ROOT/'src/nand2linux/cfg/targets.json'
        original = registry.read_text()
        read_text = Path.read_text
        for mutation in ('drop_jtag', 'extra_control', 'replace_control', 'reorder', 'both_drop_jtag',
                         'drop_split', 'both_drop_split', 'duplicate_split', 'both_move_split'):
            with self.subTest(mutation=mutation):
                data = json.loads(original)
                targets = data['targets']
                sources = targets['n2l_host_write_rejection']['sources']
                jtag = 'src/nand2linux/dv/input/n2l_jtag_soc_lint.v'
                if mutation in ('drop_jtag', 'both_drop_jtag'):
                    sources.remove(jtag)
                    if mutation == 'both_drop_jtag':
                        targets['n2l_halt_regression']['sources'].remove(jtag)
                elif mutation in ('drop_split', 'both_drop_split', 'duplicate_split', 'both_move_split'):
                    split = 'src/nand2linux/dv/platform/n2l_split_dq_lint.v'
                    lists = [sources]
                    if mutation.startswith('both_'):
                        lists.append(targets['n2l_halt_regression']['sources'])
                    for paths in lists:
                        if mutation == 'duplicate_split':
                            paths.append(split)
                        else:
                            paths.remove(split)
                            if mutation == 'both_move_split':
                                paths.insert(1, split)
                elif mutation == 'extra_control':
                    sources.append('src/nand2linux/dv/platform/unqualified_lint.v')
                elif mutation == 'replace_control':
                    sources[0] = targets['n2l_halt_regression']['sources'][0]
                else:
                    sources[1], sources[2] = sources[2], sources[1]
                def mutated(path, *args, **kwargs):
                    return json.dumps(data) if path == registry else read_text(path, *args, **kwargs)
                with patch.object(Path, 'read_text', mutated):
                    with self.assertRaises(AssertionError):
                        self.test_target_only_exact_admission()


if __name__ == '__main__':unittest.main()
