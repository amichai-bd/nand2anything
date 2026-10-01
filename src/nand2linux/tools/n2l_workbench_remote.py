"""UI-owned operation sequences over injected Pump mailboxes; no transport I/O."""
import errno
from collections import deque
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import stat
import time
from . import n2l_digest as digests
from . import n2l_workbench as host
from .n2l_file_service import HOST_WRITE, guest_path, offered_write, inbox_stage, inbox_write, visible_path, write_path
from .n2l_workbench_channel import Chain, Stream
from .n2l_files_workspace import file_limit

# Host pacing bound, not a change to the interoperable <=128-byte wire payload:
# the largest fragment whose FILE CHUNK/PATH/RETARGET frame encodes to exactly the
# Pump's 128-byte native paced-write cap (CHILD DATA encodes to 124). #108.
HOST_FRAGMENT = 85


@dataclass(frozen=True)
class StatAbsent:
    """Exact optional STAT ENOENT, acknowledged and terminally cancelled."""
    path: str


class RemoteOperations:
    def __init__(self, controls, file_wire, child_wire, *, clock=time.monotonic):
        self.controls, self.f, self.c = controls, file_wire, child_wire
        self.clock = clock
        self.transfer = None  # dict(verb, total, sent, acknowledged, started) for the Files tab
        self.job = self.reservation = 0
        self.file_generation = self.child_generation = 0
        self.file_steps = self.child_steps = None
        self.file_pending = self.child_pending = None
        self.file_status = 'Ready; no file operation'
        self.child_status = 'IDLE'
        self.file_fault = self.child_fault = False
        self.child_state = None
        self.file_open = False
        self.cancel_requested = False
        self.conflict = False
        self.path = '/host/hello'
        self.entries = []
        self.listed_path = None
        self.listed_truncated = False
        self.stat_result = None
        self._optional_stat_job = None
        self.download = None
        self.deleted = None
        self.uploaded = None
        self._upload = None
        self._upload_wire = None

    def uncertain(self, channel, reason):
        if channel == 'file':
            self.file_fault = True
            self.file_status = 'UNKNOWN: '+str(reason)+'; no replay or guessed cleanup'
            self.file_steps = self.file_pending = None
        else:
            self.child_fault = True
            self.child_state = self.c.State.UNKNOWN
            self.child_status = 'UNKNOWN: '+str(reason)+'; slot cannot be reused'
            self.child_steps = self.child_pending = None

    def _idle(self, channel):
        if not getattr(self.controls, channel+'_ready', True):
            raise ValueError('matched workbench service is not ready')
        if getattr(self, channel+'_fault') or getattr(self, channel+'_pending') is not None or getattr(self, channel+'_steps') is not None:
            raise ValueError(channel+' operation unavailable; no replay')

    def _advance(self, channel, event=None):
        steps = getattr(self, channel+'_steps')
        try:
            request = next(steps) if event is None else steps.send(event)
        except StopIteration:
            setattr(self, channel+'_steps', None)
            return
        setattr(self, channel+'_pending', request)
        try:
            submit = self.controls.submit_file if channel == 'file' else self.controls.submit_child
            submit(self.job if channel == 'file' else self.reservation, request)
        except Exception as exc:
            self.uncertain(channel, 'mailbox submission rejected: '+str(exc))
            raise

    def _stat_absent(self, event):
        # Only the optional STAT job may consume this one worker failure. The
        # Pump has already checked session/job/request/generation and sent ACK.
        return (self._optional_stat_job == self.job and
                event.operation == self.f.Operation.COMMIT and
                (event.outcome, event.state, event.cleanup, event.phase, event.error) ==
                (2, 9, 0, 1, errno.ENOENT) and
                event.sequence == event.offset == event.count == 0 and not event.data)

    def _stat_cleanup(self, event):
        if (event.operation != self.f.Operation.CANCEL or event.outcome != 1 or
                event.state != 8 or event.cleanup != 2 or event.error or
                event.sequence or event.offset or event.count or event.data):
            raise ValueError('optional stat cancellation did not prove terminal cleanup')

    def complete(self, channel, event):
        """Called on UI thread only after Pump publishes full on-time ACK completion."""
        if getattr(self, channel+'_fault'):
            return
        try:
            if (channel == 'file' and isinstance(event, Stream) and event is self.file_pending
                    and event.cancelled and event.issued == 0 and event.last is None):
                # No stream request was issued: preserve generation and send the
                # real CANCEL for the already-open file job, never invent a receipt.
                self.file_pending = self.file_steps = None
                self.cancel_requested = False
                self.cancel_file()
                return
            generation = getattr(self, channel+'_generation')
            if (event.generation != generation+1 if not isinstance(event, (Stream, Chain))
                    else event.generation <= generation):
                raise ValueError('completion generation mismatch')
            setattr(self, channel+'_generation', event.generation)
            pending = getattr(self, channel+'_pending')
            if channel == 'child' and pending is None:
                if self.child_state != self.c.State.RUNNING or event.operation != self.child_operation or event.state not in (self.c.State.EXITED,self.c.State.LAUNCH_ERROR,self.c.State.UNKNOWN):
                    raise ValueError('unexpected asynchronous child completion')
                self._child_outcome(event)
                return
            if pending is None or event.operation != pending.operation:
                raise ValueError('unexpected operation completion')
            stream = None
            if isinstance(event, Stream):
                # Pump-driven stream: the completion is the whole acknowledged burst sequence.
                if event is not pending or not event.complete or event.last is None:
                    raise ValueError('unexpected stream completion')
                stream, event = event, event.last
            elif isinstance(event, Chain):
                # Mailbox v3 chain: its outcome is the first non-OK member, else the last.
                if event is not pending or not event.complete:
                    raise ValueError('unexpected chain completion')
                stream, event = event, event.result
            setattr(self, channel+'_pending', None)
            if channel == 'file':
                if event.outcome == 3:
                    self.uncertain('file', f'errno={event.error}, cleanup={event.cleanup}')
                    return
                if stream is not None and stream.failure and event.outcome == 1:
                    self.file_steps = None  # job failed on the host's consistency check
                    self.file_status = 'FAILED: '+stream.failure
                    return
                if event.outcome != 1 and not self._stat_absent(event):
                    self.file_steps = None
                    self.conflict = event.error == errno.EEXIST and event.state == 4 and pending.operation == self.f.Operation.PUBLISH
                    self.file_status = ('Name exists: choose a new basename or Cancel; overwrite unavailable' if self.conflict
                                        else f'FAILED errno={event.error}, cleanup={event.cleanup}; explicit Cancel required')
                    return
            else:
                self._child_outcome(event)
                if self.child_fault:
                    return
            if channel == 'file' and (self.cancel_requested or (stream is not None and stream.cancelled)):
                self.cancel_requested=False
                if event.state == 8 and self._optional_stat_job == self.job:
                    # Owner cancellation during automatic cleanup must not
                    # publish an absence result that could resume Copy.
                    self._stat_cleanup(event)
                    self._optional_stat_job = None
                    self.file_steps = None
                    self.file_open = False
                    self.file_status = 'File job CANCELLED'
                    return
                if event.state not in (7,8):
                    self.file_steps=None
                    self.cancel_file()
                    return  # never cancel an already published/terminal job
            self._advance(channel, stream if stream is not None else event)
        except (ValueError, OSError) as exc:
            self.uncertain(channel, exc)

    def progress(self, value):
        """Honest transferred-versus-acknowledged bytes for an active Pump-driven stream."""
        if self.file_fault or self.file_pending is None:
            return
        self._progress(value['total'], value['sent'], value['acknowledged'],
                       'Uploading' if value['operation'] == 'CHUNK' else 'Downloading',
                       '; cancel requested' if value['cancelled'] else '', staged=value.get('staged'),
                       observed_at=value.get('observed_at'))

    def _progress(self, total, sent, acknowledged, verb, note='', *, staged=None, observed_at=None):
        """Bytes the guest acknowledged are the only delivered bytes; sent may exceed them."""
        now = self.clock() if observed_at is None else observed_at
        if self.transfer is None or self.transfer['verb'] != verb or self.transfer['total'] != total:
            self.transfer = dict(verb=verb, total=total, started=now, sent=0, acknowledged=0,
                                 setup_seconds=max(0, now-getattr(self, 'operation_started', now)))
            self._rate_samples = deque([(now, 0)], maxlen=128)
            self._staged_samples = deque([(now, 0)], maxlen=128)
        # Timestamp acknowledged payload only. BEGIN/setup and SEAL/publication
        # are outside this interval; consumers accept it only with final receipts.
        t = self.transfer
        if acknowledged > t['acknowledged']:
            if 'first_ack_at' not in t:
                t.update(first_ack_at=now, first_ack_bytes=acknowledged)
            t.update(last_ack_at=now, last_ack_bytes=acknowledged)
        self.transfer.update(sent=sent, acknowledged=acknowledged)
        recent_rate = self._sample_rate(self._rate_samples, now, acknowledged)
        self.transfer.update(rate_sampled_at=now, recent_rate_bps=recent_rate,
                             recent_eta_seconds=(total - acknowledged) / recent_rate
                             if recent_rate and not note else None)
        if staged is not None:
            rate = self._sample_rate(self._staged_samples, now, staged)
            self.transfer.update(staged=staged, staged_rate_bps=rate,
                                 staged_eta_seconds=(total - staged) / rate if rate and not note else None)
        elapsed = now-self.transfer['started']
        payload_rate = acknowledged/elapsed if elapsed > 0 and acknowledged else None
        total_elapsed = elapsed+self.transfer['setup_seconds']
        self.transfer.update(payload_seconds=elapsed, elapsed_seconds=total_elapsed,
            payload_rate_bps=payload_rate,
            elapsed_rate_bps=acknowledged/total_elapsed if total_elapsed > 0 and acknowledged else None,
            eta_seconds=(total-acknowledged)/payload_rate if payload_rate and not note else None)
        rate = f'{payload_rate:.0f} B/s acknowledged' if payload_rate else 'rate pending'
        if self.transfer['eta_seconds'] is not None and acknowledged < total:
            rate += f"; payload ETA {self.transfer['eta_seconds']:.1f}s"
        self.file_status = f'{verb} {acknowledged}/{total} bytes acknowledged by guest; {sent} sent; {rate}{note}'

    @staticmethod
    def _sample_rate(samples, now, count):
        # Five seconds/128 events; retain one older boundary anchor.
        samples.append((now, count))
        while len(samples) > 2 and samples[1][0] <= now - 5:
            samples.popleft()
        at, previous = samples[0]
        return (count - previous) / (now - at) if now > at and count > previous else None

    @property
    def window(self):
        return getattr(self.controls, 'file_window', 1)

    @property
    def chained(self):
        return getattr(self.controls, 'file_chain', False)

    @property
    def limit(self):
        return file_limit(self.controls)

    @property
    def digest_kind(self):
        """The session's guest integrity digest: xxh32 in mailbox v4, else sha256."""
        return getattr(self.controls, 'file_digest', digests.SHA256)

    @staticmethod
    def _check(kind, data):
        """Receipt fields naming the digest that proved guest and host bytes equal."""
        return dict(check=dict(alg=kind, value=digests.value(kind, data)), verified_by='guest-'+kind)

    def _file_begin(self, kind, path, length=0, digest=bytes(32), offset=0):
        wire = os.fsencode(str(guest_path(path)))+b'\0'
        begin = self.f.Request(self.f.Operation.BEGIN, data=self.f.Begin(kind,len(wire),length,offset,digest).encode(self.limit))
        if self.chained:
            # One v3 record: BEGIN>PATH>COMMIT (a path is at most 4096 bytes, one PATH).
            chain = yield Chain([begin, self.f.Request(self.f.Operation.PATH, offset=0, data=wire),
                                 self.f.Request(self.f.Operation.COMMIT)])
            if chain.events[1].outcome == 1 and chain.events[1].offset != len(wire):
                raise ValueError('guest path acknowledgment offset')
            return chain.result
        yield begin
        for at in range(0,len(wire),HOST_FRAGMENT):
            piece=wire[at:at+HOST_FRAGMENT]
            event=yield self.f.Request(self.f.Operation.PATH,offset=at,data=piece)
            if event.offset != at+len(piece):
                raise ValueError('guest path acknowledgment offset')
        return (yield self.f.Request(self.f.Operation.COMMIT))

    def _new_file(self, steps):
        self._idle('file')
        if self.file_open:
            raise ValueError('close/cancel the current file job first')
        if self.job == 2**32-1:
            raise ValueError('file job identity exhausted')
        self.operation_started = self.clock()
        self.transfer = None  # progress belongs to this operation, never its predecessor
        self.job += 1
        self._optional_stat_job = None
        self.file_open = True
        self.file_steps = steps
        self._advance('file')

    def upload(self, result, destination='/host/hello', mode=0o700):
        self._idle('file')
        self._upload_wire = self._offered_wire(destination)
        self.f.encode_mode(mode)
        data=host.regular_bytes(Path(result['artifact']),self.limit)
        validated=host.validate_elf(data)
        if result.get('status') != 'validated' or result.get('sha256') != validated['sha256'] or result.get('bytes') != len(data):
            raise ValueError('build artifact identity/size changed or unvalidated')
        self.path=destination
        self.uploaded=None
        self._upload=(data,mode,validated['sha256'],'elf')
        self.file_status=f'Uploading {len(data)} bytes to {destination}; mode {mode:04o}; no replace'
        self._new_file(self._upload_steps())

    def upload_data(self, snapshot, destination, mode=0o600):
        """HOST regular-file snapshot (any content, empty allowed) as 0600 data; never reserved or run."""
        wire = self._offered_wire(destination)
        self._start_data_upload(snapshot, destination, wire, mode)

    def _start_data_upload(self, snapshot, destination, wire, mode):
        self._idle('file')
        if mode != 0o600:
            raise ValueError('upload-data mode must be 0600; 0700 is reserved for validated ELF uploads')
        data=host.regular_bytes(Path(snapshot['path']),self.limit)
        digest=hashlib.sha256(data).hexdigest()
        if snapshot.get('sha256') != digest or snapshot.get('bytes') != len(data):
            raise ValueError('data snapshot changed since selection')
        self._upload_wire=wire
        self.path=destination
        self.uploaded=None
        self._upload=(data,mode,digest,'data')
        self.file_status=f'Uploading {len(data)} data bytes to {destination}; mode 0600; no replace; no Run offered'
        self._new_file(self._upload_steps())

    def upload_stage(self, snapshot, destination):
        """Upload a verified data snapshot to a private Inbox stage for checked replace."""
        wire = str(inbox_stage(destination))
        self._start_data_upload(snapshot, destination, wire, 0o600)

    @staticmethod
    def _offered_wire(destination):
        """The only writable guest destinations offered by host workflows."""
        if isinstance(destination, str) and destination.startswith('/tmp/n2l-inbox'):
            return str(inbox_write(destination))
        offered_write(destination)
        return str(write_path(destination))

    def _upload_steps(self):
        data,mode,digest,kind=self._upload
        # BEGIN carries the session digest; the receipt keeps the host SHA-256.
        event=yield from self._file_begin(1,self._upload_wire,len(data),digests.field(self.digest_kind,data))
        if event.state != 2:
            raise ValueError('upload did not enter receiving state')
        if not data:
            pass  # empty content: SEAL and PUBLISH the zero-length file; no CHUNK exists to send
        elif (self.window > 1 or getattr(self.controls, 'file_block', 0)):
            # The Pump selects the negotiated fragment size and validates each
            # event; the UI holds one credit for the whole stream.
            stream=yield Stream(self.f.Operation.CHUNK,data=data,fragment=HOST_FRAGMENT,limit=self.limit)
            if not stream.finished or stream.acknowledged != len(data):
                raise ValueError('upload stream incomplete')
        else:
            self.transfer=None
            for seq,at in enumerate(range(0,len(data),HOST_FRAGMENT)):
                piece=data[at:at+HOST_FRAGMENT]
                self._progress(len(data),at+len(piece),at,'Uploading')
                event=yield self.f.Request(self.f.Operation.CHUNK,seq,at,piece)
                if event.sequence != seq+1 or event.offset != at+len(piece) or event.state != 2:
                    raise ValueError('upload acknowledgment sequence/size mismatch')
                self._progress(len(data),at+len(piece),at+len(piece),'Uploading')
        if self.chained:
            # Combined publish: SEAL>MODE>PUBLISH in one v3 record; a failed SEAL
            # fails MODE and PUBLISH in the guest, and the chain reports it.
            chain=yield Chain([self.f.Request(self.f.Operation.SEAL),
                               self.f.Request(self.f.Operation.MODE,data=self.f.encode_mode(mode)),
                               self.f.Request(self.f.Operation.PUBLISH)])
            if chain.events[0].state != 3:
                raise ValueError('upload not sealed')
            self._published(chain.result)
            return
        event=yield self.f.Request(self.f.Operation.SEAL)
        if event.state != 3:
            raise ValueError('upload not sealed')
        yield self.f.Request(self.f.Operation.MODE,data=self.f.encode_mode(mode))
        yield from self._publish()

    def _publish(self):
        self._published((yield self.f.Request(self.f.Operation.PUBLISH)))

    def _published(self, event):
        if event.state != 7:
            raise ValueError('publication not DONE')
        self.uploaded=dict(path=self.path,sha256=self._upload[2],bytes=len(self._upload[0]),mode=self._upload[1],kind=self._upload[3],
                           **self._check(self.digest_kind,self._upload[0]))
        kind=self._upload[3]
        self._upload=None
        self._upload_wire=None
        self.file_open=False
        self.file_status=('Copied '+self.path+' (data, 0600)' if self.path.startswith('/tmp/n2l-inbox/') else
                          'Uploaded '+self.path+' (data, 0600); no Run offered' if kind=='data' else
                          'Uploaded '+self.path+' (read-only for Linux); Run /bin/cp to copy it out, then Reserve/Run the copy')

    def rename(self, name):
        self._idle('file')
        raw=os.fsencode(name)
        if not self.conflict or not raw or len(raw)>255 or b'/' in raw or b'\0' in raw or name in ('.','..'):
            raise ValueError('conflict requires one new basename of at most255 bytes')
        path=str(Path(self.path).parent/name)
        self._offered_wire(path)
        self.path=path;self.conflict=False
        def steps():
            value=raw+b'\0'
            for at in range(0,len(value),HOST_FRAGMENT):
                yield self.f.Request(self.f.Operation.RETARGET,offset=at,data=value[at:at+HOST_FRAGMENT])
            yield from self._publish()
        self.file_steps=steps();self._advance('file')

    def cancel_file(self):
        if self.file_pending is not None and not self.file_fault:
            self.cancel_requested=True
            if isinstance(self.file_pending, Stream):
                self.file_pending.cancel()  # no new fragments; sent ones are never retracted
            self.file_status='Cancel requested; waiting for acknowledged current step'
            return
        self._idle('file')
        if not self.file_open:
            raise ValueError('no file job')
        self._optional_stat_job = None
        def steps():
            event=yield self.f.Request(self.f.Operation.CANCEL)
            if event.state != 8:
                raise ValueError('cancellation not terminal')
            self.conflict=False;self._upload=None;self._upload_wire=None;self.file_open=False;self.file_status='File job CANCELLED'
        self.file_steps=steps();self._advance('file')

    def rm(self, path):
        """Host-only delete of one published file; copies Linux made elsewhere are untouched."""
        wire=str(write_path(path))
        self._idle('file')
        if not getattr(self.controls,'file_delete',False):
            raise ValueError('this relay did not advertise file-delete-v1; :rm is unavailable (nothing was sent)')
        self.f.Begin(5,len(os.fsencode(wire))+1).encode()
        self.file_status='Deleting '+path
        def steps():
            event=yield from self._file_begin(5,wire)
            if event.state != 7:
                raise ValueError('delete did not complete')
            self.file_open=False
            self.file_status='Deleted '+path+' from the host-owned area'
        self._new_file(steps())

    def delete_guest(self, path):
        """Exact-confirmed deletion of one regular guest file outside the hidden mount."""
        wire=str(visible_path(path))
        self._idle('file')
        if not getattr(self.controls,'file_delete',False):
            raise ValueError('this relay did not advertise file-delete-v1')
        self.f.Begin(5,len(os.fsencode(wire))+1).encode()
        self.deleted=None
        self.file_status='Deleting guest file '+path
        def steps():
            event=yield from self._file_begin(5,wire)
            if event.state != 7:
                raise ValueError('guest delete did not complete')
            self.file_open=False
            self.deleted={'path': path, 'job': self.job}
            self.file_status='Deleted guest file '+path
        self._new_file(steps())

    def guest_directory(self, path, *, remove=False):
        """Create/remove one guest directory with no-follow traversal in the worker."""
        wire = str(visible_path(path))
        self._idle('file')
        kind = 7 if remove else 6
        self.f.Begin(kind, len(os.fsencode(wire)) + 1).encode()
        self.directory_result = None
        self.file_status = ('Removing' if remove else 'Creating') + ' guest directory ' + wire
        def steps():
            event = yield from self._file_begin(kind, wire)
            if event.state != 7:
                raise ValueError('guest directory operation did not complete')
            self.file_open = False
            self.directory_result = {'path': wire, 'removed': remove, 'job': self.job}
            self.file_status = ('Removed' if remove else 'Created') + ' guest directory ' + wire
        self._new_file(steps())

    def browse(self, path):
        visible_path(path)
        self.entries=[];self.listed_path=None;self.listed_truncated=False;self.file_status='Reading guest directory '+path
        def steps():
            event=yield from self._file_begin(3,path)
            if event.state != 6:
                raise ValueError('not a directory listing')
            seq,part=0,bytearray()
            while len(self.entries)<256:
                event=yield self.f.Request(self.f.Operation.NEXT,seq,len(part))
                if event.state == 7:
                    if part: raise ValueError('truncated directory name')
                    self.file_open=False
                    self.listed_path=path
                    self.file_status=f'{len(self.entries)} entries in {path}'
                    return
                if event.state != 6 or event.sequence != seq or event.offset != len(part) or not 1<=event.count<=255 or not event.data or len(part)+len(event.data)>event.count:
                    raise ValueError('directory fragment bounds/order')
                part.extend(event.data)
                if len(part)==event.count:
                    if b'\0' in part or b'/' in part: raise ValueError('invalid directory basename')
                    if not (path == '/' and bytes(part) == HOST_WRITE.name.encode()) and not (
                            path == '/tmp/n2l-inbox' and bytes(part).startswith(b'.n2l-stage-')):
                        self.entries.append(bytes(part))
                    part.clear();seq+=1
            yield self.f.Request(self.f.Operation.CLOSE)
            self.file_open=False
            self.listed_path=path
            self.listed_truncated=True
            self.file_status=f'First256 entries in {path}; listing closed at UI bound'
        self._new_file(steps())

    def inspect(self, path, *, missing_ok=False):
        """Read identity, or optionally prove absence after acknowledged cleanup."""
        visible_path(path)
        self.stat_result=None;self.file_status='Inspecting '+path
        def steps():
            if missing_ok:
                self._optional_stat_job = self.job
            event=yield from self._file_begin(4,path)
            absent = missing_ok and self._stat_absent(event)
            if absent:
                event = yield self.f.Request(self.f.Operation.CANCEL)
                self._stat_cleanup(event)
                self._optional_stat_job = None
                self.file_open = False
                self.stat_result = StatAbsent(path)
                self.file_status = 'Absent '+path
                return
            self._optional_stat_job = None
            if event.state != 7 or len(event.data) != 32:
                raise ValueError('guest stat did not complete')
            info=self.f.Stat.parse(event.data)
            self.file_open=False
            self.stat_result=dict(path=path,size=info.size,mode=info.mode,
                                  device=info.device,inode=info.inode)
            self.file_status='Inspected '+path
        self._new_file(steps())

    def read(self, path, destination, *, offset=0, length=None):
        visible_path(path)
        length = self.limit if length is None else length
        # Download publishes locally only after terminal size/hash validation, no replacement.
        destination=Path(destination).absolute()
        if destination.exists(): raise ValueError('download destination already exists')
        self.f.Begin(2,len(os.fsencode(path))+1,length,offset).encode(self.limit)
        self.download=None;self.file_status='Reading '+path
        def steps():
            nonlocal length
            if (self.window > 1 or getattr(self.controls, 'file_block', 0)):
                # Burst reads predict fragment offsets, so the exact regular-file size
                # comes from a STAT job first; special/short files use one credit.
                event=yield from self._file_begin(4,path)
                if event.state != 7 or len(event.data) != 32: raise ValueError('stat did not complete')
                info=self.f.Stat.parse(event.data)
                if stat.S_ISREG(info.mode) and info.size > offset:
                    length=min(length,info.size-offset)
                    if self.job == 2**32-1: raise ValueError('file job identity exhausted')
                    self.job+=1
                    event=yield from self._file_begin(2,path,length,offset=offset)
                    if event.state != 5: raise ValueError('not a readable file')
                    stream=yield Stream(self.f.Operation.NEXT,offset=offset,length=length,limit=self.limit)
                    if not stream.finished or stream.sha256 is None: raise ValueError('read stream incomplete')
                    data=bytes(stream.collected)
                    with destination.open('xb') as out:
                        out.write(data)
                    self.file_open=False
                    self.download=dict(path=str(destination),guest_path=path,bytes=len(data),sha256=stream.sha256,offset=offset,
                                       **self._check(stream.digest,data))
                    self.file_status=f'Downloaded {len(data)} bytes to {destination}'
                    return
                if self.job == 2**32-1: raise ValueError('file job identity exhausted')
                self.job+=1
            event=yield from self._file_begin(2,path,length,offset=offset)
            if event.state != 5: raise ValueError('not a readable file')
            data=bytearray();seq=0;self.transfer=None
            while True:
                event=yield self.f.Request(self.f.Operation.NEXT,seq,offset+len(data))
                if event.sequence!=seq or event.offset!=offset+len(data): raise ValueError('read sequence/offset mismatch')
                seq+=1
                self._progress(length,len(data)+len(event.data)*(event.state!=7),len(data)+len(event.data)*(event.state!=7),'Downloading')
                if event.state == 7:
                    if event.count or len(event.data)!=32 or digests.field(self.digest_kind,data)!=event.data:
                        raise ValueError('download terminal digest mismatch')
                    break
                if event.state!=5 or not event.data or event.count!=len(event.data) or len(data)+len(event.data)>length:
                    raise ValueError('read chunk bounds')
                data.extend(event.data)
            with destination.open('xb') as stream:
                stream.write(data)
            self.file_open=False
            self.download=dict(path=str(destination),guest_path=path,bytes=len(data),sha256=hashlib.sha256(data).hexdigest(),offset=offset,
                               **self._check(self.digest_kind,data))
            self.file_status=f'Downloaded {len(data)} bytes to {destination}'
        self._new_file(steps())

    def reserve(self, argv, cwd):
        self._idle('child')
        if self.child_state is not None: raise ValueError('child slot occupied; no foreground interruption')
        descriptor=self.c.Descriptor(tuple(os.fsencode(x) for x in argv),os.fsencode(cwd)).encode()
        if self.reservation==2**32-1: raise ValueError('reservation identity exhausted')
        self.reservation+=1
        def steps():
            yield self.c.Request(self.c.Operation.BEGIN,data=len(descriptor).to_bytes(4,'big'))
            for seq,at in enumerate(range(0,len(descriptor),HOST_FRAGMENT),1):
                yield self.c.Request(self.c.Operation.DATA,seq,at,descriptor[at:at+HOST_FRAGMENT])
            yield self.c.Request(self.c.Operation.COMMIT)
        self.child_steps=steps();self._advance('child')

    def _child_outcome(self,event):
        state=self.c.State(event.state)
        if state == self.c.State.UNKNOWN:
            self.uncertain('child',f'errno={event.error}');return
        self.child_state=state
        self.child_status=state.name
        if state == self.c.State.EXITED:
            self.child_status=f'EXIT signal {event.signal}' if event.signal else f'EXIT status {event.code}'
        elif state == self.c.State.LAUNCH_ERROR:
            self.child_status=f'LAUNCH_ERROR errno={event.error}'
        if state in (self.c.State.EXITED,self.c.State.LAUNCH_ERROR,self.c.State.CANCELLED):
            self.child_state=None
        self.child_operation=event.operation

    def child_action(self, name):
        self._idle('child')
        operations={'run':(self.c.Operation.RUN,(self.c.State.RESERVED,)),
                    'cancel':(self.c.Operation.CANCEL,(self.c.State.PREPARING,self.c.State.RESERVED)),
                    'cleanup':(self.c.Operation.CLEANUP,(self.c.State.RUNNING,))}
        op,allowed=operations[name]
        if self.child_state not in allowed: raise ValueError('child state does not allow '+name)
        def steps(): yield self.c.Request(op)
        self.child_steps=steps();self._advance('child')
