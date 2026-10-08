"""Review counterexamples: no devices; synthetic driver flow is never board evidence."""
import base64
import contextlib
import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import struct
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_candidate_slot as gate, n2l_dma_candidate as candidate
from src.nand2linux.tools import n2l_console as core, n2l_console_quartus as quartus
from src.nand2linux.tools.tests import test_n2l_dma_candidate as admission_tests

SLOT = os.environ.get('N2L_CANDIDATE_SLOT')
FIXTURES = candidate.ROOT/'workdir/candidate357v2/synthetic-tests'
FIXTURES.mkdir(parents=True, exist_ok=True)


def driver():
    spec = importlib.util.spec_from_file_location('synthetic_driver_fixture', candidate.ROOT/candidate.IGNORED_SOURCES[0])
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value


class ProgramPhaseTests(unittest.TestCase):
    def run_phase(self, detect, program, timeout=30):
        self.clock = 0.0; self.programs = []; self.detections = []
        with tempfile.TemporaryDirectory(dir=FIXTURES) as tmp:
            root = Path(tmp); sof = root/'n2l_de2_115.sof'; sof.write_bytes(b'synthetic-sof')
            def detection(*args, **kwargs):
                self.detections.append(kwargs['timeout']); self.clock = detect
                return {'cable':'FAKE','chain':[{}],'idcode':'020F70DD'}
            def run(argv, **kwargs):
                self.programs.append(kwargs['timeout']); self.clock += program
                return 0, ['Info (209011): Successfully performed operation(s)']
            with patch.object(quartus.time, 'monotonic', lambda: self.clock), \
                    patch.object(quartus, 'tools', return_value={'quartus_pgm':root/'quartus_pgm'}), \
                    patch.object(quartus, 'detect_fpga', detection), patch.object(quartus, '_run', run):
                return quartus.program(SimpleNamespace(note=lambda _:None,cancel=threading.Event()),
                    sof=sof,cable='FAKE',board='de2_115',idcode='020F70DD',output=root/'receipt',timeout=timeout)

    def test_14detect_15program_uses_one_budget_and_reports_total(self):
        result = self.run_phase(14,15)
        self.assertEqual((result['status'],result['seconds']),('ok',29))
        self.assertEqual(self.detections,[15]); self.assertEqual(self.programs,[16])

    def test_reproduced43_and_exact30_and_late_are_rejected_without_retry(self):
        for duration in (29,16,16.01):
            with self.subTest(duration=duration), self.assertRaisesRegex(RuntimeError,'phase timeout'):
                self.run_phase(14,duration)
            self.assertEqual(len(self.detections),1); self.assertEqual(self.programs,[16])

    def test_clock_rollback_or_nonfinite_detector_prevents_program(self):
        for detect in (-1,float('nan'),float('inf')):
            with self.subTest(detect=detect), self.assertRaisesRegex(RuntimeError,'clock'):
                self.run_phase(detect,1)
            self.assertEqual(self.programs,[])

    def test_invalid_budget_calls_no_device(self):
        for seconds in (True,0,-1,float('nan'),float('inf')):
            with self.subTest(seconds=seconds), self.assertRaises(ValueError):
                self.run_phase(1,1,seconds)
            self.assertEqual((self.detections,self.programs),([],[]))


class SyntheticDriverTests(unittest.TestCase):
    def fixture(self, *, close_fail=False, capture_fail=False, queued=False):
        d = driver(); tmp = tempfile.TemporaryDirectory(dir=FIXTURES); self.addCleanup(tmp.cleanup)
        root = Path(tmp.name); binding = root/'binding'
        (binding/'helper').mkdir(parents=True); (binding/'helper/vga_capture.elf').write_bytes(b'fake-ELF')
        font = bytearray(4096); font[65*16:66*16] = bytes([255])*16
        (binding/'software/buildroot').mkdir(parents=True)
        (binding/'software/buildroot/font-reference.bin').write_bytes(font)
        def artifact(char):
            regs = struct.pack('<4I',1,0xf0,0,0x10081e50)
            sample = regs+bytes([char])*2400+font+regs
            return b'N2LCAP01'+struct.pack('<II4Q',13120,2,0,1,50000001,50000002)+bytes(16)+sample*2
        captures = {name:artifact(char) for name,char in [('a',32),('b',65)]}
        class Session:
            prompt = b'# '
            def __init__(self,t,*,rx,tx,events,nonce):
                self.rx,self.nonce=rx,nonce; self.status=SimpleNamespace(mode='linux')
                self._pending=b'queued' if queued else b'';self._foreground_run=None;self._busy=False
            def cancel(self): pass
            def _guard(self): pass
            def dma_load(self,*a,**kw): return {'synthetic':True}
            def sync_linux(self,*a,**kw): return {'mode':'linux','synthetic':True}
            def upload_workbench(self,*a,**kw): return {'synthetic':True}
            def exec(self,command,budget):
                if '.n2lcap' not in command:return b''
                name='a' if '/a.n2lcap' in command else 'b'
                if command.startswith('( set') and capture_fail: raise ValueError('synthetic original capture failure')
                if command.startswith('wc '):return b'13120\n'
                if command.startswith('sha256sum'):return hashlib.sha256(captures[name]).hexdigest().encode()+b'  -\n'
                if command.startswith('test -c '):
                    marker=f'R{self.nonce}_x'.encode()
                    line=command+"; printf '\\n"+marker.decode()+":%s\\n' \"$?\""
                    self.rx.write(core.expected_echo(self.prompt,line)+base64.encodebytes(captures[name]).replace(b'\n',b'\r\n')+b'\r\n'+marker+b':0\r\n'+self.prompt)
                return b''
            def disconnect(self):
                if close_fail:raise RuntimeError('synthetic unresolved close')
        arguments=dict(profile=str(root/'profile'),binding_root=str(binding),approved_sha256='a'*64,
                       confirmation='b'*64,port='SYNTHETIC',cable='SYNTHETIC',idcode='020F70DD',
                       nonce='e82a7391',output=str(root/'synthetic-no-board-evidence'),whole_seconds=900)
        manifest={'arguments':dict(arguments),'preconditions':{k:'SYNTHETIC fixture; not actual precondition evidence' for k in gate.PRECONDITIONS}}
        admission=candidate.Admission(arguments['profile'],'a'*64,str(binding),500.0,slot_path=str(root/'slot'),slot_sha256='c'*64)
        prepared=candidate.dma.Prepared({}, {},admission)
        plan={'confirmation':'b'*64,'candidate_binding':{'synthetic':True},'slot_manifest_sha256':'c'*64}
        argv=[x for k,v in arguments.items() for x in ('--'+k.replace('_','-'),str(v))]+['--execute','--slot-id','SYNTHETIC-NO-AUTHORITY','--jp5-3v3-confirmed']
        stack=contextlib.ExitStack(); self.addCleanup(stack.close)
        for obj,name,value in ((d,'open',lambda *a,**k:io.StringIO()),(d.fcntl,'flock',lambda *a:None),
             (d.headless,'hardware_free',lambda:None),(d.quartus,'program',lambda *a,**k:{'status':'ok','synthetic':True}),
             (d.core,'open_port',lambda *a,**k:object()),(d.core,'Session',Session),
             (d.candidate,'revalidate',lambda *a:None),(d.workbench,'bootstrap_plan',lambda *a:{'confirmation':'fake'})):
            stack.enter_context(patch.object(obj,name,value,create=True))
        return d,argv,(manifest,prepared,plan),Path(arguments['output'])

    def test_two_synthetic_captures_close_and_utc_monotonic_receipts(self):
        d,argv,slot,out=self.fixture()
        self.assertEqual(d.main(argv,slot=slot),0)
        r=json.loads((out/'result.json').read_text())
        self.assertEqual(len(r['captures']),2);self.assertEqual(r['session_close']['outcome'],'closed')
        self.assertFalse(r['resources_free']) # independent release check is still required
        for span in [r]+r['captures']:
            start,end=(span['slot_start'],span['slot_end']) if span is r else (span['start'],span['end'])
            self.assertTrue(start['utc'].endswith('+00:00') and end['utc'].endswith('+00:00'))
            self.assertLessEqual(start['monotonic_before_utc'],end['monotonic_after_utc'])
        self.assertNotEqual(r['captures'][0]['sha256'],r['captures'][1]['sha256'])
        self.assertIn('not synchronized',r['time_provenance']);self.assertIn('ABA',r['limits'])

    def test_full_two_capture_flow_close_failure_propagates_nonzero(self):
        d,argv,slot,out=self.fixture(close_fail=True)
        with self.assertRaisesRegex(RuntimeError,'Session close failed'):d.main(argv,slot=slot)
        r=json.loads((out/'result.json').read_text());self.assertEqual(len(r['captures']),2)
        self.assertEqual((r['status'],r['session_close']['outcome']),('failed','close-unknown'))
        self.assertFalse(r['resources_free'])

    def test_original_error_survives_close_error_and_partial_utc_receipt(self):
        d,argv,slot,out=self.fixture(close_fail=True,capture_fail=True)
        with self.assertRaisesRegex(ValueError,'original capture failure') as raised:d.main(argv,slot=slot)
        self.assertIn('close also failed',raised.exception.__notes__[0])
        r=json.loads((out/'result.json').read_text());self.assertEqual(len(r['captures']),1)
        self.assertTrue(r['captures'][0]['status'].startswith('failed'))
        self.assertIn('utc',r['captures'][0]['end']);self.assertIn('slot_end',r)
        self.assertIn('original capture failure',r['error'])

    def test_queued_input_refuses_capture_without_interrupt_or_retry(self):
        d,argv,slot,out=self.fixture(queued=True)
        with self.assertRaisesRegex(RuntimeError,'unquiet/queued'):d.main(argv,slot=slot)
        r=json.loads((out/'result.json').read_text());self.assertEqual(len(r['captures']),1)
        self.assertFalse((out/'a.n2lcap').exists())

    def test_driver_path_rejection_precedes_every_physical_entry(self):
        for spelling in ('symlink','parent-symlink','parent'):
            d,argv,slot,out=self.fixture()
            actual=Path(slot[0]['arguments']['binding_root'])
            bad=actual.parent/'link';bad.symlink_to(actual,target_is_directory=True)
            parent_link=actual.parent/'parent-link';parent_link.symlink_to(actual.parent,target_is_directory=True)
            replacement=str(bad) if spelling=='symlink' else str(parent_link/'binding') if spelling=='parent-symlink' else str(actual/'..'/'binding')
            argv[argv.index('--binding-root')+1]=replacement
            with patch.object(d.quartus,'program') as program,patch.object(d.core,'open_port') as opening:
                with self.assertRaisesRegex(ValueError,'symlink|parent traversal'):d.main(argv,slot=slot)
                program.assert_not_called();opening.assert_not_called()


@unittest.skipUnless(SLOT,'actual retained v2 slot fixture not supplied')
class ActualClosureTests(unittest.TestCase):
    def test_actual_slot_positive_complete_closure_and_driver_bytes(self):
        sha=candidate._sha(candidate._read(SLOT));m,p,plan=gate.qualified_plan(SLOT,sha)
        candidate.revalidate(p,plan)
        sources=candidate._json(candidate._read(m['arguments']['profile']))['host_sources']
        for name in ('n2l_capture_media','n2l_bootstrap_receiver','n2l_guest_guard','n2l_headless','n2l_workbench_session'):
            self.assertIn('src/nand2linux/tools/'+name+'.py',sources)
        self.assertEqual(plan['slot_manifest_sha256'],sha)

    def fixture(self):
        tmp=tempfile.TemporaryDirectory(dir=FIXTURES);self.addCleanup(tmp.cleanup)
        root=Path(tmp.name);manifest=candidate._json(candidate._read(SLOT))
        p=candidate._json(candidate._read(manifest['arguments']['profile']))
        names=set(p['host_sources'])|set(p['ignored_sources'])
        binding=Path(manifest['arguments']['binding_root'])
        identity=candidate._json(candidate._read(binding/'stage/inputs.json'))
        names|={n for n in identity['files'] if n.startswith('src/') and (candidate.ROOT/n).is_file()}
        producers=candidate._json(candidate._read(binding/'software/buildroot/manifest.json'))
        for group in ('relay_sources','hostd_sources'):names|=set(producers[group]['sources'])
        names|={'src/nand2linux/sw/platform/nand2linux.dts','src/nand2linux/sw/platform/nand2linux_2m.dts'}
        for name in names:
            source=candidate.ROOT/name
            if source.is_file():
                target=root/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
        marker=(candidate.ROOT/'.git').read_text();(root/'.git').write_text(marker)
        return root,manifest

    def test_operational_drift_before_program_open_or_driver_import_is_zero_io(self):
        targets=['src/nand2linux/tools/'+n+'.py' for n in ('n2l_capture_media','n2l_bootstrap_receiver','n2l_guest_guard')]+list(candidate.IGNORED_SOURCES)
        for name in targets:
            with self.subTest(name=name):
                root,manifest=self.fixture();file=root/name;file.write_bytes(file.read_bytes()+b'\n# synthetic drift\n')
                with patch.object(candidate,'ROOT',root),patch.object(gate,'load_driver') as imported, \
                        patch.object(quartus,'program') as programmed,patch.object(core,'open_port') as opening:
                    with self.assertRaises(ValueError):gate.main(['--slot-manifest',SLOT,'--approved-slot-sha256',candidate._sha(candidate._read(SLOT))])
                    imported.assert_not_called();programmed.assert_not_called();opening.assert_not_called()

    def test_font_decoder_drift_at_real_session_in_lock_admission_is_zero_wire(self):
        root,manifest=self.fixture();sha=candidate._sha(candidate._read(SLOT))
        _,prepared,plan=gate.qualified_plan(SLOT,sha)
        harness=admission_tests.FakeSessionTests();harness.addCleanup=self.addCleanup
        device,session,_,_=harness.fixture([])
        original=session._operation
        def drift_at_lock(fn,**kwargs):
            p=root/'src/nand2linux/tools/n2l_capture_media.py'
            p.write_text(p.read_text().replace('or font != font_reference',''))
            return original(fn,**kwargs)
        session._operation=drift_at_lock
        with patch.object(candidate,'ROOT',root):
            with self.assertRaisesRegex(ValueError,'host source changed'):
                session.dma_load(prepared,plan,confirmation=plan['confirmation'],loader_ready=True)
        self.assertEqual(session.tx.getvalue(),b'');self.assertEqual(device.timeline,[]);self.assertFalse(prepared.candidate._used)

