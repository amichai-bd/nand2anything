"""Host-wide synthesis queue: one job at a time, each a project's own Quartus flow, unchanged.

A job names a project, a board and a commit. The worker takes jobs in order:

1. waits until the host start gate in `cfg/bench.json` passes (MemAvailable,
   free swap, free disk below `workdir/bench/`), showing the observed values;
2. exports the commit as a shared clone in `workdir/bench/jobs/<id>/tree`
   (a git checkout, because some flows record `git rev-parse HEAD` and refuse
   a dirty tree);
3. runs the pair's declared flow there and streams its output;
4. admits the image only when the flow exited 0, its SOF exists and every
   declared check of the flow's own evidence holds; then it copies the SOF to
   `workdir/bench/images/<project>/<board>/<sha256>/` with `receipt.json` and
   removes the exported tree. A failure keeps the tree and the log, and writes
   no receipt.

Every process a job starts carries a random tag in its environment
(`N2A_BENCH_JOB`), inherited by the flow's tools even when they start their
own sessions. Cancel stops exactly the processes of this user that carry the
job's tag: it stops them all first, so none can spawn more, then kills them.
The bench never signals a process without its job's tag.
"""
import asyncio
import collections
import fcntl
import hashlib
import itertools
import json
import os
import re
import secrets
import shutil
import signal
import sys
import time
from pathlib import Path

from registry import ROOT

STATES = ('queued', 'waiting', 'exporting', 'running', 'checking', 'passed', 'failed', 'cancelled')
ACTIVE = frozenset(STATES[:5])
TAG = 'N2A_BENCH_JOB'
REF = re.compile(r'[A-Za-z0-9][A-Za-z0-9._/@{}~^-]{0,99}')
SHA = re.compile(r'[0-9a-f]{40}')
JOB_ID = re.compile(r'[0-9]{8}-[0-9]{6}-[0-9]{1,6}-[0-9a-f]{32}')
TAIL_LINES = 400
GATE_POLL_SECONDS = 15
PROGRESS_SECONDS = 5
FLUSH_SECONDS = 0.25
KILL_SECONDS = 10
GIB = 1 << 30
# Quartus writes one report per completed stage, under every project's output_files/.
STAGES = (('map', 'Analysis & Synthesis'), ('fit', 'Fitter'), ('asm', 'Assembler'), ('sta', 'Timing Analyzer'))


class SynthesisError(Exception):
    """A refused submission: `category` is an action-log result suffix, `reason` is shown to the owner."""

    def __init__(self, category, reason):
        super().__init__(reason)
        self.category = category
        self.reason = reason


def read_gate(disk_path, meminfo='/proc/meminfo'):
    """The start-gate quantities in GiB: MemAvailable, SwapFree and the free disk at `disk_path`."""
    values = {}
    for line in Path(meminfo).read_text().splitlines():
        key, _, rest = line.partition(':')
        if key in ('MemAvailable', 'SwapFree'):
            values[key] = int(rest.split()[0]) * 1024 / GIB
    path = Path(disk_path)
    while not path.exists():
        path = path.parent
    return dict(mem_available_gib=values['MemAvailable'], swap_free_gib=values['SwapFree'],
                disk_free_gib=shutil.disk_usage(path).free / GIB)


def gate_reasons(limits, values):
    """Why the gate blocks: one text per quantity below its limit; empty when it passes."""
    names = dict(mem_available_gib='MemAvailable', swap_free_gib='free swap', disk_free_gib='free disk')
    return [f'{names[key]} {values[key]:.2f} GiB < {limits[key]} GiB' for key in names if values[key] < limits[key]]


def sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def tagged(tag, proc='/proc'):
    """Pids of this user's processes whose environment carries `N2A_BENCH_JOB=<tag>`."""
    needle = f'{TAG}={tag}'.encode()
    found = set()
    uid = os.getuid()
    for entry in Path(proc).iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            if needle in (entry / 'environ').read_bytes().split(b'\0'):
                found.add(int(entry.name))
        except OSError:   # exited, or not ours to read
            continue
    found.discard(os.getpid())
    return found


def _signal(pids, number):
    for pid in pids:
        try:
            os.kill(pid, number)
        except ProcessLookupError:
            pass


def stop_tagged(tag, proc='/proc', rounds=50):
    """Stop, then kill, every process carrying the tag; returns the pids signalled.

    SIGSTOP first, repeated until a scan finds nothing new, so a process
    cannot start an untracked child while the others are being killed.
    """
    seen = set()
    for _ in range(rounds):
        fresh = tagged(tag, proc) - seen
        if not fresh:
            break
        _signal(fresh, signal.SIGSTOP)
        seen |= fresh
    _signal(seen, signal.SIGKILL)
    return seen


class Job:
    _numbers = itertools.count(1)

    def __init__(self, project, board, device, commit, flow, clock):
        self.id = time.strftime('%Y%m%d-%H%M%S', time.localtime(clock())) + f'-{next(self._numbers)}-{secrets.token_hex(16)}'
        self.project = project
        self.board = board
        self.device = device
        self.commit = commit
        self.flow = flow
        self.tag = secrets.token_hex(16)
        self.state = 'queued'
        self.reason = 'waiting for the job ahead'
        self.created = clock()
        self.started = self.finished = None
        self.returncode = None
        self.image_sha256 = None
        self.stages = []
        self.tail = collections.deque(maxlen=TAIL_LINES)
        self.cancelled = False
        self.process = None

    def view(self):
        return dict(id=self.id, project=self.project, board=self.board, device=self.device, commit=self.commit,
                    state=self.state, reason=self.reason, created=self.created, started=self.started,
                    finished=self.finished, returncode=self.returncode, image_sha256=self.image_sha256,
                    stages=list(self.stages))


class Queue:
    """The host-wide queue. `run()` is the single worker; `listeners` receive job changes and log lines."""

    def __init__(self, registry, log=None, root=ROOT, workdir=None, clock=time.time, python=sys.executable,
                 read_gate=read_gate, gate_poll=GATE_POLL_SECONDS, proc='/proc', lock_path=None, quartus_lock='/tmp/n2l-quartus.lock'):
        self.registry = registry
        self.log = log
        self.root = Path(root)
        self.workdir = Path(workdir) if workdir else self.root / 'workdir/bench'
        self.clock = clock
        self.python = python
        self.read_gate = read_gate
        self.gate_poll = gate_poll
        self.proc = proc
        self.quartus_lock = Path(quartus_lock)
        self.lock_path = Path(lock_path) if lock_path else Path(f'/tmp/n2a-bench-synthesis-{os.getuid()}.lock')
        self.jobs = []                     # every job of this daemon run, oldest first
        self.gate = None                   # the last observed gate values and verdict
        self.on_change = []                # async fn(job)
        self.on_lines = []                 # async fn(job, lines)
        self._wake = asyncio.Event()
        self._pending = {}                 # job id -> lines not yet sent to listeners
        self._flush = None

    # ---------------------------------------------------------------- submission

    def flow(self, project, board_id):
        """The pair's declared synthesis flow, or SynthesisError."""
        entry = self.registry.projects.get(project) if isinstance(project, str) else None
        if entry is None or board_id not in entry['boards']:
            raise SynthesisError('input', 'unknown project for this board')
        flow = entry['boards'][board_id].get('synthesis')
        if flow is None:
            raise SynthesisError('state', f'{project} declares no bench synthesis flow for this board')
        return flow

    async def resolve(self, ref):
        """The full commit SHA a ref names in the bench's repository."""
        if not isinstance(ref, str) or not REF.fullmatch(ref) or '..' in ref:
            raise SynthesisError('input', 'commit must be a SHA or a ref name')
        process = await asyncio.create_subprocess_exec(
            'git', '-C', str(self.root), 'rev-parse', '--verify', '--quiet', '--end-of-options', ref + '^{commit}',
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        out, _ = await process.communicate()
        sha = out.decode().strip()
        if process.returncode or not SHA.fullmatch(sha):
            raise SynthesisError('input', f'no commit named {ref}')
        return sha

    def subject(self, project, board_id, sha):
        """The confirmation text for queueing a build."""
        board = self.registry.board(board_id)
        return (f'Synthesize {project} ({self.registry.projects[project]["name"]}) for {board.name} '
                f'({board.device}) at commit {sha}')

    def submit(self, project, board_id, sha):
        flow = self.flow(project, board_id)
        if not SHA.fullmatch(sha):
            raise SynthesisError('input', 'commit must be a full SHA')
        job = Job(project, board_id, self.registry.board(board_id).device, sha, flow, self.clock)
        self.jobs.append(job)
        self._wake.set()
        return job

    def job(self, job_id):
        for job in self.jobs:
            if job.id == job_id:
                return job
        raise SynthesisError('input', 'unknown job')

    async def cancel(self, job_id):
        job = self.job(job_id)
        if job.state not in ACTIVE:
            raise SynthesisError('state', f'job {job.id} already {job.state}')
        job.cancelled = True
        if job.state in ('queued', 'waiting'):   # nothing of it runs yet
            await self._finish(job, 'cancelled', 'cancelled before it started')
        else:                                     # the worker sees the flag and finishes the job
            await asyncio.to_thread(stop_tagged, job.tag, self.proc)
        self._wake.set()
        return job

    def view(self):
        return dict(type='synthesis', jobs=[job.view() for job in self.jobs], gate=self.gate)

    def log_path(self, job):
        return self.workdir / 'jobs' / job.id / 'job.log'

    # ---------------------------------------------------------------- worker

    async def run(self):
        """The single worker: at most one job is ever past `queued`."""
        try:
            while True:
                job = next((j for j in self.jobs if j.state == 'queued' and not j.cancelled), None)
                if job is None:
                    self._wake.clear()
                    await self._wake.wait()
                    continue
                await self._run_job(job)
        finally:
            await self.shutdown()

    async def shutdown(self):
        """Stop the running job's processes, if any; the daemon is stopping."""
        for job in self.jobs:
            if job.state in ACTIVE and job.process is not None:
                job.cancelled = True
                await asyncio.to_thread(stop_tagged, job.tag, self.proc)

    async def _changed(self, job):
        for listener in list(self.on_change):
            await listener(job)

    async def _set(self, job, state, reason=''):
        job.state, job.reason = state, reason
        await self._changed(job)

    async def _finish(self, job, state, reason):
        job.finished = self.clock()
        await self._flush_lines()
        await self._set(job, state, reason)
        if self.log:
            result = dict(passed='ok', failed='failed', cancelled='cancelled')[state]
            self.log.record('synthesis', result, board=job.board, project=job.project,
                            image_sha256=job.image_sha256)

    async def _run_job(self, job):
        directory = self.workdir / 'jobs' / job.id
        directory.mkdir(parents=True, exist_ok=True)
        log = self.log_path(job)
        locks = []
        try:
            with open(log, 'a', encoding='utf-8', errors='replace') as stream:
                paths = [(self.lock_path, 'another bench daemon owns the synthesis slot')]
                if job.flow.get('quartus_lock', 'bench') == 'bench':
                    paths.append((self.quartus_lock, 'another build owns the Quartus lock'))
                for path, reason in paths:
                    lock = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
                    locks.append(lock)
                    while not job.cancelled:
                        try:
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            await self._set(job, 'waiting', reason)
                            await asyncio.sleep(self.gate_poll)
                    if job.cancelled:
                        return
                if job.cancelled or not await self._wait_gate(job, stream):
                    return
                job.started = self.clock()
                tree = directory / 'tree'
                await self._set(job, 'exporting', f'clone of {job.commit[:12]}')
                for argv in (['git', 'clone', '--quiet', '--shared', '--no-checkout', '--', str(self.root), str(tree)],
                             ['git', '-C', str(tree), 'checkout', '--quiet', '--detach', job.commit]):
                    if await self._spawn(job, argv, directory, stream) != 0:
                        return await self._finish(job, 'cancelled' if job.cancelled else 'failed',
                                                  'cancelled' if job.cancelled else 'export failed; see the log')
                await self._set(job, 'running', ' '.join(job.flow['argv']))
                progress = asyncio.create_task(self._progress(job, tree))
                try:
                    job.returncode = await self._spawn(job, [self.python, '-B', *job.flow['argv']], tree, stream)
                finally:
                    progress.cancel()
                    self._read_stages(job, tree)
                if job.cancelled:
                    return await self._finish(job, 'cancelled', 'cancelled; logs kept')
                await self._set(job, 'checking', 'flow gates')
                failure = self._check(job, tree)
                if failure:
                    self._line(job, stream, f'[bench] gate failed: {failure}')
                    return await self._finish(job, 'failed', failure)
                self._admit(job, tree)
                self._line(job, stream, f'[bench] gate passed; image {job.image_sha256}')
                await asyncio.to_thread(shutil.rmtree, tree)
                await self._finish(job, 'passed', f'image {job.image_sha256[:12]} admitted')
        except Exception as exc:   # a bench fault fails this job, never the worker
            if job.state in ACTIVE:
                await asyncio.to_thread(stop_tagged, job.tag, self.proc)
                await self._finish(job, 'failed', f'bench error: {type(exc).__name__}: {exc}')
        finally:
            job.process = None
            leftover = await asyncio.to_thread(stop_tagged, job.tag, self.proc)
            for lock in reversed(locks):
                os.close(lock)
            if leftover:
                print(f'bench: job {job.id} left {len(leftover)} tagged processes; stopped them',
                      file=sys.stderr, flush=True)

    async def _wait_gate(self, job, stream):
        limits = self.registry.synthesis_gate
        while True:
            if job.cancelled:
                return False
            values = await asyncio.to_thread(self.read_gate, self.workdir)
            reasons = gate_reasons(limits, values)
            self.gate = dict(values=values, limits=dict(limits), blocked=reasons, time=self.clock())
            if not reasons:
                self._line(job, stream, '[bench] start gate passed: ' + ', '.join(f'{k} {v}' for k, v in values.items()))
                return True
            if job.state != 'waiting' or job.reason != '; '.join(reasons):
                self._line(job, stream, '[bench] start gate blocked: ' + '; '.join(reasons))
                await self._set(job, 'waiting', '; '.join(reasons))
            try:
                await asyncio.wait_for(self._wake.wait(), self.gate_poll)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()

    async def _spawn(self, job, argv, cwd, stream):
        """Run one command of the job in its own process group, tagged; stream its output; the exit status."""
        env = dict(os.environ, **{TAG: job.tag}, PYTHONDONTWRITEBYTECODE='1', PYTHONUNBUFFERED='1')
        self._line(job, stream, '$ ' + ' '.join(argv))
        if job.cancelled:
            return -signal.SIGKILL
        job.process = await asyncio.create_subprocess_exec(
            *argv, cwd=str(cwd), env=env, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT, start_new_session=True)
        if job.cancelled:   # cancel arrived while this process was starting
            await asyncio.to_thread(stop_tagged, job.tag, self.proc)
        while line := await job.process.stdout.readline():
            self._line(job, stream, line.decode(errors='replace').rstrip('\n'))
        return await job.process.wait()

    def _line(self, job, stream, text):
        stream.write(text + '\n')
        stream.flush()
        job.tail.append(text)
        self._pending.setdefault(job.id, []).append(text)
        if self._flush is None:
            self._flush = asyncio.get_running_loop().call_later(
                FLUSH_SECONDS, lambda: asyncio.ensure_future(self._flush_lines()))

    async def _flush_lines(self):
        if self._flush is not None:
            self._flush.cancel()
            self._flush = None
        pending, self._pending = self._pending, {}
        for job_id, lines in pending.items():
            job = self.job(job_id)
            for listener in list(self.on_lines):
                await listener(job, lines)

    def _read_stages(self, job, tree):
        done = []
        for suffix, name in STAGES:
            if any((tree / 'workdir').glob(f'**/output_files/*.{suffix}.rpt')):
                done.append(name)
        if done != job.stages:
            job.stages = done
            return True
        return False

    async def _progress(self, job, tree):
        while True:
            await asyncio.sleep(PROGRESS_SECONDS)
            if await asyncio.to_thread(self._read_stages, job, tree):
                await self._changed(job)

    def _check(self, job, tree):
        """The first failed gate, or None: exit status, SOF, then each declared evidence check."""
        if job.returncode != 0:
            return f'flow exited {job.returncode}'
        sof = tree / job.flow['sof']
        if not sof.is_file() or sof.is_symlink():
            return f'no SOF at {job.flow["sof"]}'
        for check in job.flow.get('checks', ()):
            try:
                value = json.loads((tree / check['file']).read_text())[check['key']]
            except (OSError, ValueError, KeyError, TypeError):
                return f'{check["file"]}: no {check["key"]}'
            if value != check['equals']:
                return f'{check["file"]}: {check["key"]} is {json.dumps(value)}, not {json.dumps(check["equals"])}'
        return None

    def _admit(self, job, tree):
        """Copy the SOF beside its receipt; the receipt is written last, so it exists only for a complete image."""
        sof = tree / job.flow['sof']
        job.image_sha256 = sha256(sof)
        target = self.workdir / 'images' / job.project / job.board / job.image_sha256
        target.mkdir(parents=True, exist_ok=True)
        image = target / sof.name
        shutil.copyfile(sof, image)
        if sha256(image) != job.image_sha256:
            raise RuntimeError('copied image hash differs')
        receipt = dict(schema_version=1, project=job.project, board=job.board, device=job.device,
                       commit=job.commit, image=sof.name, image_sha256=job.image_sha256,
                       gate=dict(verdict='pass', exit_status=job.returncode,
                                 checks=[dict(c) for c in job.flow.get('checks', ())]),
                       flow=list(job.flow['argv']), job=job.id, built=self.clock())
        temporary = target / 'receipt.json.tmp'
        temporary.write_text(json.dumps(receipt, indent=1) + '\n')
        os.replace(temporary, target / 'receipt.json')
