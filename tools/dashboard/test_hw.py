"""Independent Quartus fixtures; no Quartus/network/device required."""
import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).parent))
from hw_data import HWStore, parse_reports, select_rows, inside, discover, report_files, report_identity, stage_files
from hw_extract import Extraction, tcl

FIT = '''; Fitter Resource Utilization by Entity ;
; Compilation Hierarchy Node ; Logic Cells ; Dedicated Logic Registers ; Memory Bits ; M9Ks ; Full Hierarchy Name ;
; |top ; 100 (10) ; 20 (2) ; 8192 ; 2 ; |top ;
; |ram ; 90 (90) ; 18 (18) ; 8192 ; 2 ; |top|unit:ram ;

; Fitter RAM Summary ;
; Name ; Type ; Mode ; Clock Mode ; Port A Depth ; Port A Width ; Size ; M9Ks ; MIF ;
; unit:ram|mem ; M9K ; Simple Dual Port ; Single Clock ; 1024 ; 8 ; 8192 ; 2 ; init.mif ;

; Fitter Resource Usage Summary ;
; Resource ; Usage ;
; M9Ks ; 2 / 182 ( 1 % ) ;
'''
TIMING = '''Type  : Slow 1200mV 85C Model Setup 'clk_a'
Slack : -0.500
TNS   : -1.000

Type  : Fast 1200mV 0C Model Hold 'clk_b'
Slack : 0.118
TNS   : 0.000
'''
PATH = '''Path #1: Setup slack is 2.125
; Path information ;
; Info ; Value ;
; From Node ; unit:ram|q[0] ;
; To Node ; output_reg ;
; Launch Clock ; clk_a ;
; Latch Clock ; clk_b ;

; Data Path ;
; Increment ; Total ; Element ;
; 0.100 ; 0.100 ; ram Q ;
; 0.225 ; 0.325 ; route ;
'''


class DataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name,text in [('chip.fit.rpt',FIT), ('chip.sta.summary',TIMING), ('paths_slow_85_setup.rpt','\n'+PATH+'\n'), ('chip.fit.summary','Total logic elements : 100 / 1000 ( 10 % )\nTotal PLLs : 1 / 4 ( 25 % )')]:
            (self.root / name).write_text(text)

    def test_evidence_resources_hierarchy_ram_timing_details(self):
        data = parse_reports(report_files(self.root), 'sta')
        self.assertEqual(data['resources']['Total logic elements']['used'],100)
        self.assertEqual(data['resources']['M9Ks']['available'],182)
        self.assertEqual(len(data['Hierarchy']),2)
        self.assertEqual(data['Hierarchy'][0]['logic own'],10)
        self.assertIsNone(data['Hierarchy'][0]['M9Ks own'])
        self.assertEqual(data['RAMs'][0]['width'],8)
        paths = [r for r in data['Timing'] if r['kind']=='sample path']
        self.assertEqual(len(paths),1)
        self.assertEqual(paths[0]['slack'],2.125)
        self.assertEqual(paths[0]['launch clock'],'clk_a')
        self.assertIn('0.225',paths[0]['detail'])
        summaries = [r for r in data['Timing'] if r['kind']=='clock summary']
        self.assertEqual([r['slack'] for r in summaries],[-.5,.118])
        self.assertEqual(summaries[0]['corner'],'slow_85')

    def test_filter_subtree_direction_and_numeric_sort(self):
        rows = [{'from':'unit:ram|q','to':'out','slack':12}, {'from':'external','to':'unit:ram|d','slack':-2}, {'from':'unit:ram|q','to':'unit:ram|d','slack':.2}, {'from':'unit:ramble','to':'out','slack':None}]
        self.assertEqual(len(select_rows(rows,subtree='top|unit:ram')),3)
        self.assertEqual(select_rows(rows,subtree='top|unit:ram',direction='incoming')[0]['slack'],-2)
        self.assertEqual(select_rows(rows,subtree='top|unit:ram',direction='internal')[0]['slack'],.2)
        self.assertEqual([r['slack'] for r in select_rows(rows,column='slack',minimum='0',sort='slack',reverse=True)],[12,.2])
        self.assertFalse(inside('unit:ramble','top|unit:ram'))

    def test_stage_and_duplicate_panels(self):
        (self.root / 'panel_1.rpt').write_text(FIT)
        (self.root / 'chip.map.rpt').write_text(FIT.replace('Fitter','Analysis & Synthesis').replace('100 (10)','999 (999)'))
        data = parse_reports(report_files(self.root),'fit')
        self.assertEqual(len(data['Hierarchy']),2)
        self.assertEqual(data['Hierarchy'][0]['logic'],100)
        self.assertEqual(len(data['RAMs']),1)
        self.assertFalse(any('fit' in p.name for p in stage_files(report_files(self.root),'map')))

    def test_compiled_changes_and_persisted_stages_export(self):
        (self.root/'db').mkdir()
        database = self.root/'db/chip.db'
        database.write_bytes(b'old database')
        with patch('hw_data.checkouts',return_value=[]):
            first = discover(self.root,[self.root])[0]
            database.write_bytes(b'new database')
            second = discover(self.root,[self.root])[0]
        self.assertNotEqual(first['identity'],second['identity'])
        store = HWStore(self.root,self.root/'saved')
        a = store.save(first,parse_reports(report_files(self.root),'fit'))
        b = store.save(first,parse_reports(report_files(self.root),'sta'))
        self.assertNotEqual(a['key'],b['key'])
        exported = store.export([{'slack':-2},{'slack':1}],b,'csv')
        with exported.open() as f:
            self.assertEqual([r['slack'] for r in csv.DictReader(f)],['-2','1'])
        self.assertEqual(len(store.snapshots()),2)

    def test_tcl_scope_no_build_commands(self):
        script = tcl('chip')
        self.assertIn('-npaths 20 -detail full_path',script)
        self.assertIn('setup hold recovery removal',script)
        self.assertNotIn('execute_flow',script)
        self.assertNotIn('execute_module',script)
        with self.assertRaises(ValueError):
            tcl('bad;project')


if __name__ == '__main__':
    unittest.main()

class ExtractionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.stage=self.root/'stage'
        self.stage.mkdir()
        (self.stage/'chip.qpf').write_text('PROJECT_REVISION = "chip"')
        (self.stage/'chip.qsf').write_text('set_global_assignment -name FAMILY "MAX 10"')
        (self.stage/'db').mkdir()
        (self.stage/'db/chip.db').write_text('compiled fixture')
        self.tool=self.root/'quartus_sta'
        self.tool.write_text('#!/usr/bin/env python3\nimport sys\nfrom pathlib import Path\nif "--version" in sys.argv:\n print("Synthetic report-only tool v1")\nelse:\n print("REPORT PROGRESS",flush=True)\n p=Path("hw_reports");p.mkdir()\n (p/"complete.txt").write_text("done")\n (p/"unsupported.txt").write_text("")\n (p/"panel.rpt").write_text("; Fitter Resource Usage Summary ;\\n; Resource ; Usage ;\\n; M9Ks ; 2 / 182 ( 1 % ) ;\\n")\n')
        self.tool.chmod(0o755)
        self.store=HWStore(self.root,self.root/'saved')
        self.run=dict(id='test',identity='reports-v1',folder=str(self.stage),stages=['sta'],modified=1,project='demo')

    def plan(self):
        from hw_extract import preview
        return preview(self.run,self.store,self.root/'attempts',self.tool)

    def test_success_isolated_original_unchanged_reuse_and_logs(self):
        plan=self.plan()
        before=report_identity(map(Path,plan['inputs']))
        job=Extraction(plan,self.store)
        data=job.run()
        self.assertEqual(data['resources']['M9Ks']['used'],2)
        self.assertEqual(report_identity(map(Path,plan['inputs'])),before)
        self.assertFalse((self.stage/'hw_reports').exists())
        self.assertIn('REPORT PROGRESS',(Path(plan['output'])/'tool.log').read_text())
        self.assertFalse((self.store.path/'extraction-owner.json').exists())
        second=Extraction(self.plan(),self.store)
        with patch('hw_extract.subprocess.Popen',side_effect=AssertionError('must not relaunch')):
            self.assertEqual(second.run(),data)
        self.assertIn('reused',second.message)

    def test_changed_preview_and_cancel_during_copy_never_launch(self):
        plan=self.plan()
        (self.stage/'db/chip.db').write_text('changed')
        with self.assertRaisesRegex(ValueError,'changed'):
            Extraction(plan,self.store).run()
        job=Extraction(self.plan(),self.store)
        import shutil
        copy=shutil.copy2
        def cancel_copy(a,b):
            result=copy(a,b)
            job.cancel()
            return result
        with patch('hw_extract.shutil.copy2',side_effect=cancel_copy), patch('hw_extract.subprocess.Popen',side_effect=AssertionError('must not launch')):
            with self.assertRaises((InterruptedError,shutil.Error)):
                job.run()
        self.assertEqual(job.state,'cancelled')
        self.assertEqual(self.store.snapshots(),[])

    def test_failure_cannot_replace_completed_and_unknown_blocks(self):
        plan=self.plan()
        Extraction(plan,self.store).run()
        before=[s['key'] for s in self.store.snapshots()]
        self.tool.write_text('#!/bin/sh\nif [ "$1" = "--version" ]; then echo fixture2; else exit 3; fi\n')
        with self.assertRaisesRegex(RuntimeError,'extraction failed'):
            Extraction(self.plan(),self.store).run()
        self.assertEqual([s['key'] for s in self.store.snapshots()],before)
        (self.store.path/'extraction-owner.json').write_text('{}')
        with self.assertRaisesRegex(ValueError,'Unresolved'):
            Extraction(self.plan(),self.store).run()

class ProjectDiscoveryTests(unittest.TestCase):
    def test_recorded_identity_maps_cfg_and_unknown_is_unassigned(self):
        from hw_data import recorded_project,project_names
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            cfg=root/'src/nand2doom/cfg'
            cfg.mkdir(parents=True)
            (cfg/'quartus.json').write_text('{"project":"n2d_de10_lite","top":"n2d_de10_lite"}')
            folder=root/'workdir/reports'
            folder.mkdir(parents=True)
            report=folder/'chip.fit.summary'
            report.write_text('Top-level Entity Name : n2d_de10_lite\n')
            self.assertEqual(recorded_project(folder,[report],project_names(root)),'nand2doom')
            report.write_text('Top-level Entity Name : unknown_historical_top\n')
            self.assertEqual(recorded_project(folder,[report],project_names(root)),'Unassigned')

class RetentionTests(unittest.TestCase):
    def test_main_store_survives_original_and_issue_worktree_removal(self):
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            main=Path(tmp)/'main'
            issue=main/'worktrees/issue'
            issue.mkdir(parents=True)
            with patch('hw_data.checkouts',return_value=[main,issue]):
                store=HWStore(issue)
            store.save({'id':'retained','identity':'original','modified':1}, {'stage':'fit','Summary':[{'metric':'M9Ks','used':2}]})
            shutil.rmtree(issue)
            with patch('hw_data.checkouts',return_value=[main]):
                reopened=HWStore(main)
            self.assertEqual(reopened.path,store.path)
            self.assertEqual(reopened.snapshots()[0]['data']['Summary'][0]['used'],2)

class InputBoundaryTests(unittest.TestCase):
    """Real fixture runner, with mutations at preview/copy/execution boundaries."""
    setUp = ExtractionTests.setUp
    plan = ExtractionTests.plan

    def test_added_and_deleted_inputs_after_preview_reject_before_launch(self):
        for operation in ('add','delete'):
            with self.subTest(operation=operation):
                plan=self.plan()
                path=self.stage/'db/late.db' if operation=='add' else self.stage/'db/chip.db'
                if operation=='add':
                    path.write_text('not in preview')
                else:
                    path.unlink()
                with patch('hw_extract.subprocess.Popen',side_effect=AssertionError('must not launch')):
                    with self.assertRaisesRegex(ValueError,'changed'):
                        Extraction(plan,self.store).run()
                self.assertEqual(self.store.snapshots(),[])
                if operation=='add':
                    path.unlink()
                else:
                    path.write_text('compiled fixture')

    def test_stale_cached_preview_rejects_and_preserves_completed(self):
        Extraction(self.plan(),self.store).run()
        saved=self.store.snapshots()
        original_tool=self.tool.read_bytes()
        for operation in ('add','remove','modify','tool'):
            with self.subTest(operation=operation):
                stale=self.plan()
                if operation=='add':
                    (self.stage/'db/late.db').write_text('added after preview')
                elif operation=='remove':
                    (self.stage/'db/chip.db').unlink()
                elif operation=='modify':
                    (self.stage/'db/chip.db').write_text('changed after preview')
                else:
                    self.tool.write_bytes(original_tool+b'\n# tool changed after preview\n')
                with patch('hw_extract.subprocess.Popen',side_effect=AssertionError('must not launch')):
                    with self.assertRaisesRegex(ValueError,'changed'):
                        Extraction(stale,self.store).run()
                self.assertEqual(self.store.snapshots(),saved)
                (self.stage/'db/late.db').unlink(missing_ok=True)
                (self.stage/'db/chip.db').write_text('compiled fixture')
                self.tool.write_bytes(original_tool)

    def test_altered_isolated_copy_rejects_before_tool_and_preserves_completed(self):
        import shutil
        Extraction(self.plan(),self.store).run()
        saved=self.store.snapshots()
        # New input identity requests a new extraction rather than cache reuse.
        (self.stage/'db/chip.db').write_text('new compiled revision')
        copy=shutil.copy2
        for operation in ('modify','add','remove'):
            with self.subTest(operation=operation):
                plan=self.plan()
                def alter_copy(source,target):
                    result=copy(source,target)
                    if Path(source).name=='chip.db':
                        if operation=='modify':
                            Path(target).write_text('copy differs from recorded source')
                        elif operation=='add':
                            Path(target).with_name('late.db').write_text('unrecorded copy member')
                        else:
                            Path(target).unlink()
                    return result
                with patch('hw_extract.shutil.copy2',side_effect=alter_copy), patch('hw_extract.subprocess.Popen',side_effect=AssertionError('must not launch')):
                    with self.assertRaisesRegex(ValueError,'changed'):
                        Extraction(plan,self.store).run()
                self.assertEqual(self.store.snapshots(),saved)
                self.assertFalse((self.store.path/'extraction-owner.json').exists())

    def test_added_input_during_tool_execution_rejects_publication(self):
        Extraction(self.plan(),self.store).run()
        saved=self.store.snapshots()
        reports=list((self.store.path/'reports').iterdir())
        # Version2 forces a new extraction, whose harmless fixture changes source.
        script=self.tool.read_text().replace('tool v1','tool v2')
        script += f"\nif '--version' not in sys.argv:\n Path({str(self.stage/'db/late.db')!r}).write_text('added during tool execution')\n"
        self.tool.write_text(script)
        with self.assertRaisesRegex(ValueError,'changed'):
            Extraction(self.plan(),self.store).run()
        self.assertEqual(self.store.snapshots(),saved)
        self.assertEqual(list((self.store.path/'reports').iterdir()),reports)
        self.assertFalse((self.store.path/'extraction-owner.json').exists())

    def test_early_validation_lock_guard_and_cancel_have_visible_terminal_state(self):
        import fcntl
        Extraction(self.plan(),self.store).run()
        saved=self.store.snapshots()
        job=Extraction(self.plan(),self.store)
        job.cancel()
        with self.assertRaises(InterruptedError):
            job.run()
        self.assertEqual(job.state,'cancelled')
        self.assertIn('cancelled',job.message)
        guard=self.store.path/'extraction-owner.json'
        guard.write_text('{}')
        job=Extraction(self.plan(),self.store)
        with self.assertRaises(ValueError):
            job.run()
        self.assertEqual(job.state,'failed')
        self.assertIn('Unresolved',job.message)
        guard.unlink()
        with (self.store.path/'extraction.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            job=Extraction(self.plan(),self.store)
            with self.assertRaises(ValueError):
                job.run()
            self.assertEqual(job.state,'failed')
            self.assertIn('active',job.message)
        job=Extraction(self.plan(),self.store)
        (self.stage/'db/chip.db').write_text('stale preview')
        with self.assertRaises(ValueError):
            job.run()
        self.assertEqual(job.state,'failed')
        self.assertIn('changed',job.message)
        self.assertEqual(self.store.snapshots(),saved)


class DefaultToolTests(unittest.TestCase):
    """quartus_sta discovery prefers native installs; Windows is the WSL2 fallback."""

    def test_order_quartus_bin_path_native_windows(self):
        import hw_extract
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bin_dir, path_dir = root / 'qbin', root / 'pathbin'
            for directory in (bin_dir, path_dir):
                directory.mkdir()
                (directory / 'quartus_sta').write_text('#!/bin/sh\n')
                (directory / 'quartus_sta').chmod(0o755)
            native, windows = root / 'native_sta', root / 'windows_sta.exe'
            native.write_text(''); windows.write_text('')
            with patch.object(hw_extract, 'NATIVE_TOOL', str(native)), \
                    patch.object(hw_extract, 'WINDOWS_TOOL', str(windows)):
                env = {'QUARTUS_BIN': str(bin_dir), 'PATH': str(path_dir)}
                self.assertEqual(hw_extract.default_tool(env), str(bin_dir / 'quartus_sta'))
                self.assertEqual(hw_extract.default_tool({'PATH': str(path_dir)}), str(path_dir / 'quartus_sta'))
                self.assertEqual(hw_extract.default_tool({'PATH': str(root / 'none')}), str(native))
                native.unlink()
                self.assertEqual(hw_extract.default_tool({'PATH': str(root / 'none')}), str(windows))
                windows.unlink()
                self.assertEqual(hw_extract.default_tool({'PATH': str(root / 'none')}), str(native))
