"""Local HOST/Build tabs. This worker has no Session or transport reference."""
from pathlib import Path
import queue
import json
import os
import shlex
import threading
import textwrap
import uuid

from src.nand2linux.tools import n2l_workbench as host
from src.nand2linux.tools import n2l_workbench_preview as preview


class Workbench:
    def __init__(self, directory, manifest=None, *, planner=None, builder=None):
        self.browser = host.HostBrowser(directory)
        from .n2l_console_programs import PROJECT, SourceBrowser
        self.source_browser = SourceBrowser(PROJECT / 'sw/demos')
        from .n2l_saved_builds import SavedBuilds, CopyEstimates
        self.saved_store = SavedBuilds()
        self.saved_rows = []
        self.saved_offset = 0
        self.saved_id = None
        self.selected_executable = None
        self.browser_revision = 0
        self.saved_pending = False
        self.build_view = 'sources'
        self.copy_estimates = CopyEstimates()
        self.program = None
        self.source_revision = 0
        self.build_message = 'Select a demo or browse to a custom C file.'
        self.manifest = Path(manifest).absolute() if manifest else None
        self.planner = planner or host.plan_build
        self.builder = builder or host.build
        self.remote = None
        self.preview = None
        self.command = None
        self.tab = 'Terminal'
        self.entries, self.total, self.offset, self.cursor = [], 0, 0, 0
        self.loaded = False
        self.scroll = 0
        self.plan = self.result = None
        self._last_build_plan_json = None
        self.job_output = None
        self.diagnostics = ''
        self.message = 'Browse the drop box, check files or folders, then Copy to FPGA; editing is external.'
        self.thread = None
        self.operation_id = 0
        self.active_operation = None
        self.lifecycle = None
        self.cancelled = threading.Event()
        self.messages = queue.Queue(maxsize=1)
        self.data_uploads = []  # completed data uploads awaiting the controller's evidence record
        self._pending_data = None
        self._recorded_upload = None

    @property
    def selected_source(self):
        if self.selected_executable is not None:
            return None
        return Path(self.program['path']) if self.program else self.browser.selected

    @property
    def selected_file(self):
        return self.selected_executable or self.selected_source

    @property
    def last_build_plan(self):
        """Detached inspection value; callers cannot mutate the retained plan."""
        return json.loads(self._last_build_plan_json) if self._last_build_plan_json else None

    def select_source(self, path, program=None):
        if self.busy:
            raise host.WorkbenchError('finish or cancel the current host job first')
        path = Path(path).absolute()
        data = host.source_bytes(path)
        self.saved_id = None
        self.selected_executable = None
        self.program = None
        self.browser.selected = self.browser.selected_sha256 = None
        self.plan = self.result = self.job_output = None
        self._last_build_plan_json = None
        self.diagnostics = ''
        self.source_revision += 1
        self.build_message = 'No source selected'
        self.program = dict(program or dict(name=path.name, description='Custom C source',
                            controls='Controls are defined by this source.', arguments=''),
                            path=str(path), sha256=host.digest(data))
        self.build_message = 'Ready to Build. Copy and Run are separate.'

    def prepare_selected(self, compile=True):
        """One worker/job spans fresh planning and optional compilation."""
        if self.busy:
            raise host.WorkbenchError('finish or cancel the current host job first')
        source = self.selected_source
        self.saved_id = None
        self.plan = self.result = None
        self._last_build_plan_json = None
        self.diagnostics = ''
        self.job_output = self.saved_store.root / uuid.uuid4().hex
        self.source_revision += 1
        self.build_message = 'Planning selected source…'
        if not source or not self.manifest:
            self.build_message = 'ERROR select a .c source and supply --sdk-manifest'
            raise host.WorkbenchError(self.build_message)
        def task():
            plan = self.planner(source, self.manifest, self.job_output)
            if self.cancelled.is_set():
                raise host.WorkbenchError('build cancelled')
            self._last_build_plan_json = json.dumps(plan.summary(), sort_keys=True)
            if self.program:
                self.program['sha256'] = plan.source_sha256
            if not compile:
                return plan
            self.build_message = 'Compiling selected snapshot…'
            result = dict(self.builder(plan, cancel=self.cancelled),
                          source=str(source), source_sha256=plan.source_sha256)
            if self.cancelled.is_set():
                raise host.WorkbenchError('build cancelled')
            if result.get('sdk_sha256'):
                self.build_message = 'Publishing validated executable…'
                published = self.saved_store.publish(result)
                result = dict(result, artifact=str(published))
                from .n2l_console_programs import SourceBrowser
                browser = SourceBrowser(published.parent)
                browser.navigate(published.parent, selected=published.name)
                return result, browser
            return result
        self._start('Build' if compile else 'Plan', task)

    def attach_remote(self, controls, file_wire, child_wire):
        """Explicit new workbench composition only; never probe/upgrade live v1."""
        from .n2l_workbench_remote import RemoteOperations
        if self.remote is not None:
            raise ValueError('remote controller already bound')
        self.remote = RemoteOperations(controls, file_wire, child_wire)

    def remote_event(self, kind, value):
        if self.remote is None:
            return
        if kind in ('file-complete', 'child-complete'):
            self.remote.complete(kind.split('-')[0], value)
            uploaded = self.remote.uploaded
            if (kind == 'file-complete' and uploaded is not None and uploaded is not self._recorded_upload
                    and uploaded.get('kind') == 'data' and self._pending_data is not None):
                # Publication succeeded: hand the snapshot + published identity to the controller sink.
                self._recorded_upload = uploaded
                self.data_uploads.append(dict(self._pending_data, job=self.remote.job, published=uploaded['path'],
                                              published_sha256=uploaded['sha256'], published_bytes=uploaded['bytes']))
                self._pending_data = None
        elif kind == 'file-progress':
            self.remote.progress(value)
        elif kind in ('file-event', 'child-event'):
            unknown = value.outcome == 3 if kind == 'file-event' else value.state == self.remote.c.State.UNKNOWN
            if unknown:
                self.remote.uncertain(kind.split('-')[0], f'errno={value.error}')
        elif kind in ('file-uncertain', 'child-uncertain'):
            self.remote.uncertain(kind.split('-')[0], value)

    def remote_command(self, text):
        if self.remote is None:
            raise ValueError('new capability-matched workbench session required')
        name, _, value = text.partition(' ')
        if name in ('reserve', 'run') and not getattr(self.remote.controls, 'interactive', True):
            raise ValueError('interactive reserved-child commands require explicit relay backend; close Files for confirmed UART Run')
        if name == 'upload-data':
            fields=shlex.split(value)
            if not 1<=len(fields)<=2: raise ValueError('upload-data PATH [0600]')
            mode=int(fields[1],8) if len(fields)==2 else 0o600
            if self.browser.selected_data is None:
                raise ValueError('upload-data requires a HOST data snapshot (press T on a host file)')
            snapshot=dict(path=str(self.browser.selected_data),sha256=self.browser.selected_data_sha256,bytes=self.browser.selected_data_bytes)
            self.remote.upload_data(snapshot,fields[0],mode)
            self._pending_data=dict(snapshot,destination=fields[0],mode=mode)
        elif name == 'upload':
            fields=shlex.split(value)
            path=fields[0] if fields else '/host/hello'
            mode=int(fields[1],8) if len(fields)==2 else 0o700
            if len(fields)>2 or not self.result:
                raise ValueError('upload PATH MODE requires a validated Build result')
            self.remote.upload(self.result,path,mode)
        elif name == 'list':
            fields=shlex.split(value) if value else []
            if len(fields)>1: raise ValueError('list [DIR]')
            self.remote.browse(fields[0] if fields else '/host')   # quoted names with spaces list like any other
        elif name == 'inspect':
            fields=shlex.split(value)
            if len(fields)!=1: raise ValueError('inspect GUEST_PATH')
            self.remote.inspect(fields[0])
        elif name == 'rm':
            fields=shlex.split(value)
            if len(fields)!=1: raise ValueError('rm /host/NAME')
            self.remote.rm(fields[0])
        elif name == 'delete-guest':
            fields=shlex.split(value)
            if len(fields)!=1: raise ValueError('delete-guest GUEST_PATH')
            self.remote.delete_guest(fields[0])
        elif name == 'download':
            fields=shlex.split(value)
            if len(fields) not in (2,4): raise ValueError('download GUEST LOCAL [OFFSET LENGTH]')
            self.remote.read(fields[0],fields[1],offset=int(fields[2]) if len(fields)==4 else 0,
                             length=int(fields[3]) if len(fields)==4 else 256*1024)
        elif name == 'reserve':
            config=json.loads(value)
            if not isinstance(config,dict) or set(config)!={'argv','cwd'} or not isinstance(config['argv'],list) or not all(isinstance(a,str) for a in config['argv']) or not isinstance(config['cwd'],str):
                raise ValueError('reserve {"argv":["/tmp/hello"],"cwd":"/tmp"}')
            self.remote.reserve(config['argv'],config['cwd'])
        elif name == 'run' and not value: self.remote.child_action('run')
        elif name == 'cancel-child' and not value: self.remote.child_action('cancel')
        elif name == 'cleanup-child' and not value: self.remote.child_action('cleanup')
        elif name == 'cancel-file' and not value: self.remote.cancel_file()
        elif name == 'rename': self.remote.rename(value)
        else: raise ValueError('unknown Files command')

    @property
    def busy(self):
        return self.thread is not None

    def _start(self, operation, task):
        if self.busy:
            self.message = 'HOST job is busy; C cancels it.'
            return
        self.cancelled.clear()
        self.active_operation = operation
        self.message = operation + ' in progress'

        def work():
            value, error, diagnostics = None, None, ''
            try:
                value = task()
            except Exception as exc:
                error = str(exc)
            if operation == 'Build':
                try:
                    diagnostics = host.regular_bytes(self.job_output/'diagnostics.log', 65536).decode('utf-8', 'replace')
                except FileNotFoundError:
                    pass  # validation may fail before a compiler is launched
                except (OSError, ValueError) as exc:
                    error = f'{error or "Build"}; cannot read diagnostics: {exc}'
            self.messages.put((operation, value, error, diagnostics))

        self.thread = threading.Thread(target=work, name='n2l-host-workbench', daemon=True)
        self.operation_id += 1
        if self.lifecycle:
            self.lifecycle('started', self.operation_id, operation, None, None)
        self.thread.start()

    def poll(self):
        if not self.busy:
            return
        try:
            operation, value, error, diagnostics = self.messages.get_nowait()
        except queue.Empty:
            return
        self.thread.join()
        self.thread = None
        completed_browser = None
        if operation == 'Build' and isinstance(value, tuple):
            value, completed_browser = value
        if self.lifecycle:
            self.lifecycle('finished', self.operation_id, operation, value, error or ('cancelled' if self.cancelled.is_set() else None))
        if operation == 'Preview':
            if self.preview is not None and not self.cancelled.is_set():
                if error:self.preview.error=error
                else:self.preview=value
            return  # preview cannot invalidate source selection, plan or Build result
        if operation in ('Build', 'Plan'):
            self.diagnostics = diagnostics
        if self.cancelled.is_set() or error:
            if operation in ('Build', 'Plan'):
                self.plan = self.result = None
            self.message = 'HOST job cancelled' if self.cancelled.is_set() else 'ERROR ' + error
        elif operation == 'Browse':
            self.entries, self.total = value
            self.cursor = min(self.cursor, max(0, len(self.entries)-1))
            self.loaded = True
            self.message = 'Drop box listed. Check files or folders, then Copy to FPGA.'
        elif operation == 'Plan':
            self.plan = value
            self.message = 'Plan ready. Review argv and output; B builds explicitly.'
        elif operation == 'Build':
            self.result = value
            if value.get('sdk_sha256') and self.job_output and self.job_output.parent == self.saved_store.root:
                self.saved_id = None
                self.selected_executable = Path(value['artifact'])
                self.build_view = 'ready'
                if completed_browser is not None:
                    self.source_browser = completed_browser
                self.browser_revision += 1
            self.message = 'Build validated locally; Copy to FPGA Inbox next.'

        if operation in ('Build', 'Plan'):
            self.build_message = self.message

    def refresh(self):
        self.loaded = False
        self.entries = []
        self._start('Browse', lambda: self.browser.page(self.offset))

    def action(self, action):
        """All actions are local. Tab changes never cancel or command the guest."""
        if action == 'cycle':
            tabs = ('Terminal', 'HOST', 'Build', 'Files') if self.remote else ('Terminal', 'HOST', 'Build')
            self.tab = tabs[(tabs.index(self.tab)+1) % len(tabs)]
            if self.tab == 'HOST' and not self.loaded and not self.busy:
                self.refresh()
            return
        if action == 'cancel':
            if self.busy:
                self.cancelled.set()
                self.message = 'Cancelling HOST job; waiting for owned worker.'
            return
        if self.busy:
            return
        try:
            if action == 'preview':
                receipt = None
                if self.tab == 'HOST' and self.entries:
                    entry = self.entries[self.cursor]
                    if entry.kind != 'file':raise host.WorkbenchError('Preview requires an ordinary file')
                    path = self.browser._child(entry.name)
                    def read_host_preview():
                        data, size = self.browser.read(entry.name, preview.LIMIT, 0)
                        return preview.Preview(str(path), 'HOST file', data, size)
                elif self.tab == 'Files' and self.remote and self.remote.download:
                    receipt = dict(self.remote.download)
                    path = Path(receipt['path'])
                else:raise host.WorkbenchError('No completed verified download to preview')
                self.preview = preview.Preview(str(path), 'Verifying guest download' if receipt else 'HOST file')
                self._start('Preview', (lambda: preview.load(path, receipt)) if receipt else read_host_preview)
                return
            if self.tab == 'HOST':
                if action == 'up':
                    self.cursor = max(0, self.cursor-1)
                elif action == 'down':
                    self.cursor = min(max(0, len(self.entries)-1), self.cursor+1)
                elif action in ('previous', 'next'):
                    self.offset = max(0, self.offset-100) if action == 'previous' else min(self.offset+100, max(0, (self.total-1)//100*100))
                    self.cursor = 0
                    self.refresh()
                elif action == 'refresh':
                    self.refresh()
                elif action == 'parent':
                    self.browser.parent()
                    self.offset = self.cursor = 0
                    self.refresh()
                elif action == 'data' and self.entries:
                    entry = self.entries[self.cursor]
                    if entry.kind != 'file':
                        raise host.WorkbenchError('data snapshot requires a regular file')
                    self.browser.select_data(entry.name)
                    self.message = (f'Data snapshot: {entry.display} {self.browser.selected_data_bytes} B sha256 '
                                    f'{self.browser.selected_data_sha256}; Files :upload-data /host/NAME 0600')
                elif action == 'enter' and self.entries:
                    entry = self.entries[self.cursor]
                    if entry.kind == 'directory':
                        self.browser.enter(entry.name)
                        self.offset = self.cursor = 0
                        self.refresh()
                    else:
                        self.plan = self.result = None
                        self._last_build_plan_json = None
                        self.job_output, self.diagnostics = None, ''
                        self.browser.select(entry.name)
                        self.program = None
                        self.source_revision += 1
                        self.tab = 'Build'
                        self.message = 'Source selected; P validates SDK and prepares a build plan.'
            elif self.tab == 'Build':
                if action in ('up', 'previous'):
                    self.scroll = max(0, self.scroll-1)
                elif action in ('down', 'next'):
                    self.scroll += 1
                elif action == 'plan':
                    self.scroll = 0
                    self.plan = self.result = None
                    self._last_build_plan_json = None
                    self.job_output, self.diagnostics = None, ''
                    if not self.browser.selected or not self.manifest:
                        raise host.WorkbenchError('select a .c source and supply --sdk-manifest')
                    source = self.browser.selected
                    output = host.WORKDIR / 'host-builds' / uuid.uuid4().hex
                    self._start('Plan', lambda: self.planner(source, self.manifest, output))
                elif action == 'build':
                    if self.plan is None:
                        raise host.WorkbenchError('P must prepare a valid plan before Build')
                    plan, self.plan = self.plan, None  # one use; output cannot be overwritten
                    self.result = None
                    self.job_output = plan.output
                    self._start('Build', lambda: self.builder(plan, cancel=self.cancelled))
        except (OSError, ValueError) as exc:
            self.message = 'ERROR ' + str(exc)

    def key(self, key, curses):
        """True means consumed locally, including unknown keys on HOST/Build."""
        if self.preview is not None:
            if self.preview.key(key,curses):
                if self.busy and self.active_operation == 'Preview':self.cancelled.set()
                self.preview=None
            return True  # includes mouse, toolbar shortcuts, Ctrl-backslash and resize
        if key == '\x1c':  # Ctrl-backslash; reserved local tab switch
            self.action('cycle')
            return True
        if self.tab == 'Terminal':
            return False
        if self.tab == 'Files':
            if self.command is not None:
                if key in ('\n','\r',curses.KEY_ENTER):
                    command,self.command=self.command,None
                    try: self.remote_command(command)
                    except (OSError, ValueError, KeyError, TypeError) as exc: self.message='ERROR '+str(exc)
                elif key == '\x1b': self.command=None
                elif key in (curses.KEY_BACKSPACE,'\x7f','\b'): self.command=self.command[:-1]
                elif isinstance(key,str) and key.isprintable() and len(self.command)<16384: self.command+=key
            elif key == ':': self.command=''
            elif key in ('v','V'):self.action('preview')
            return True
        actions = {curses.KEY_UP: 'up', curses.KEY_DOWN: 'down',
                   curses.KEY_PPAGE: 'previous', curses.KEY_NPAGE: 'next',
                   curses.KEY_BACKSPACE: 'parent', '\x7f': 'parent', '\b': 'parent',
                   '\n': 'enter', '\r': 'enter', curses.KEY_ENTER: 'enter',
                   'r': 'refresh', 'p': 'plan', 'b': 'build', 'v': 'preview', 'd': 'data', 'c': 'cancel', '\x03': 'cancel'}
        self.action(actions.get(key.lower() if isinstance(key, str) else key, 'ignore'))
        return True

    def lines(self, height, width=80):
        if self.preview is not None:return self.preview.lines(height,width)
        rows = [f'Terminal | HOST | Build | Files   active: {self.tab}   Ctrl-\\ cycles tabs',
                self.message]
        if self.tab == 'Files' and self.remote:
            rows += [self.remote.file_status, self.remote.child_status,
                     '/host is the host mailbox: Linux reads it (read-only, noexec) and copies files out to run them.',
                     'Read/list uses guest Linux permissions. Terminal remains actual VGA.',
                     ':upload /host/hello 0700    :rename hello2    :cancel-file',
                     ':upload-data /host/NAME 0600 (HOST data snapshot; any content; no Run)',
                     ':reserve {"argv":["/bin/cp","/host/hello","/tmp/hello"],"cwd":"/tmp"}    :run   (copy out)',
                     ':reserve {"argv":["/tmp/hello"],"cwd":"/tmp"}    :run   (run the copy)',
                     ':list /host    :download /host/hello LOCAL [OFFSET LENGTH]    :rm /host/NAME (host-only delete)',
                     'V: Preview last completed verified download locally (no guest read)',
                     ':cancel-child (unlaunched)    :cleanup-child (explicit termination)',
                     'Input: '+(':'+self.command if self.command is not None else ': opens command entry')]
            rows += [os.fsdecode(name) for name in self.remote.entries]
            return [host.display_name(str(row)) for row in rows[:height]]
        if self.tab == 'HOST':
            rows += [str(self.browser.directory),
                     'Arrows: select  Enter: open/select  D: data snapshot  V: Preview  Backspace: parent  PgUp/PgDn: page  R: refresh',
                     'Data snapshot: '+(f'{self.browser.selected_data} {self.browser.selected_data_bytes} B sha256 {self.browser.selected_data_sha256}' if self.browser.selected_data else '(none)')]
            count = max(1, height-5)
            start = max(0, self.cursor-count+1)
            rows += [('> ' if i == self.cursor else '  ') + f'{e.kind:9} {e.display}'
                     for i, e in enumerate(self.entries) if start <= i < start+count]
            rows += [f'{self.offset+min(len(self.entries), 1)}-{self.offset+len(self.entries)} of {self.total}']
        else:
            rows += ['Source: ' + str(self.browser.selected or '(none)'),
                     'SDK manifest: ' + str(self.manifest or '(unavailable; --sdk-manifest required)'),
                     'P: prepare plan  B: build displayed plan  C: cancel HOST job',
                     'Files tab: explicit upload, reserve and Run on a matched new session.' if self.remote else 'HOST only; matched remote controls not attached.']
            if self.plan:
                rows += ['Source SHA256: ' + self.plan.source_sha256,
                         'SDK SHA256: ' + self.plan.sdk.identity,
                         'Output: ' + str(self.plan.output), 'Argv: ' + shlex.join(self.plan.argv)]
            if self.result:
                rows += ['Artifact: ' + self.result['artifact']]
            if self.job_output:
                rows += ['Job output: ' + str(self.job_output),
                         'Diagnostics: ' + (self.diagnostics or '(none)')]
            safe = [host.display_name(str(row)) for row in rows]
            wrapped = [part for row in safe[1:] for part in textwrap.wrap(row, max(1, width-1)) or ['']]
            self.scroll = min(self.scroll, max(0, len(wrapped)-max(1, height-2)))
            return ([safe[0]] + wrapped[self.scroll:self.scroll+max(0, height-2)] +
                    ['Up/Down: scroll plan; Ctrl-\\: tabs'])[:height]
        return [host.display_name(str(row)) for row in rows[:height]]

    def close(self):
        self.cancelled.set()
        if self.thread:
            self.thread.join(timeout=35)
            if self.thread.is_alive():
                raise host.WorkbenchError('HOST worker has not stopped')
