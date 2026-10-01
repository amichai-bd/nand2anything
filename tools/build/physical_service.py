"""Registered SRAM programming service shared by physical campaign clients.

No command supplied by a dashboard request is executed. The server-stored plan,
native reservation and exact campaign/token are rechecked at every boundary.
"""
import hashlib
import json
import os
from pathlib import Path
import stat
import threading
import time

from . import (campaign_store, fpga_program, physical_actions,
               physical_executor, physical_ownership, physical_uart, regression,
               run_history)


class Service:
    def __init__(self, database, approved, token):
        self.database, self.approved, self.token = Path(database), approved, token
        self.cid = approved['campaign_id']
        self.native = approved['programmer_plan']
        self.mode = 'acquire'
        self.reservation = None

    def authorize(self, token, native):
        if token != self.token or native != self.native:
            raise ValueError('native action differs from bound server approval')
        with campaign_store.Store(self.database, readonly=True) as store:
            row = store.db.execute('SELECT * FROM campaigns WHERE id=?', (self.cid,)).fetchone()
            claims = [dict(item) for item in store.db.execute(
                'SELECT * FROM physical_resource_claims WHERE campaign_id=?', (self.cid,))]
        required = {'acquire': ('PREPARING',), 'execute': ('RUNNING',),
                    'attach': ('RUNNING',), 'cancel': ('RUNNING',),
                    'release': ('COMPLETED', 'RUNNING')}[self.mode]
        if (row is None or row['status'] not in required or row['hold']
                or json.loads(row['preview']) != self.approved
                or not claims or {item['resource'] for item in claims} != set(self.approved['resources'])
                or any(item['token'] != token or item['state'] != 'RESERVED' for item in claims)):
            raise ValueError('physical campaign approval/ownership no longer valid')
        if self.mode in ('execute', 'attach', 'cancel'):
            from .campaign_supervisor import alive
            if not alive(json.loads(row['owner'])) or (self.mode == 'execute' and row['command'] == 'cancel'):
                raise ValueError('physical campaign owner lost or cancellation requested')
        if self.mode not in ('cancel', 'release'):
            self._binding()

    def _binding(self):
        path = self.approved['binding_path']
        facts = self.approved['physical_plan']
        if (hashlib.sha256(fpga_program._regular(path, 65536)).hexdigest() != facts['inputs'][path]
                or facts['inputs']['policy:exclusive-bench-session'] !=
                hashlib.sha256(physical_actions.BENCH_POLICY.encode()).hexdigest()
                or len(facts['actions']) != 1 or facts['actions'][0]['id'] != physical_actions.PROGRAM
                or facts['actions'][0]['effects'] != list(physical_actions.EFFECTS)
                or facts['actions'][0]['argv'] != self.native['program_argv']):
            raise ValueError('physical binding/policy/registered action changed; new approval required')

    def acquire(self, event):
        self.authorize(self.token, self.native)
        if 'native_python' not in self.native['spec']:
            raise ValueError('dashboard SRAM programming requires the native Windows UART guardian')
        directory = physical_uart.ownership_directory(self.approved['root'])
        port = self.native['spec']['uart_port']
        guest = directory / ('guest-' + hashlib.sha256(os.fsencode(port)).hexdigest() + '.json')
        if os.path.lexists(directory / (port + '.json')) or os.path.lexists(guest):
            # Definite no-acquisition rejection. Later errors, including a race
            # after this observation, are UNKNOWN and keep all claims.
            raise physical_executor.BusyError('UART owner or guest quarantine already present')
        try:
            self.reservation = fpga_program.acquire(self.native, authorization=self.token,
                                                    authorize=self.authorize, event=event)
        except fpga_program.NativeBusy as error:
            # Only the native client's verified no-handle/exit/guard-removal
            # result permits ordinary admission rejection, never generic Busy.
            if (error.proof.get('approval_id') != self.token or error.proof.get('guard_released') is not True
                    or error.proof.get('native_exit_verified') is not True):
                raise ValueError('native refusal cleanup proof is not bound to this campaign') from error
            raise physical_executor.BusyError(str(error)) from error
        return self.reservation

    def validate(self, reservation):
        self.authorize(self.token, self.native)
        fpga_program.validate_reserved(self.native, reservation)
        self.reservation = reservation
        return True

    def quarantine(self, reason):
        # The shared guard already blocks TUI admission. Preserve it even if
        # changing its state fails; never replace/remove an uncertain guard.
        if self.reservation is not None:
            try:
                physical_uart.Lease.attach(self.approved['root'], self.native['spec']['uart_port'],
                                           self.reservation['record']).unknown(reason)
            except (OSError, ValueError, physical_uart.Busy):
                pass
        with campaign_store.Store(self.database) as store, store.db:
            store.db.execute('BEGIN IMMEDIATE')
            physical_ownership.quarantine(store, self.cid, self.token, reason)

    def abort_unstarted(self, event):
        self.mode = 'cancel'
        return fpga_program.abort_reserved(self.native, self.reservation,
            authorization=self.token, authorize=self.authorize, event=event)

    def release(self):
        """Called only after executor evidence commits; native guard closes last."""
        self.mode = 'release'
        self.authorize(self.token, self.native)
        events = []
        with run_history.History(self.database) as history:
            rid = history.start('physical-release', 'physical', self.approved.get('revision') or 'unknown',
                metadata=dict(kind='physical', campaign=self.cid, resources=self.approved['resources']))
        started = time.monotonic()
        def event(value):
            events.append(value)
            with run_history.History(self.database) as history, history.db:
                changed = history.db.execute("UPDATE runs SET metadata=? WHERE id=? AND finished IS NULL",
                    (json.dumps(dict(kind='physical', campaign=self.cid, resources=self.approved['resources'],
                                     events=events)), rid))
                if changed.rowcount != 1:
                    raise run_history.RecordingError('release recorder is no longer active')
        completion = fpga_program.close_native(self.native, self.reservation,
            authorization=self.token, authorize=self.authorize, event=event)
        event(dict(kind='native-closed', completion=completion))
        # Commit native CLOSED/exit evidence before the shared guard is removed.
        # release_guard performs a second native identity/exit check itself.
        def before_guard_removal(value):
            event(value)
            with run_history.History(self.database) as history:
                history.finish(rid, 'PASS', time.monotonic() - started, 0)
            with campaign_store.Store(self.database) as store, store.db:
                store.db.execute('BEGIN IMMEDIATE')
                physical_ownership.release(store, self.cid, self.token, completion,
                                           verify_native_completion=lambda proof, rows: proof == completion)
        fpga_program.release_guard(self.native, self.reservation, completion,
            authorization=self.token, authorize=self.authorize, event=before_guard_removal)
        # There are deliberately no required DB writes after native guard removal.
        return True


class LeaseService:
    def __init__(self, database, approved):
        self.database, self.approved = database, approved

    def acquire(self, cid, resources):
        if cid != self.approved['campaign_id'] or set(resources) != set(self.approved['resources']):
            raise ValueError('executor requested different physical resources')
        with campaign_store.Store(self.database, readonly=True) as store:
            row = store.db.execute('SELECT * FROM physical_reservations WHERE campaign_id=?', (cid,)).fetchone()
            campaign = store.db.execute('SELECT command FROM campaigns WHERE id=?', (cid,)).fetchone()
        if row is None:
            raise ValueError('native reservation missing; manual recovery required')
        lease = Service(self.database, self.approved, row['token'])
        cancelling = campaign is not None and campaign['command'] in ('cancel', 'stop_after')
        lease.mode = 'cancel' if cancelling else 'attach'
        if cancelling:
            lease.authorize(lease.token, lease.native)
            # abort_reserved verifies the original descriptor and absence of
            # stage evidence. Current image/binding drift must not prevent
            # close-only cleanup or authorize a new tool invocation.
            lease.reservation = json.loads(row['descriptor'])
        else:
            lease.validate(json.loads(row['descriptor']))
        return lease


class Adapter:
    def __init__(self, approved):
        self.approved = approved
        self.lease = None

    def validate(self, approved, lease):
        if approved != self.approved:
            raise ValueError('executor substituted physical plan')
        lease.mode = 'execute'
        lease.validate(lease.reservation)
        self.lease = lease

    def execute(self, action, *, log_path, cancelled, stage):
        if action != self.approved['physical_plan']['actions'][0] or self.lease is None:
            raise ValueError('unregistered physical action')
        log_path = Path(log_path)
        run_history._no_symlinks(log_path)
        log_path.parent.mkdir(parents=True, exist_ok=False)
        finished = threading.Event()
        errors = []
        source = Path(self.approved['programmer_plan']['output'])
        def copy_logs():
            offsets = {}
            identities = {}
            drain_deadline = None
            try:
                with log_path.open('xb') as output:
                    while True:
                        draining = finished.is_set()
                        if draining and drain_deadline is None:
                            drain_deadline = time.monotonic() + 2
                        if draining and time.monotonic() >= drain_deadline:
                            raise ValueError('native log tail did not drain within two seconds')
                        copied = False
                        for name in ('identify.log', 'program.log', 'guardian.log'):
                            path = source / name
                            run_history._no_symlinks(path)
                            try:
                                fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
                                with os.fdopen(fd, 'rb') as stream:
                                    info = os.fstat(stream.fileno())
                                    if not stat.S_ISREG(info.st_mode):
                                        raise ValueError('native log must be a regular file')
                                    identity = (info.st_dev, info.st_ino)
                                    if identities.setdefault(name, identity) != identity or info.st_size < offsets.get(name, 0):
                                        raise ValueError('native log replaced or truncated')
                                    stream.seek(offsets.get(name, 0))
                                    data = stream.read(65536)
                                    offsets[name] = stream.tell()
                            except FileNotFoundError:
                                continue
                            output.write(data)
                            copied |= bool(data)
                        output.flush()
                        if draining and not copied:
                            return
                        if not draining:
                            finished.wait(.1)
            except Exception as error:
                errors.append(str(error))
        follower = threading.Thread(target=copy_logs, daemon=True)
        follower.start()
        begin = time.monotonic()
        def event(value):
            if errors:
                raise run_history.RecordingError('live output recording failed: ' + errors[0])
            stage.event(value)
        try:
            result = fpga_program.execute(self.lease.native, authorization=self.lease.token,
                authorize=self.lease.authorize, event=event, cancel_requested=cancelled,
                reservation=self.lease.reservation, defer_release=True)
        finally:
            finished.set()
            follower.join(timeout=3)
        safe = bool(result.get('release_deferred') and result['status'] != 'UNKNOWN'
                    and not result.get('recording_error') and not errors and not follower.is_alive())
        status = result['status'] if safe else 'INTERRUPTED'
        return regression.Outcome(status, time.monotonic() - begin,
            result.get('reason', '') or (errors[0] if errors else 'native programmer returned'),
            dict(safe_terminal=safe, actual_result=result.get('actual_program_result', 'UNKNOWN'),
                 native_result=result, recording_failed=bool(errors)))
