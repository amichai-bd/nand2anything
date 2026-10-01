"""Disconnected mailbox sequences using exact frozen codec bytes; no serial/SDK."""
import errno
import hashlib
import importlib
import json
import os
import struct
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from src.nand2linux.tools import n2l_console_tui as tui
from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools.n2l_workbench_remote import HOST_FRAGMENT, RemoteOperations
from src.nand2linux.tools.n2l_workbench_ui import Workbench
from src.nand2linux.tools.n2l_workbench_child_fixture import prepare
from src.nand2linux.tools.tests.test_n2l_workbench import elf


class Mailbox:
    def __init__(self,f,c):
        self.f,self.c=f,c
        self.file=self.child=None
        self.calls=[]
    def submit_file(self,job,request):
        if self.file is not None: raise ValueError('credit unavailable')
        request.frame(42,job,1)
        self.file=(job,request);self.calls.append(('file',job,request))
    def submit_child(self,reservation,request):
        if self.child is not None: raise ValueError('credit unavailable')
        request.frame(42,reservation,1)
        self.child=(reservation,request);self.calls.append(('child',reservation,request))


class RemoteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        host.WORKDIR.mkdir(exist_ok=True)
        cls.generated=tempfile.TemporaryDirectory(dir=host.WORKDIR,prefix='test103-remote-codec-')
        cls.addClassCleanup(cls.generated.cleanup)
        oracle=Path(os.environ.get('N2L_CHILD_ORACLE',host.WORKDIR/'issue103-child-oracle-a56aa1c'))
        prepare(oracle,Path(cls.generated.name))
        cls.f=importlib.import_module('n2l103_frozen_child.n2l_workbench_wire')
        cls.c=importlib.import_module('n2l103_frozen_child.n2l_workbench_child_wire')
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=host.WORKDIR,prefix='test103-remote-')
        self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.data=elf();self.artifact=self.root/'hello';self.artifact.write_bytes(self.data)
        self.result=dict(host.validate_elf(self.data),artifact=str(self.artifact),status='validated')
        self.mail=Mailbox(self.f,self.c);self.remote=RemoteOperations(self.mail,self.f,self.c)
        self.fgen=self.cgen=0;self.state=0;self.bytes=bytearray();self.descriptor=bytearray();self.publications=0
    def file_event(self,**overrides):
        job,req=self.mail.file;self.mail.file=None;self.fgen+=1
        op=req.operation;O=self.f.Operation
        fields=dict(operation=op,outcome=1,state=self.state,cleanup=0,phase=0,error=0,count=0,sequence=req.sequence,offset=req.offset,data=b'',generation=self.fgen)
        if op==O.BEGIN:
            self.begin=self.f.Begin.parse(req.data);self.state=1;self.path=bytearray();self.bytes=bytearray()
        elif op==O.PATH:
            self.assertEqual(req.offset,len(self.path));self.path.extend(req.data);fields['offset']=len(self.path)
        elif op==O.COMMIT:
            self.assertEqual(len(self.path),self.begin.path_bytes);self.assertEqual(self.path[-1],0)
            self.state={1:2,2:5,3:6,4:7,6:7,7:7}[self.begin.kind]
        elif op==O.CHUNK:
            self.assertEqual(req.offset,len(self.bytes));self.bytes.extend(req.data);fields.update(offset=len(self.bytes),sequence=req.sequence+1)
        elif op==O.SEAL:
            self.assertEqual(len(self.bytes),self.begin.length);self.assertEqual(hashlib.sha256(self.bytes).digest(),self.begin.sha256);self.state=3
        elif op==O.MODE: self.assertIn(self.f.parse_mode(req.data),(0o600,0o700))
        elif op==O.PUBLISH: self.publications+=1;self.state=7
        elif op==O.RETARGET: self.state=3 if req.data[-1]==0 else 4
        elif op==O.CANCEL: self.state=8
        elif op==O.CLOSE: self.state=7
        fields['state']=self.state;fields.update(overrides)
        return self.f.Event(**fields)
    def step_file(self,**kw):
        self.remote.complete('file',self.file_event(**kw))
    def finish_upload(self):
        for _ in range(100):
            if self.mail.file is None: break
            self.step_file()
        self.assertIsNone(self.mail.file)

    def test_inbox_stage_upload_uses_exact_private_wire_path(self):
        source = self.root / 'payload'
        source.write_bytes(b'hello')
        stage = '/tmp/n2l-inbox/.n2l-stage-' + 'a' * 32
        self.remote.upload_stage({'path': str(source), 'bytes': 5,
                                  'sha256': hashlib.sha256(b'hello').hexdigest()}, stage)
        self.finish_upload()
        self.assertEqual(bytes(self.path), stage.encode() + b'\0')
        self.assertEqual(self.remote.uploaded['path'], stage)

    def test_guest_directory_uses_current_typed_worker_request(self):
        from src.nand2linux.tools import n2l_workbench_wire as current
        self.f = current
        self.mail = Mailbox(current, self.c)
        self.remote = RemoteOperations(self.mail, current, self.c)
        self.remote.guest_directory('/tmp/n2l-inbox/folder')
        self.finish_upload()
        self.assertEqual(self.begin.kind, 6)
        self.assertEqual(self.remote.directory_result['path'], '/tmp/n2l-inbox/folder')
        self.remote.guest_directory('/tmp/n2l-inbox/folder', remove=True)
        self.finish_upload()
        self.assertEqual(self.begin.kind, 7)
        self.assertTrue(self.remote.directory_result['removed'])
    def step_child(self,state=None):
        reservation,req=self.mail.child;self.mail.child=None;self.cgen+=1;O=self.c.Operation;S=self.c.State
        if req.operation==O.BEGIN: self.descriptor.clear();self.expected=int.from_bytes(req.data,'big');expected=S.PREPARING
        elif req.operation==O.DATA:
            self.assertEqual(req.offset,len(self.descriptor));self.descriptor.extend(req.data);expected=S.PREPARING
        elif req.operation==O.COMMIT:
            self.assertEqual(len(self.descriptor),self.expected);self.parsed=self.c.Descriptor.parse(bytes(self.descriptor));expected=S.RESERVED
        elif req.operation==O.RUN: expected=S.RUNNING
        elif req.operation==O.CANCEL: expected=S.CANCELLED
        else: expected=S.RUNNING
        self.remote.complete('child',self.c.Event(self.cgen,req.operation,state or expected))
    def test_upload_explicit_reserve_run_and_true_exit(self):
        self.remote.upload(self.result);self.assertEqual(len(self.mail.calls),1)
        self.finish_upload();self.assertEqual(bytes(self.bytes),self.data);self.assertEqual(self.remote.uploaded['path'],'/host/hello')
        self.assertFalse(any(k=='child' for k,_,_ in self.mail.calls))
        self.remote.reserve(['/host/hello','a;$(literal)',''],'/host')
        while self.mail.child:self.step_child()
        self.assertEqual(self.parsed.argv,(b'/host/hello',b'a;$(literal)',b''));self.assertEqual(self.remote.child_state,self.c.State.RESERVED)
        self.assertFalse(any(k=='child' and r.operation==self.c.Operation.RUN for k,_,r in self.mail.calls))
        self.remote.child_action('run');self.step_child();self.assertEqual(self.remote.child_state,self.c.State.RUNNING)
        with self.assertRaises(ValueError):self.remote.reserve(['/host/hello'],'/host')
        self.cgen+=1;self.remote.complete('child',self.c.Event(self.cgen,self.c.Operation.RUN,self.c.State.EXITED,code=23))
        self.assertEqual(self.remote.child_status,'EXIT status 23');self.assertIsNone(self.remote.child_state)
    def test_eexist_requires_explicit_new_name_no_overwrite(self):
        self.remote.upload(self.result)
        while self.mail.file[1].operation!=self.f.Operation.PUBLISH:self.step_file()
        self.step_file(outcome=2,error=errno.EEXIST,state=4)
        self.assertTrue(self.remote.conflict);self.assertIsNone(self.remote.uploaded);self.assertIsNone(self.mail.file)
        with self.assertRaises(ValueError):self.remote.rename('../escape')
        self.remote.rename('hello2');self.finish_upload();self.assertEqual(self.remote.uploaded['path'],'/host/hello2')
    def test_changed_artifact_and_outside_write_refused_before_mailbox(self):
        for target in ('/tmp/hello','/host','/host/../tmp/x'):
            with self.assertRaises(ValueError):self.remote.upload(self.result,target)
        self.artifact.write_bytes(self.data+b'x')
        with self.assertRaises(ValueError):self.remote.upload(self.result)
        self.assertFalse(self.mail.calls)

    def test_host_fragments_fill_paced_write_cap_and_cover_file_path_retarget_and_child_tail(self):
        size=HOST_FRAGMENT
        self.assertEqual(size,85)
        self.data+=bytes(137)
        if len(self.data)%size==0:self.data+=b'x'
        self.artifact.write_bytes(self.data)
        self.result=dict(host.validate_elf(self.data),artifact=str(self.artifact),status='validated')
        self.remote.upload(self.result,'/host/'+'p'*150)
        while self.mail.file[1].operation!=self.f.Operation.PUBLISH:self.step_file()
        self.assertEqual(bytes(self.bytes),self.data)
        self.step_file(outcome=2,error=errno.EEXIST,state=4)
        self.remote.rename('r'*150);self.finish_upload()
        argv=['/host/'+'r'*150,'a'*180];cwd='/host/'+'d'*90
        self.remote.reserve(argv,cwd)
        while self.mail.child:self.step_child()
        self.assertEqual(self.parsed.argv,tuple(x.encode() for x in argv))
        self.assertEqual(self.parsed.cwd,cwd.encode())
        O=self.f.Operation
        for kind,op in (('file',O.PATH),('file',O.CHUNK),('file',O.RETARGET),('child',self.c.Operation.DATA)):
            fragments=[r for k,_,r in self.mail.calls if k==kind and r.operation==op]
            self.assertGreater(len(fragments),1)
            self.assertTrue(all(len(r.data)==size for r in fragments[:-1]))
            self.assertTrue(0<len(fragments[-1].data)<size)
            self.assertEqual([r.offset for r in fragments],[i*size for i in range(len(fragments))])
            if op==O.CHUNK and kind=='file':
                self.assertEqual([r.sequence for r in fragments],list(range(len(fragments))))
            # Full FILE fragments encode to exactly the Pump's 128-byte paced-write cap (#108).
            full=[len(r.frame(42,1,1).encode()) for r in fragments[:-1]]
            self.assertEqual(set(full),{128} if kind=='file' else {124})
        for kind,identity,request in self.mail.calls:
            self.assertLessEqual(len(request.frame(42,identity,1).encode()),128)
    def test_cancel_waits_ack_never_interrupts_child(self):
        self.remote.upload(self.result);self.remote.cancel_file();self.assertEqual(len(self.mail.calls),1)
        self.step_file();self.assertEqual(self.mail.file[1].operation,self.f.Operation.CANCEL);self.step_file()
        self.assertIn('CANCELLED',self.remote.file_status);self.assertFalse(self.remote.file_open)
        self.assertFalse(any(k=='child' for k,_,_ in self.mail.calls))
    def test_cancel_during_publish_never_removes_successful_publication(self):
        self.remote.upload(self.result)
        while self.mail.file[1].operation!=self.f.Operation.PUBLISH:self.step_file()
        self.remote.cancel_file();self.step_file()
        self.assertIsNone(self.mail.file);self.assertIsNotNone(self.remote.uploaded)
        self.assertFalse(self.remote.file_open)
        self.assertFalse(any(k=='file' and r.operation==self.f.Operation.CANCEL for k,_,r in self.mail.calls))
    def test_download_digest_offset_and_no_replace(self):
        dest=self.root/'download';data=bytes(range(255));self.remote.read('/etc/example',dest,offset=19,length=255)
        while self.mail.file[1].operation!=self.f.Operation.NEXT:self.step_file()
        for seq,at in enumerate(range(0,len(data),128)):
            part=data[at:at+128];self.step_file(state=5,sequence=seq,offset=19+at,count=len(part),data=part)
        self.step_file(state=7,sequence=2,offset=19+len(data),count=0,data=hashlib.sha256(data).digest())
        self.assertEqual(dest.read_bytes(),data);self.assertEqual(self.remote.download['sha256'],hashlib.sha256(data).hexdigest())
        with self.assertRaises(ValueError):self.remote.read('/etc/example',dest)
    def test_bad_download_hash_preserves_unknown_without_local_file(self):
        dest=self.root/'bad';self.remote.read('/etc/example',dest)
        while self.mail.file[1].operation!=self.f.Operation.NEXT:self.step_file()
        self.step_file(state=7,sequence=0,offset=0,data=bytes(32))
        self.assertTrue(self.remote.file_fault);self.assertFalse(dest.exists());self.assertIsNone(self.mail.file)
    def test_browse_non_utf8_fragmented_name_any_guest_directory(self):
        self.remote.browse('/proc')
        while self.mail.file[1].operation!=self.f.Operation.NEXT:self.step_file()
        name=b'\xff'+b'x'*254
        self.step_file(state=6,sequence=0,offset=0,count=255,data=name[:128])
        self.step_file(state=6,sequence=0,offset=128,count=255,data=name[128:])
        self.step_file(state=7,sequence=1,offset=0)
        self.assertEqual(self.remote.entries,[name]);self.assertFalse(self.remote.file_open)
    def test_unknown_pre_ack_never_advances_and_terminal_is_vga_only(self):
        ui=Workbench(self.root);self.addCleanup(ui.close);ui.attach_remote(self.mail,self.f,self.c);self.remote=ui.remote
        ui.result=self.result;ui.remote_command('upload /host/hello 0700');calls=len(self.mail.calls)
        req=self.mail.file[1]
        ui.remote_event('file-event',self.f.Event(req.operation,3,10,3,0,error=5,generation=1))
        self.assertEqual(len(self.mail.calls),calls);self.assertTrue(ui.remote.file_fault)
        ui.tab='Files';self.assertIn('UNKNOWN','\n'.join(ui.lines(30)))
        self.assertFalse(hasattr(self.remote,'terminal_output'))
    def test_ui_commands_and_child_launch_error_distinct(self):
        ui=Workbench(self.root);self.addCleanup(ui.close);ui.attach_remote(self.mail,self.f,self.c);self.remote=ui.remote
        ui.remote_command('reserve '+json.dumps(dict(argv=['/host/hello',''],cwd='/host')))
        while self.mail.child:self.step_child()
        ui.remote_command('run');reservation,request=self.mail.child;self.mail.child=None;self.cgen+=1
        ui.remote_event('child-complete',self.c.Event(self.cgen,request.operation,self.c.State.LAUNCH_ERROR,error=2))
        self.assertEqual(self.remote.child_status,'LAUNCH_ERROR errno=2');self.assertIsNone(self.remote.child_state)
        ui.tab='Files';ui.remote.entries=[b'bad\x1b\xff'];self.assertNotIn('\x1b','\n'.join(ui.lines(30)))
    def test_public_entry_distinct_plan_confirmation_and_completion_routing(self):
        ui=Workbench(self.root);self.addCleanup(ui.close)
        plan=dict(op='workbench',confirmation='exact-workbench',sha256='a'*64,guest='/tmp/wb',protocol_revision=2)
        def read_plan(*args,console_input):
            self.assertEqual(console_input,'legacy')
            return b'fixture',dict(plan)
        api=SimpleNamespace(read_plan=read_plan,WorkbenchControls=lambda:self.mail)
        ctl=tui.Controller(workbench_api=(api,self.f,self.c));ctl.workbench=ui
        ctl.session=SimpleNamespace(workbench=lambda *args,**kw:None)
        with patch.object(tui.core,'read_program_plan',return_value=(b'fixture',dict(argv=[],sha256='a'*64,guest='/tmp/wb'))), patch.object(ctl,'submit') as submit:
            ctl.command('/workbench ELF SHA /tmp/wb');self.assertIsNone(ui.remote);submit.assert_not_called()
            with self.assertRaises(ValueError):ctl.command('/confirm wrong')
            ctl.command('/workbench ELF SHA /tmp/wb');ctl.command('/confirm exact-workbench')
            self.assertIs(ui.remote.controls,self.mail);self.assertEqual(submit.call_args.args[0],'workbench')
            self.assertFalse(self.mail.calls)
        # Same Controller progress queue; no new reader and VGA model untouched.
        ctl.session=None;ui.result=self.result;ui.remote_command('upload /host/hello 0700')
        request=self.mail.file[1];calls=len(self.mail.calls)
        ctl.progress.put(('live-file-event',self.f.Event(request.operation,3,10,3,0,error=5,generation=1)))
        ctl.poll();self.assertTrue(ui.remote.file_fault);self.assertEqual(len(self.mail.calls),calls)
    def test_integrated_root_entry_mailbox_and_codec_types(self):
        from src.nand2linux.tools import n2l_workbench_session as session_api
        from src.nand2linux.tools import n2l_workbench_wire as file_wire
        from src.nand2linux.tools import n2l_workbench_child_wire as child_wire
        ui=Workbench(self.root);self.addCleanup(ui.close);ctl=tui.Controller();ctl.workbench=ui
        ctl.session=SimpleNamespace(workbench=lambda *args,**kw:None)
        entry_elf=bytearray(self.data)
        struct.pack_into('<I',entry_elf,52+28,4096)  # public Session requires page-aligned LOAD
        entry_elf=bytes(entry_elf);digest=host.digest(entry_elf)
        entry_path=self.root/'runtime';entry_path.write_bytes(entry_elf)
        with patch.object(tui.core,'read_program_plan',side_effect=AssertionError('legacy reader forbidden')),patch.object(ctl,'submit') as submit:
            ctl.command('/workbench '+str(entry_path)+' '+digest+' /tmp/wb103/relay')
            plan=ctl.pending_program[1];self.assertEqual(plan['op'],'workbench');self.assertEqual(plan['protocol_revision'],2)
            self.assertIsNone(ui.remote)
            ctl.command('/confirm '+plan['confirmation']);submit.assert_called_once()
        self.assertIsInstance(ctl.live_controls,session_api.WorkbenchControls)
        self.assertIs(ui.remote.f,file_wire);self.assertIs(ui.remote.c,child_wire)
        ui.result=self.result
        with self.assertRaises(ValueError):ui.remote_command('upload /host/hello 0700')
        ctl.live_controls.file_ready=True
        ui.remote_command('upload /host/hello 0700')
        job,request=ctl.live_controls.take_file();self.assertIsInstance(request,file_wire.Request)
        self.assertEqual(request.operation,file_wire.Operation.BEGIN)
        ctl.live_controls.file_busy=False  # Pump releases only after its full ACK write.
        ctl.session=None
        ctl.progress.put(('live-file-complete',file_wire.Event(request.operation,1,1,0,0,generation=1)))
        ctl.poll();next_job,next_request=ctl.live_controls.take_file()
        self.assertEqual(next_job,job);self.assertEqual(next_request.operation,file_wire.Operation.PATH)
    def test_workbench_upload_dispatch_is_explicit_and_never_runs(self):
        calls=[]
        class FakeSession:
            def upload_workbench(self,*args,**kwargs):
                calls.append((args,kwargs));return {'upload':'done'}
            def workbench(self,*args,**kwargs): raise AssertionError('upload must not enter runtime')
            def run_program(self,*args,**kwargs): raise AssertionError('upload must not run child')
        ctl=tui.Controller();ctl.session=FakeSession();ctl.session_output=self.root
        digest=host.digest(self.data)
        line='/upload-workbench '+str(self.artifact)+' '+digest+' /tmp/wb103/relay'
        with patch.object(ctl,'submit') as submit:
            ctl.command(line);upload=ctl.pending_program;submit.assert_not_called();self.assertFalse(calls)
            self.assertEqual(upload[1]['op'],'upload-workbench')
            ctl.command('/workbench '+str(self.artifact)+' '+digest+' /tmp/wb103/relay');entry=ctl.pending_program
            self.assertNotEqual(upload[1]['confirmation'],entry[1]['confirmation'])
            ctl.command(line);ctl.command('/confirm '+upload[1]['confirmation'])
            self.assertEqual(submit.call_args.args[0],'upload-workbench');self.assertIsNone(ctl.live_controls)
        ctl._work('upload-workbench',upload)
        op,result,error,_=ctl.messages.get_nowait();self.assertIsNone(error);self.assertEqual(op,'upload-workbench')
        self.assertEqual(len(calls),1);self.assertEqual(calls[0][0],(self.data,digest,'/tmp/wb103/relay'))
        self.assertEqual(calls[0][1],{'confirmation':upload[1]['confirmation']})

    def test_actual_packaged_runtime_tui_plan_smoke(self):
        artifact=os.environ.get('N2L_WORKBENCH_ELF')
        if not artifact:self.skipTest('explicit packaged workbench artifact binding required')
        digest=os.environ['N2L_WORKBENCH_SHA256'];data=Path(artifact).read_bytes()
        self.assertEqual(host.digest(data),digest);self.assertGreater(len(data),32768)
        self.assertLessEqual(len(data),262144);host.validate_elf(data)
        ctl=tui.Controller();plans={}
        with patch.object(tui.core,'read_program_plan',side_effect=AssertionError('legacy bounded reader forbidden')),patch.object(ctl,'submit') as submit:
            for name in ('upload-workbench','workbench'):
                ctl.command('/'+name+' '+str(artifact)+' '+digest+' /tmp/n2lwb103a/relay')
                snapshot,plan=ctl.pending_program
                self.assertEqual(snapshot,data);self.assertEqual(plan['bytes'],len(data));self.assertEqual(plan['sha256'],digest)
                self.assertEqual(plan['op'],name);plans[name]=plan
            submit.assert_not_called()
        self.assertNotEqual(plans['upload-workbench']['confirmation'],plans['workbench']['confirmation'])
        self.assertLessEqual(plans['upload-workbench']['commands'],1375)
        self.assertLessEqual(plans['upload-workbench']['max_line_bytes'],1024)
        self.assertEqual(plans['workbench']['protocol_revision'],2)
        output=os.environ.get('N2L_WORKBENCH_PLAN_EVIDENCE')
        if output:Path(output).write_text(json.dumps(plans,indent=2)+'\n')

    def test_not_ready_refuses_without_consuming_identity_or_latching_uncertainty(self):
        self.mail.file_ready=False
        with self.assertRaises(ValueError):self.remote.upload(self.result)
        self.assertEqual(self.remote.job,0);self.assertFalse(self.remote.file_fault);self.assertFalse(self.mail.calls)
    def test_stale_complete_and_rejected_mailbox_never_retry(self):
        self.remote.upload(self.result);event=self.file_event();self.remote.complete('file',event);count=len(self.mail.calls)
        self.remote.complete('file',event);self.assertTrue(self.remote.file_fault);self.assertEqual(len(self.mail.calls),count)
        other=RemoteOperations(self.mail,self.f,self.c)
        with self.assertRaises(ValueError):other.upload(self.result)
        self.assertTrue(other.file_fault)

if __name__=='__main__':unittest.main()
