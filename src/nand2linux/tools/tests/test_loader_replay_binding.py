"""Synthetic immutable native/replay bindings; never a board or tool run."""
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from src.nand2linux.tools import n2l1 as n, n2l_console_loader as loader
from src.nand2linux.tools.tests import test_n2l1 as legacy_tests

def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()

class ReplayBindingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=n.ROOT/'workdir')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        source = n.PROFILE['provenance']['current_protocol']['path']
        qualified_hash = n.PROFILE['provenance']['qualified_protocol']['sha256']
        fixture = legacy_tests.ProfileTests().binding_fixture(
            self.root, {'protocol':'N2L1', 'inputs':{source:qualified_hash}})
        self.value = json.loads(n.CONFIG.read_text())
        self.value['layout_sha256'] = digest(n.n2l_boot.MAP)
        self.value['provenance']['qualified_protocol']['path'] = source
        self.value.update(schema='n2l.console-loader.v2', id='synthetic-replay-only',
                          hardware=fixture['hardware'],
                          binding=dict(project='project', snapshot='project/inputs.json',
                                       record='acceptance-run-record.json', replay='replay.json', fit='fit.json'))
        self.original = json.loads((self.root/'acceptance-run-record.json').read_text())
        self.original.update(status='FAIL', error='synthetic decode failure', native_remaining=[], quartus_version=None)
        self.original['steps'] = [dict(phase=phase,exit_code=0,start=1,end=2,timeout_seconds=3,native_remaining=[])
                                  for phase in ('full_compile','timing_audit')]
        self.fit = dict(status='PASS', failures=[], blocked=[])
        self.save_original()

    def save_original(self):
        (self.root/'acceptance-run-record.json').write_text(json.dumps(self.original))
        self.value['hardware']['record_sha256'] = digest(self.root/'acceptance-run-record.json')
        provenance = dict(original_record_sha256=self.value['hardware']['record_sha256'],
                          source_commit=self.value['hardware']['source_head'],original_status='FAIL',native_rerun=False,
                          original_error_sha256=hashlib.sha256(self.original['error'].encode()).hexdigest(),
                          acceptance_commit='a'*40,acceptance_verifier_sha256='b'*64,acceptance_config_sha256='c'*64)
        self.replay = dict(self.original,quartus_version='synthetic version',offline_replay_provenance=provenance)
        self.save()

    def save(self):
        for name,value,key in (('replay.json',self.replay,'replay_sha256'),('fit.json',self.fit,'fit_sha256')):
            (self.root/name).write_text(json.dumps(value)); self.value['hardware'][key]=digest(self.root/name)
        self.profile_path=self.root/'profile.json'
        self.profile_path.write_text(json.dumps(self.value))

    def profile(self):
        return n.load_profile(self.profile_path,approved_sha256=digest(self.profile_path))

    def verify(self): return n.verify_binding(self.root,profile=self.profile())

    def test_positive_immutable_distinct_profile_and_original_failure_retained(self):
        before=n.PROFILE
        result=self.verify()
        self.assertIs(n.PROFILE,before)
        self.assertEqual(self.original['status'],'FAIL')
        self.assertEqual(result['profile_sha256'],digest(self.profile_path))
        with self.assertRaises(TypeError):self.profile()['hardware']['source_head']='0'*40
        with self.assertRaises(ValueError):n.load_profile(self.profile_path)
        with self.assertRaises(ValueError):n.load_profile(self.profile_path,approved_sha256='0'*64)

    def test_cross_pair_and_correction_negatives(self):
        original=copy.deepcopy(self.replay)
        edits=(lambda r:r['offline_replay_provenance'].update(original_record_sha256='0'*64),
               lambda r:r['offline_replay_provenance'].update(source_commit='0'*40),
               lambda r:r['offline_replay_provenance'].update(native_rerun=True),
               lambda r:r['offline_replay_provenance'].update(original_error_sha256='0'*64),
               lambda r:r.update(status='PASS'),lambda r:r['reports'].update(extra='0'*64),
               lambda r:r.update(mutated_files={}),lambda r:r.update(steps=[]))
        for edit in edits:
            self.replay=copy.deepcopy(original);edit(self.replay);self.save()
            with self.subTest(edit=edit),self.assertRaises(ValueError):self.verify()

    def test_failed_late_uncleared_actual_steps_not_rehabilitated_by_fit(self):
        original=copy.deepcopy(self.original)
        for edit in (lambda r:r['steps'][0].update(exit_code=1),
                     lambda r:r['steps'][0].update(end=4),
                     lambda r:r['steps'][1].update(end=float('nan')),
                     lambda r:r['steps'][1].update(native_remaining=[1]),
                     lambda r:r.update(native_remaining=[1])):
            self.original=copy.deepcopy(original);edit(self.original);self.save_original()
            with self.assertRaises(ValueError):self.verify()

    def test_native_timing_requires_present_finite_nonboolean_facts(self):
        original=copy.deepcopy(self.original)
        for index in (0,1):
            for key in ('start','end','timeout_seconds','exit_code'):
                values=(None,False,True,float('nan'),float('inf'),-float('inf'),'1')
                if key=='exit_code':values+= (0.0,)
                if key=='timeout_seconds':values+= (0,-1)
                for value in values:
                    self.original=copy.deepcopy(original)
                    if value is None:self.original['steps'][index].pop(key)
                    else:self.original['steps'][index][key]=value
                    self.save_original()
                    with self.subTest(index=index,key=key,value=value),self.assertRaises(ValueError):
                        self.verify()

    def test_fit_and_profile_policy_negatives(self):
        for fit in (dict(status='FAIL',failures=[],blocked=[]),dict(status='PASS',failures=['x'],blocked=[]),
                    dict(status='PASS',failures=[],blocked=['x'])):
            self.fit=fit;self.save()
            with self.assertRaises(ValueError):self.verify()
        self.fit=dict(status='PASS',failures=[],blocked=[])
        original=copy.deepcopy(self.value)
        for edit in (lambda p:p['limits'].update(chunk_bytes=8),
                     lambda p:p['binding'].update(project='../escape'),
                     lambda p:p['binding'].update(record='/absolute'),
                     lambda p:p['payloads'].update(kernel=None),
                     lambda p:p['provenance']['qualified_protocol'].update(path='other.c'),
                     lambda p:p['provenance']['qualified_protocol'].update(source_head='0'*40),
                     lambda p:p['provenance']['qualified_protocol'].update(sha256='0'*64)):
            self.value=copy.deepcopy(original);edit(self.value);self.save()
            with self.assertRaises(ValueError):self.verify()

    def test_original_status_snapshot_sof_and_mutation_cross_pairs(self):
        original = copy.deepcopy(self.original)
        for edit in (lambda r:r.update(status='PASS'),
                     lambda r:r.update(error=''),
                     lambda r:r.update(snapshot_manifest_sha256='0'*64),
                     lambda r:r.update(commit='0'*40),
                     lambda r:r['reports'].update({'design.sof':'0'*64}),
                     lambda r:r.update(mutated_files={})):
            self.original=copy.deepcopy(original);edit(self.original);self.save_original()
            with self.subTest(edit=edit),self.assertRaises(ValueError):self.verify()

    def test_missing_or_altered_qualified_source_in_bound_boot_manifest(self):
        path=self.root/'project/boot/manifest.json'
        original=json.loads(path.read_text())
        source=self.value['provenance']['qualified_protocol']['path']
        for inputs in ({}, {source:'0'*64}):
            manifest=dict(original, inputs=inputs)
            path.write_text(json.dumps(manifest))
            self.value['hardware']['boot_manifest_sha256']=digest(path)
            snapshot=self.root/'project/inputs.json'
            value=json.loads(snapshot.read_text())
            value['files']['boot/manifest.json']=digest(path)
            snapshot.write_text(json.dumps(value))
            self.value['hardware']['snapshot_sha256']=digest(snapshot)
            self.original['snapshot_manifest_sha256']=digest(snapshot)
            self.save_original()
            with self.assertRaisesRegex(ValueError,'qualified protocol'):self.verify()

    def test_all_evidence_files_bound_no_symlinks(self):
        for name in ('project/inputs.json','acceptance-run-record.json','replay.json','fit.json',
                     'project/fpga/design.qsf','project/fpga/rom.mif','project/boot/manifest.json',
                     'project/fpga/output_files/design.sof'):
            path=self.root/name;data=path.read_bytes()
            path.write_bytes(data+b' ')
            with self.subTest(name=name),self.assertRaises(ValueError):self.verify()
            path.write_bytes(data)
        path=self.root/'replay.json';data=path.read_bytes();path.unlink();path.symlink_to('fit.json')
        with self.assertRaises(ValueError):self.verify()
        path.unlink();path.write_bytes(data)

    def test_explicit_prepared_profile_binds_payloads_confirmation_and_no_global_change(self):
        paths={}
        for role in ('firmware','kernel','dtb','rootfs_provenance_only'):
            p=self.root/role;p.write_bytes(role.encode());paths[role]=str(p)
            self.value['payloads'][role]=digest(p)
        self.save()
        args=[str(self.profile_path),digest(self.profile_path),str(self.root),
              paths['firmware'],paths['kernel'],paths['dtb'],paths['rootfs_provenance_only'],'115200','LOADER_READY']
        before=n.PROFILE
        prepared,plan=loader.read_plan('load',args)
        self.assertIs(n.PROFILE,before)
        self.assertEqual(plan['provenance']['binding']['profile_sha256'],digest(self.profile_path))
        from src.nand2linux.tools import n2l_console as core
        from src.nand2linux.tools.tests.test_n2l_console_loader import Transport
        clock=legacy_tests.Clock(); transport=Transport(clock)
        session=core.Session(transport,rx=io.BytesIO(),tx=io.BytesIO(),events=io.BytesIO(),
                             clock=clock,sleep=lambda seconds:setattr(clock,'now',clock.now+seconds))
        with self.assertRaises(ValueError):
            session.loader(prepared,'load',115200,confirmation='0'*64,loader_ready=True)
        self.assertEqual(transport.peer.commands,[])
        result=session.loader(prepared,'load',115200,confirmation=plan['confirmation'],loader_ready=True)
        self.assertFalse(result['entry_sent'])
        self.assertEqual(result['verified_bytes'],prepared.image.padded_bytes)
        self.assertNotIn('G',[command[0] for command in transport.peer.commands])
        self.assertIs(n.PROFILE,before)
        # Execute the selected profile through the separate readback-only go path.
        from src.nand2linux.tools.tests.test_n2l_console import Shell
        transport.shell=Shell(clock,prompt=b'# ')
        transport.peer.commands.clear()
        transport.peer.reply_hook=lambda op,reply:reply+(b'Linux boot\r\n# ' if op=='G' else b'')
        go_plan=loader.plan(prepared,'go',500000,'# ')
        result=session.loader(prepared,'go',500000,confirmation=go_plan['confirmation'],loader_ready=True)
        ops=[command[0] for command in transport.peer.commands]
        self.assertEqual(ops.count('G'),1)
        self.assertNotIn('W',ops)
        self.assertNotIn('Z',ops)
        self.assertEqual(result['mode'],'linux')
        self.assertIs(n.PROFILE,before)
        self.value['id']='other-explicit-binding';self.save();args[1]=digest(self.profile_path)
        _,other=loader.read_plan('load',args)
        self.assertNotEqual(plan['confirmation'],other['confirmation'])
        self.assertEqual(loader.plan(prepared,'load',115200,'# '),plan)
        (self.root/'kernel').write_bytes(b'old kernel')
        with self.assertRaises(ValueError):loader.read_plan('load',args)

if __name__=='__main__':unittest.main()
