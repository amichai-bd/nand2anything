"""Host-only composed ownership adversaries; synthetic traces are not RTL proof."""
import copy
import hashlib
import json
from pathlib import Path
import re
import unittest
from src.nand2linux.tools.tests.test_split_dq_compatibility import check_legacy_body, check_soc_controls
from .g2_composed_program import BASE,DATA,STORES,SIGNATURE,STORE_VALUE,program
from .g2_composed_oracle import FIELDS,check

def check_registry_sources(sources):
    # Preserve the exact split-DQ and idle-JTAG subjects at their source boundaries.
    check_soc_controls(sources, 'src/nand2linux/dv/platform/n2l_g2_composed_lint.v')
    assert sources[-1] == 'src/nand2linux/dv/platform/n2l_g2_composed_fixture.sv'


def positive():
    words,n=program()
    timing={pc:20+10*((pc-BASE)//4) for pc in range(BASE,n['stop']+4,4)}
    rows=[dict.fromkeys(FIELDS,0) for _ in range(timing[n['stop']]+1)]
    for cycle,row in enumerate(rows):row['cycle']=cycle
    records=[]
    for pc,cycle in timing.items():
        if pc==n['poison']:continue
        r=dict(pc=pc,instruction=words[(pc-BASE)//4],trap=0,rf_write_en=0,rf_data=0,
               rf_rd=(words[(pc-BASE)//4]>>7)&31,
               mem_valid=0,mem_write=0,mem_addr=0,mem_wdata=0,mem_byte_en=0)
        records.append((cycle,r))
    by_pc={r['pc']:r for _,r in records}
    for name,value in [('cold_amo',7),('atomic_readback',16),('separator',1),
                       ('stores_readback',STORE_VALUE),('lr',16),('sc_after_store',9),('after_failed_sc',16)]:
        by_pc[n[name]].update(rf_write_en=1,rf_data=value)
    effects=[('cold_amo',True,DATA,16),('atomic_readback',False,DATA,0),
             ('store_a',True,STORES,STORE_VALUE),('store_b',True,STORES,STORE_VALUE),
             ('stores_readback',False,STORES,0),('lr',False,DATA,0),
             ('clear_store',True,STORES+4,STORE_VALUE),('after_failed_sc',False,DATA,0),
             ('signature',True,SIGNATURE,0x600d0060)]
    for name,write,address,value in effects:
        by_pc[n[name]].update(mem_valid=1,mem_write=int(write),mem_addr=address,mem_wdata=value,mem_byte_en=15)
        cycle=timing[n[name]]-3
        rows[cycle].update(cache_accept=1,cache_ready=1,cache_write=int(write),
            request_address=address,request_data=value,request_mask=15,
            execute_pc=n[name],slot_pc=n[name],atomic_request=int(name in ('cold_amo','lr')),
            reservation_clear=int(name=='clear_store'))
    rows[timing[n['cold_amo']]-4].update(cache_accept=1,cache_ready=1,
        request_address=DATA,execute_pc=n['cold_amo'],atomic_request=1)
    for name in ('cold_amo','lr','sc_after_store'):
        rows[timing[n[name]]-5].update(atomic_start=1,data_ready=1,execute_pc=n[name])
    rows[timing[n['cold_amo']]-7].update(lookup_atomic=1,execute_pc=n['cold_amo'])
    rows[timing[n['redirect']]-2].update(redirect=1,data_busy=1,execute_pc=n['redirect'])
    return rows,records

class Composed(unittest.TestCase):
    def test_positive_and_nonzero_sc_not_exact_one(self):
        rows,records=positive()
        self.assertEqual(check(rows,records)['accepted'],10)
        n=program()[1]
        next(r for _,r in records if r['pc']==n['sc_after_store'])['rf_data']=0xffffffff
        check(rows,records)
    def test_each_accepted_request_ownership_data_and_duplicates(self):
        rows,records=positive()
        for index,row in enumerate(rows):
            if not row['cache_accept']:continue
            for field,value in [('cache_ready',0),('memory_hold',1),('request_address',row['request_address']^4),
                                ('execute_pc' if row['atomic_request'] else 'slot_pc',0)]:
                bad=copy.deepcopy(rows);bad[index][field]=value
                with self.subTest(index=index,field=field),self.assertRaises(AssertionError):check(bad,records)
            if row['cache_write']:
                bad=copy.deepcopy(rows);bad[index]['request_data']^=1
                with self.assertRaises(AssertionError):check(bad,records)
                bad=copy.deepcopy(rows);bad[index]['request_mask']=7
                with self.assertRaises(AssertionError):check(bad,records)
            bad=copy.deepcopy(rows);bad[index]['cache_accept']=0
            with self.assertRaises(AssertionError):check(bad,records)
            bad=copy.deepcopy(rows);bad[index+1]=dict(row,cycle=index+1)
            with self.assertRaises(AssertionError):check(bad,records)
    def test_cold_start_and_busy_redirect_mandatory(self):
        rows,records=positive()
        for select,field,value in [(lambda r:r['atomic_start'],'data_ready',0),
                                  (lambda r:r['lookup_atomic'],'atomic_request',1),
                                  (lambda r:r['redirect'],'data_busy',0),
                                  (lambda r:r['reservation_clear'],'reservation_clear',0)]:
            bad=copy.deepcopy(rows)
            for row in bad:
                if select(row):row[field]=value
            with self.assertRaises(AssertionError):check(bad,records)
        bad=copy.deepcopy(rows)
        for row in bad:row['lookup_atomic']=0
        with self.assertRaises(AssertionError):check(bad,records)
    def test_lr_reservation_precedes_clear(self):
        rows,records=positive();n=program()[1]
        clear=next(r for r in rows if r['reservation_clear'])['cycle']
        def retire_lr_at(cycle):
            out=[(cycle if r['pc']==n['lr'] else c,r) for c,r in copy.deepcopy(records)]
            return sorted(out,key=lambda e:e[0])
        # The LR may retire on the clearing store's own edge, never after it.
        check(rows,retire_lr_at(clear))
        with self.assertRaises(AssertionError):check(rows,retire_lr_at(clear+1))
    def test_poison_duplicate_stale_retirement(self):
        rows,records=positive();n=program()[1]
        for name,field,value in [('sc_after_store','rf_data',0),('store_b','mem_wdata',0),
                                ('cold_amo','rf_data',16),('atomic_readback','mem_addr',STORES),
                                ('store_a','instruction',0)]:
            bad=copy.deepcopy(records)
            next(r for _,r in bad if r['pc']==n[name])[field]=value
            with self.assertRaises(AssertionError):check(rows,bad)
        with self.assertRaises(AssertionError):check(rows,records+records[-1:])
        with self.assertRaises(AssertionError):check(rows,records[:-1])
        bad=copy.deepcopy(records)
        bad[0][1]['pc']=n['poison']
        with self.assertRaises(AssertionError):check(rows,bad)
    def test_every_result_destination_is_instruction_bound(self):
        rows,records=positive()
        writes=[i for i,(_,r) in enumerate(records) if r['rf_write_en']]
        self.assertEqual(len(writes),7)
        for index in writes:
            for wrong in (0,records[index][1]['rf_rd']^1):
                bad=copy.deepcopy(records);bad[index][1]['rf_rd']=wrong
                with self.subTest(index=index,rd=wrong),self.assertRaises(AssertionError):
                    check(rows,bad)
        bad=copy.deepcopy(records)
        for _,r in bad:
            if r['rf_write_en']:r['rf_rd']=0
        with self.assertRaises(AssertionError):check(rows,bad)
    def test_literal_image_and_no_reset_sc_confounder_claim(self):
        words,n=program()
        self.assertEqual(words[(n['store_a']-BASE)//4],words[(n['store_b']-BASE)//4])
        self.assertEqual(words[(n['cold_amo']-BASE)//4],0x0054252f)
        self.assertEqual(words[(DATA-BASE)//4],7)
        self.assertLess(n['stop'],BASE+0x400)
    def test_source_binding_and_registry(self):
        root=Path(__file__).resolve().parents[4]
        # Keep the historical body guard; only legacy split-DQ port sinks differ.
        fixture_path='src/nand2linux/dv/platform/n2l_halt_fixture.sv'
        check_legacy_body(fixture_path, (root/fixture_path).read_bytes())
        pins={
            'src/nand2linux/rtl/ls/n2l_ma.sv': 'f6280961f8f6ae4c4ae821aacbfa8e5048f7191287f609dbe772f3bc97d830db',
            'src/nand2linux/rtl/core/n2l_ctrl.sv': '36e628dd281b448ec67bbed833950434ca05501f70aa6933020155d08b7ff3b7',
            'src/nand2linux/rtl/ls/n2l_dcache.sv': '6228de22fec4ce5191dc6b77ead8d1ca44f499f6a98861b986e1589a247488c4',
        }
        for path,digest in pins.items():
            self.assertEqual(hashlib.sha256((root/path).read_bytes()).hexdigest(),digest,path)
        fixture=(root/'src/nand2linux/dv/platform/n2l_g2_composed_fixture.sv').read_text()
        for text in ['u_rv_dcache.core_issue && cache_ready',
                     'u_rv_cpu.ma_ctrl_Q102H.atomic_req_valid_Q102H',
                     '!u_platform.u_n2l_soc.u_rv_cpu.atomic_busy_Q102H',
                     'u_rv_cpu.pc_Q102H','u_rv_cpu.pc_Q103H',
                     'u_rv_cpu.if_ctrl.sel_next_pc_branch_target_Q102H']:
            self.assertIn(text,fixture)
        self.assertNotIn('force ',fixture)
        self.assertNotIn('backend_wait',fixture)
        t=json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']['n2l_g2_composed']
        self.assertEqual((t['clock_hz'],t['max_cycles'],t['timeout_seconds'],t['default_seed']),(25000000,26500,120,85))
        check_registry_sources(t['sources'])

    def test_registry_rejects_missing_duplicate_extra_or_moved_controls(self):
        root=Path(__file__).resolve().parents[4]
        sources=json.loads((root/'src/nand2linux/cfg/targets.json').read_text())['targets']['n2l_g2_composed']['sources']
        controls=[p for p in sources if p.endswith('_lint.v')]
        for control in controls:
            for bad in ([p for p in sources if p != control], sources+[control],
                        sources+['foreign_lint.v']):
                with self.subTest(control=control),self.assertRaises(AssertionError):
                    check_registry_sources(bad)
        for control in controls[1:]:
            moved=sources.copy(); moved.insert(1,moved.pop(moved.index(control)))
            with self.subTest(moved=control),self.assertRaises(AssertionError):
                check_registry_sources(moved)
        with self.assertRaises(AssertionError):check_registry_sources(sources[1:]+sources[:1])

    def test_passive_child_sinks_have_exact_port_types(self):
        root=Path(__file__).resolve().parents[4]
        child=(root/'src/nand2linux/dv/platform/n2l_halt_fixture.sv').read_text().split(') (',1)[1].split(');',1)[0]
        child=re.sub(r'//[^\n]*','',child)
        types={}
        for part in re.split(r'\b(?:input|output)\b',child)[1:]:
            match=re.match(r'\s*((?:logic|bit|int|n2l_pkg::t_retire)\s*(?:\[[^\]]+\])?)\s*(.*)',part,re.S)
            for name in match[2].strip(' \n,').split(','):
                types[name.strip()]=' '.join(match[1].split())
        source=(root/'src/nand2linux/dv/platform/n2l_g2_composed_fixture.sv').read_text()
        def validate(text):
            assert not re.search(r'\.\w+\(\)',text)
            sinks=re.findall(r'\.(\w+)\(unused_(\w+)\)',text)
            assert len(sinks)==55
            assert types['perf_events']=='logic [11:0]'
            assert types['csr_observe']=='logic [69:0]'
            assert types['warm_drain_sample']=='logic [16:0]'
            for port,name in sinks:
                assert port==name
                assert types[port]+' unused_'+name+';' in text
        validate(source)
        for bad in (source.replace('logic [11:0] unused_perf_events;', 'logic [10:0] unused_perf_events;'),
                    source.replace('.tx_valid(unused_tx_valid)','.tx_valid()'),
                    source.replace('logic unused_tx_valid;','int unused_tx_valid;'),
                    source.replace('.tx_valid(unused_tx_valid)','.tx_valid(unused_tx_byte)'),
                    source.replace('logic [69:0] unused_csr_observe;', 'logic [68:0] unused_csr_observe;'),
                    source.replace('logic [16:0] unused_warm_drain_sample;', 'logic [15:0] unused_warm_drain_sample;'),
                    source.replace('.csr_observe(unused_csr_observe)', '.csr_observe()')):
            with self.assertRaises(AssertionError):validate(bad)

if __name__=='__main__':unittest.main()
