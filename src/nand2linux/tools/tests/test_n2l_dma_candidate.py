"""Candidate admission tests: pure schema + fake sole Session + optional actual retained binding."""
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_dma_candidate as candidate, n2l_console_dma as dma
from src.nand2linux.tools import n2l_console as console
from src.nand2linux.tools.tests import test_n2l_dma_transfer as transfer

BINDING = os.environ.get('N2L_CANDIDATE_BINDING')
PROFILE = os.environ.get('N2L_CANDIDATE_PROFILE')


class ShapeTests(unittest.TestCase):
    def test_duplicate_unknown_keys_and_bad_approval_refused(self):
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            candidate._json(b'{"a":1,"a":2}')
        with self.assertRaisesRegex(ValueError, 'unknown'):
            candidate._keys({'PASS': True}, ())
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/'p.json'; p.write_bytes(b'{}')
            with self.assertRaisesRegex(ValueError, 'reviewed exact'):
                candidate.verify(p, '0'*64, d)

    def test_explicit_ready_and_finite_budget_no_defaults(self):
        for ready, seconds in [(False, 500), (True, True), (True, float('nan')), (True, 601)]:
            with self.subTest(ready=ready, seconds=seconds), self.assertRaises(ValueError):
                candidate.read_plan('absent', 'a'*64, 'absent', loader_ready=ready, seconds=seconds)

    def test_inventory_rejects_special_symlink_and_traversal(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d); (root/'outside').symlink_to('/etc/hosts')
            with self.assertRaisesRegex(ValueError, 'inventory'):
                candidate._files(root)
            (root/'outside').unlink(); os.mkfifo(root/'fifo')
            with self.assertRaisesRegex(ValueError, 'special'):
                candidate._files(root)
            with self.assertRaisesRegex(ValueError, 'confined'):
                candidate._path(root, '../outside')

    def test_schema_build_does_not_alias_clock_policy(self):
        with patch.object(candidate, '_files', return_value={'x': {}}), \
                patch.object(candidate, '_read', return_value=b'fixture'), \
                patch.object(candidate, 'host_sources', return_value=candidate.HOST_SEEDS):
            p = candidate.build('unused', profile_id='test', hardware_source_head='a'*40,
                                host_source_head='b'*40)
        p['clocks']['cpu_hz'] = 12_500_000
        self.assertEqual(candidate.CLOCKS['cpu_hz'], 25_000_000)


class FakeSessionTests(unittest.TestCase):
    def fixture(self, script):
        device = transfer.ScriptPort(script)
        class Native:
            baudrate = 2_000_000
            wire_fault = False
            write_dma = staticmethod(device.write)
            read_binary = staticmethod(device.read)
            set_baud = staticmethod(device.set_baud)
            drain_dma = staticmethod(device.drain_tx)
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        s = console.Session(Native(), rx=io.BytesIO(), tx=io.BytesIO(), events=io.BytesIO(),
                            clock=device.clock, sleep=lambda n: setattr(device, 'now', device.now+n),
                            guest_directory=temp.name)
        s._boot_observe = lambda: False
        images = dict(transfer.IMAGES)
        digests = {k: hashlib.sha256(v).hexdigest() for k,v in images.items()}
        prepared = dma.Prepared(images, digests, candidate.Admission('fake', 'a'*64, 'fake', 30))
        plan = {'op':'dma-load','protocol':'N2DMA-v1','control_baud':2_000_000,
                'image_baud':2_000_000,'whole_seconds':30,
                'diagnostic_readback':False,'candidate_binding':{'profile_sha256':'a'*64},
                'segments':[{'role':k,'bytes':len(v),'sha256':digests[k]} for k,v in images.items()]}
        plan['confirmation'] = hashlib.sha256(json.dumps(plan,sort_keys=True,separators=(',',':')).encode()).hexdigest()
        return device, s, prepared, plan

    def test_success_and_single_use_even_with_a_second_session(self):
        device,s,p,plan = self.fixture(transfer.script([transfer.ack(0),transfer.ack(1),transfer.ack(2)]))
        # Binding predicates are exercised on real retained files below; this fixture tests only wire lifecycle.
        with patch.object(candidate,'revalidate'):
            result = s.dma_load(p,plan,confirmation=plan['confirmation'],loader_ready=True)
            self.assertTrue(result['entry_sent'])
            self.assertEqual(sum(data[:1]==b'G' for kind,data,_ in device.timeline if kind=='write'),1)
            _,other,_,_ = self.fixture([])
            with self.assertRaisesRegex(ValueError,'already attempted'):
                other.dma_load(p,plan,confirmation=plan['confirmation'],loader_ready=True)
            self.assertEqual(other.tx.getvalue(),b'')

    def test_binding_change_in_ownership_admission_means_zero_writes(self):
        _,s,p,plan = self.fixture([])
        with patch.object(candidate,'revalidate',side_effect=[None,ValueError('binding changed')]):
            with self.assertRaisesRegex(ValueError,'binding changed'):
                s.dma_load(p,plan,confirmation=plan['confirmation'],loader_ready=True)
        self.assertEqual(s.tx.getvalue(),b'')
        self.assertFalse(p.candidate._used)

    def test_stale_confirmation_means_zero_writes(self):
        _,s,p,plan = self.fixture([])
        with patch.object(candidate,'revalidate'), self.assertRaises(ValueError):
            s.dma_load(p,plan,confirmation='0'*64,loader_ready=True)
        self.assertEqual(s.tx.getvalue(),b'')

    def test_partial_or_late_native_write_cannot_replay(self):
        for late in (False,True):
            with self.subTest(late=late):
                device,s,p,plan = self.fixture([])
                writes=[]
                def fail(data,*,deadline):
                    writes.append(data)
                    if late: device.now=deadline+1
                    return len(data) if late else len(data)-1
                s.t.write_dma=fail
                with patch.object(candidate,'revalidate'):
                    with self.assertRaises(console.ConsoleError):
                        s.dma_load(p,plan,confirmation=plan['confirmation'],loader_ready=True)
                    with self.assertRaises(console.ConsoleError):
                        s.dma_load(p,plan,confirmation=plan['confirmation'],loader_ready=True)
                self.assertEqual(len(writes),1)
                self.assertTrue(p.candidate._used)

    def test_stored_digest_failure_forbids_cpu_release(self):
        script=transfer.script([transfer.ack(0),transfer.ack(1),transfer.ack(2)])
        # Normal declared payloads, but actual stored digest differs: not the diagnostic probe.
        index=next(i for i,(request,_) in enumerate(script) if request[:1]==b'V')
        frame=bytearray(script[index][1]); frame[5]=0; frame[6]^=1
        import zlib
        frame[-4:]=zlib.crc32(frame[:-4]).to_bytes(4,'little')
        script[index]=(script[index][0],bytes(frame));script=script[:index+1]
        device,s,p,plan=self.fixture(script)
        with patch.object(candidate,'revalidate'):
            with self.assertRaises(console.ConsoleError):
                s.dma_load(p,plan,confirmation=plan['confirmation'],loader_ready=True)
            with self.assertRaises(console.ConsoleError):
                s.dma_load(p,plan,confirmation=plan['confirmation'],loader_ready=True)
        self.assertFalse(any(data[:1]==b'G' for kind,data,_ in device.timeline if kind=='write'))


@unittest.skipUnless(BINDING and PROFILE, 'actual retained candidate inputs not selected')
class RetainedBindingTests(unittest.TestCase):
    def test_real_positive_and_each_bound_artifact_modified_before_execute(self):
        original=Path(BINDING);raw=Path(PROFILE).read_bytes();sha=hashlib.sha256(raw).hexdigest()
        p=candidate.verify(PROFILE,sha,original)
        prepared,plan=candidate.read_plan(PROFILE,sha,original,loader_ready=True,seconds=500)
        self.assertEqual(p['clocks']['cpu_hz'],25_000_000)
        with self.assertRaises(TypeError):
            prepared.images['kernel']=b'mutated'
        with self.assertRaises(AttributeError):
            prepared.candidate.seconds=600
        self.assertEqual([s['address'] for s in plan['segments']],[0x80200000,0x80400000,0x83ff0000])
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'binding';shutil.copytree(original,root)
            profile=Path(d)/'profile.json';profile.write_bytes(raw)
            prepared,plan=candidate.read_plan(profile,sha,root,loader_ready=True,seconds=500)
            class Native:
                baudrate=2_000_000
                def fail(self,*args,**kwargs):
                    raise AssertionError('admission failure touched device')
                write_dma=read_binary=set_baud=drain_dma=fail
            session=console.Session(Native(),rx=io.BytesIO(),tx=io.BytesIO(),events=io.BytesIO(),
                                    guest_directory=Path(d)/'guest')
            for name in list(candidate.ARTIFACTS.values())+['fit-receipt.json', 'compile.log',
                        'helper/vga_capture.c','software/buildroot/manifest.json','runtime-dtb/manifest.json',
                        'stage/src/nand2linux/fpga/output_files/n2l_de2_115.fit.rpt',
                        'stage/src/nand2linux/fpga/n2l_de2_115.sdc','stage/inputs.json']:
                with self.subTest(name=name):
                    target=root/name;saved=target.read_bytes();target.write_bytes(saved+b'!')
                    with self.assertRaises(ValueError):
                        session.dma_load(prepared,plan,confirmation=plan['confirmation'],loader_ready=True)
                    self.assertEqual(session.tx.getvalue(),b'')
                    target.write_bytes(saved)
            saved_read=candidate._read
            def modified_source(path,*args,**kwargs):
                if Path(path).absolute()==candidate.ROOT/'src/nand2linux/tools/n2l_dma_candidate.py':
                    return b'modified source'
                return saved_read(path,*args,**kwargs)
            with patch.object(candidate,'_read',side_effect=modified_source), self.assertRaises(ValueError):
                session.dma_load(prepared,plan,confirmation=plan['confirmation'],loader_ready=True)
            self.assertEqual(session.tx.getvalue(),b'')
            for field,value in [('protocol','N2L1'),('clocks',dict(candidate.CLOCKS,cpu_hz=12_500_000)),
                                ('layout_sha256','0'*64),('unknown',True)]:
                changed=copy.deepcopy(p);changed[field]=value;data=json.dumps(changed).encode()
                profile.write_bytes(data)
                with self.subTest(field=field), self.assertRaises(ValueError):
                    candidate.verify(profile,hashlib.sha256(data).hexdigest(),root)
