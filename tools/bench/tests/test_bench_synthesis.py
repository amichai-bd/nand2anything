"""Hardware-free tests of the bench synthesis queue, with fake Quartus flows.

Standard library only. Each test builds a temporary git repository whose
commit holds a fake flow script; the queue exports that commit and runs it
exactly as it runs a project's Quartus flow. The start gate reads injected
values. Cancellation is exercised against real processes: a flow whose child
runs in its own session (as Quartus tools do), next to an unrelated process
that must survive.
"""
import asyncio
import fcntl
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import threading
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import registry  # noqa: E402
import synthesis  # noqa: E402
from actionlog import ActionLog  # noqa: E402

GATE = dict(mem_available_gib=2, swap_free_gib=4, disk_free_gib=15)
ROOMY = dict(mem_available_gib=6.0, swap_free_gib=8.0, disk_free_gib=100.0)

# The fake flow: `mode` selects its outcome. It writes Quartus-style stage
# reports, a SOF and n2t-style evidence below the exported tree's workdir/.
FLOW = r'''
import fcntl, json, os, subprocess, sys, time
from pathlib import Path
mode, out = sys.argv[1], Path('workdir/out')
if mode == 'lock':
    lock_handle = open(sys.argv[2], 'a')
    fcntl.flock(lock_handle, fcntl.LOCK_EX)
(out / 'output_files').mkdir(parents=True, exist_ok=True)
print('Info: Running Quartus Prime Analysis & Synthesis', flush=True)
(out / 'output_files/fake.map.rpt').write_text('map')
if mode == 'hold':
    while not Path(sys.argv[2]).exists():
        time.sleep(0.02)
if mode == 'hang':
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], start_new_session=True)
    Path('workdir/child.pid').write_text(str(child.pid))
    print('fitting', flush=True)
    time.sleep(120)
(out / 'output_files/fake.fit.rpt').write_text('fit')
(out / 'output_files/fake.sof').write_bytes(b'SOF:' + os.environ.get('FAKE_IMAGE', 'image').encode())
(out / 'compile.json').write_text(json.dumps({'timing_met': mode != 'timing'}))
print('Info: Quartus Prime Full Compilation was successful', flush=True)
sys.exit(1 if mode == 'exit' else 0)
'''


def flow(mode, *extra):
    return dict(argv=['src/fake/fake_quartus.py', mode, *extra], sof='workdir/out/output_files/fake.sof',
                checks=[dict(file='workdir/out/compile.json', key='timing_met', equals=True)])


def make_repo(root):
    repo = root / 'repo'
    (repo / 'src/fake').mkdir(parents=True)
    (repo / 'src/fake/fake_quartus.py').write_text(FLOW)
    (repo / '.gitignore').write_text('/workdir/\n')
    env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@example.invalid',
               GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@example.invalid')
    for argv in (['git', 'init', '--quiet', '-b', 'main'], ['git', 'add', '.'],
                 ['git', 'commit', '--quiet', '-m', 'fake flows']):
        subprocess.run(argv, cwd=repo, env=env, check=True, timeout=30)
    sha = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=repo, capture_output=True, text=True,
                         check=True).stdout.strip()
    return repo, sha


def fake_registry(root, flows):
    boards, _projects, _gate = registry.load_committed()
    projects = {'n2t': dict(name='nand2tetris', boards={
        'de2-115': dict(adopted=False, **({'synthesis': flows['de2-115']} if 'de2-115' in flows else {})),
        'de10-lite': dict(adopted=False, **({'synthesis': flows['de10-lite']} if 'de10-lite' in flows else {}))})}
    for board, entry in flows.items():
        registry._synthesis(entry, board)   # the fake flows obey the committed schema
    return registry.Registry(boards, projects, dict(GATE), root / 'local')


async def until(predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError('condition not reached')
        await asyncio.sleep(0.02)


def alive(pid):
    try:
        with open(f'/proc/{pid}/stat') as stream:
            return stream.read().rsplit(')', 1)[1].split()[0] != 'Z'
    except FileNotFoundError:
        return False


class QueueTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='bench-synth-', dir=os.environ.get('TMPDIR')))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.repo, self.sha = await asyncio.to_thread(make_repo, self.root)
        self.gate_values = [dict(ROOMY)]
        self.release = self.root / 'release'

    def queue(self, flows, **kwargs):
        reg = fake_registry(self.root, flows)
        self.log_path = self.root / 'actions.jsonl'
        q = synthesis.Queue(reg, ActionLog(reg.boards, reg.projects, self.log_path), root=self.repo,
                            workdir=self.root / 'workdir/bench', read_gate=self.read_gate, gate_poll=0.05,
                            lock_path=self.root / 'slot.lock', quartus_lock=self.root / 'quartus.lock', **kwargs)
        self.changes, self.lines = [], []

        async def changed(job):
            self.changes.append((job.id, job.state))

        async def lines(job, text):
            self.lines.extend(text)
        q.on_change.append(changed)
        q.on_lines.append(lines)
        self.worker = asyncio.create_task(q.run())
        self.addAsyncCleanup(self.stop)
        return q

    async def stop(self):
        """Cancel the worker as the daemon does when it stops."""
        self.worker.cancel()
        await asyncio.gather(self.worker, return_exceptions=True)

    def read_gate(self, _path):
        return self.gate_values.pop(0) if len(self.gate_values) > 1 else self.gate_values[0]

    def images(self):
        return sorted(p.relative_to(self.root) for p in (self.root / 'workdir/bench/images').rglob('*') if p.is_file())

    def log(self):
        return [json.loads(line) for line in self.log_path.read_text().splitlines()] if self.log_path.exists() else []

    async def test_library_publication_after_cleanup_and_failed_jobs_absent(self):
        from sof_library import Library
        library = Library(self.root / 'persistent')
        q = self.queue({'de2-115': flow('pass')}, library=library)
        job = q.submit('n2t', 'de2-115', self.sha)
        await until(lambda: job.state not in synthesis.ACTIVE)
        self.assertEqual(job.state, 'passed', job.reason)
        rows = library.images('de2-115', q.registry)
        self.assertEqual(len(rows), 1)
        self.assertFalse(rows[0].reasons)
        self.assertFalse((q.workdir / 'jobs' / job.id / 'tree').exists())
        q.registry.projects['n2t']['boards']['de2-115']['synthesis'] = flow('timing')
        failed = q.submit('n2t', 'de2-115', self.sha)
        await until(lambda: failed.state not in synthesis.ACTIVE)
        self.assertEqual(failed.state, 'failed')
        self.assertEqual(len(list(library.root.rglob('image.sof'))), 1)

    async def test_cancel_before_library_commit_never_publishes(self):
        from sof_library import Library
        library = Library(self.root / 'persistent')
        q = self.queue({'de2-115': flow('pass')}, library=library)
        cleanup = q._cleanup
        async def cancel_after_capture(job):
            result = await cleanup(job)
            if getattr(job, 'library_record', None):
                job.cancelled = True
            return result
        q._cleanup = cancel_after_capture
        job = q.submit('n2t', 'de2-115', self.sha)
        await until(lambda: job.state not in synthesis.ACTIVE)
        self.assertEqual(job.state, 'cancelled', job.reason)
        self.assertEqual(library.images('de2-115', q.registry), [])

    async def test_publication_io_does_not_block_event_loop(self):
        from sof_library import Library
        library = Library(self.root/'persistent')
        entered, release, watchdog = threading.Event(), threading.Event(), threading.Event()
        publish = library.publish
        def slow_io(*args, **kwargs):
            entered.set()
            if not release.wait(1):
                watchdog.set()  # bounds the old synchronous-code negative witness
            return publish(*args, **kwargs)
        with mock.patch.object(library, 'publish', side_effect=slow_io):
            q = self.queue({'de2-115': flow('pass')}, library=library)
            job = q.submit('n2t', 'de2-115', self.sha)
            try:
                await until(entered.is_set)
                # Simulates another board's status handler during filesystem IO.
                self.assertEqual(q.view()['jobs'][0]['id'], job.id)
                self.assertFalse(watchdog.is_set(), 'publication blocked the event loop')
            finally:
                release.set()
            await until(lambda: job.state not in synthesis.ACTIVE)
            self.assertEqual(job.state, 'passed', job.reason)

    async def test_publication_lock_contention_keeps_event_loop_and_cancel_responsive(self):
        from sof_library import Library
        library = Library(self.root/'persistent')
        library.root.mkdir()
        fd = os.open(library.root/'.publish.lock', os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            q = self.queue({'de2-115': flow('pass')}, library=library)
            job = q.submit('n2t', 'de2-115', self.sha)
            await until(lambda: job.publication is not None)
            # This coroutine must run while the external publisher owns its lock.
            await asyncio.wait_for(asyncio.sleep(0), 1)
            self.assertEqual(q.view()['jobs'][0]['state'], 'checking')
            await asyncio.wait_for(q.cancel(job.id), 2)
            self.assertEqual(job.state, 'cancelled')
            self.assertFalse(q.marker.exists())
            self.assertEqual(list(library.root.rglob('image.sof')), [])
            # Cancelling our waiter does not unlock the unrelated owner.
            other = os.open(library.root/'.publish.lock', os.O_RDWR)
            try:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
            finally:
                os.close(other)
        finally:
            os.close(fd)

    async def publication_barrier(self, after_commit, fail_flush=False):
        from sof_library import Library
        library = Library(self.root/'persistent')
        reached, release = threading.Event(), threading.Event()
        original = os.fsync
        def barrier(fd):
            path = Path(os.readlink(f'/proc/self/fd/{fd}'))
            match = path == library.root/'n2t/de2-115' if after_commit else path.name == 'image.sof'
            if match:
                reached.set()
                if not release.wait(5):
                    raise TimeoutError('test barrier was not released')
                if fail_flush:
                    raise OSError('injected final flush failure')
            return original(fd)
        with mock.patch('sof_library.os.fsync', side_effect=barrier):
            q = self.queue({'de2-115': flow('pass')}, library=library)
            job = q.submit('n2t', 'de2-115', self.sha)
            try:
                await until(reached.is_set)
                # Repeated task cancellation must not detach the worker or free
                # the host slot while a filesystem operation is still owned.
                for _ in range(3):
                    job.task.cancel()
                    await asyncio.sleep(0)
                self.assertFalse(job.task.done())
                self.assertTrue(q.marker.exists())
                fd = os.open(q.lock_path, os.O_RDWR)
                try:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                finally:
                    os.close(fd)
            finally:
                release.set()
            await asyncio.wait_for(asyncio.shield(job.task), 3)
        self.assertFalse(q.marker.exists())
        self.assertEqual(list(library.root.rglob('.pending-*')), [])
        self.assertEqual(job.state, 'failed' if fail_flush else 'passed' if after_commit else 'cancelled')
        self.assertEqual(len(library.images('de2-115', q.registry)), int(after_commit and not fail_flush))
        fd = os.open(q.lock_path, os.O_RDWR)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)

    async def test_staging_repeated_cancel_wins_and_joins_worker(self):
        await self.publication_barrier(False)

    async def test_commit_wins_repeated_cancel_and_reports_passed(self):
        await self.publication_barrier(True)

    async def test_commit_flush_failure_rolls_back_after_repeated_cancel(self):
        await self.publication_barrier(True, fail_flush=True)

    async def test_pass_writes_receipt_with_image_hash_and_removes_the_tree(self):
        q = self.queue({'de2-115': flow('pass')})
        job = q.submit('n2t', 'de2-115', self.sha)
        await until(lambda: job.state not in synthesis.ACTIVE)
        self.assertEqual(job.state, 'passed', job.reason)
        image = self.root / 'workdir/bench/images/n2t/de2-115' / job.image_sha256
        self.assertEqual(synthesis.sha256(image / 'fake.sof'), job.image_sha256)
        receipt = json.loads((image / 'receipt.json').read_text())
        self.assertEqual({k: receipt[k] for k in ('project', 'board', 'device', 'commit', 'image', 'image_sha256')},
                         dict(project='n2t', board='de2-115', device='EP4CE115F29C7', commit=self.sha,
                              image='fake.sof', image_sha256=job.image_sha256))
        self.assertEqual(receipt['gate']['verdict'], 'pass')
        self.assertFalse((self.root / 'workdir/bench/jobs' / job.id / 'tree').exists())
        log = q.log_path(job).read_text()
        self.assertIn('start gate passed', log)
        self.assertIn('Full Compilation was successful', log)
        self.assertIn('Info: Quartus Prime Full Compilation was successful', self.lines)
        self.assertEqual(job.stages, ['Analysis & Synthesis', 'Fitter'])
        self.assertEqual([(e['action'], e['result'], e.get('image_sha256')) for e in self.log()],
                         [('synthesis', 'ok', job.image_sha256)])
        states = [state for job_id, state in self.changes if job_id == job.id]
        self.assertEqual([s for s in dict.fromkeys(states)], ['exporting', 'running', 'checking', 'passed'])

    async def test_failed_timing_gate_produces_no_catalog_entry(self):
        q = self.queue({'de2-115': flow('timing')})
        job = q.submit('n2t', 'de2-115', self.sha)
        await until(lambda: job.state not in synthesis.ACTIVE)
        self.assertEqual(job.state, 'failed')
        self.assertIn('timing_met is false', job.reason)
        self.assertEqual(self.images(), [])
        self.assertIsNone(job.image_sha256)
        self.assertTrue((self.root / 'workdir/bench/jobs' / job.id / 'tree/workdir/out/output_files/fake.sof').is_file(),
                        'a failed job keeps its tree and logs')
        self.assertIn('gate failed', q.log_path(job).read_text())
        self.assertEqual([(e['action'], e['result']) for e in self.log()], [('synthesis', 'failed')])

    async def test_nonzero_exit_produces_no_catalog_entry_even_with_a_sof(self):
        q = self.queue({'de2-115': flow('exit')})
        job = q.submit('n2t', 'de2-115', self.sha)
        await until(lambda: job.state not in synthesis.ACTIVE)
        self.assertEqual((job.state, job.reason, job.returncode), ('failed', 'flow exited 1', 1))
        self.assertEqual(self.images(), [])

    async def test_second_job_waits_in_the_queue(self):
        q = self.queue({'de2-115': flow('hold', str(self.release)), 'de10-lite': flow('pass')})
        first = q.submit('n2t', 'de2-115', self.sha)
        second = q.submit('n2t', 'de10-lite', self.sha)
        await until(lambda: first.state == 'running')
        await asyncio.sleep(0.3)
        self.assertEqual(second.state, 'queued')
        self.assertFalse((self.root / 'workdir/bench/jobs' / second.id).exists(), 'nothing of the second job runs')
        self.assertEqual(sum(j.state not in ('queued', 'passed') for j in q.jobs), 1)
        self.release.write_text('go')
        await until(lambda: second.state not in synthesis.ACTIVE)
        self.assertEqual((first.state, second.state), ('passed', 'passed'))
        self.assertGreaterEqual(second.started, first.finished)
        self.assertEqual(len(self.images()), 4)   # one SOF and one receipt per board

    async def test_separate_queues_share_the_host_slot(self):
        q = self.queue({'de2-115': flow('hold', str(self.release))})
        first = q.submit('n2t', 'de2-115', self.sha)
        await until(lambda: first.state == 'running')
        other_registry = fake_registry(self.root / 'other-config', {'de2-115':
            dict(flow('lock', str(q.quartus_lock)), quartus_lock='flow')})
        other = synthesis.Queue(other_registry, root=self.repo, workdir=self.root / 'other',
                                read_gate=self.read_gate, gate_poll=0.05, lock_path=q.lock_path,
                                quartus_lock=q.quartus_lock)
        worker = asyncio.create_task(other.run())
        async def stop_other():
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
        self.addAsyncCleanup(stop_other)
        second = other.submit('n2t', 'de2-115', self.sha)
        await until(lambda: second.state == 'waiting')
        self.assertIn('another bench daemon', second.reason)
        self.assertIsNone(second.started)
        self.assertFalse((other.workdir / 'jobs' / second.id / 'tree').exists())
        self.release.write_text('go')
        await until(lambda: second.state not in synthesis.ACTIVE)
        self.assertEqual((first.state, second.state), ('passed', 'passed'))
        self.assertGreaterEqual(second.started, first.finished)

    async def test_cancel_flow_waiting_on_its_own_lock_preserves_external_holder(self):
        lock_path = self.root / 'quartus.lock'
        q = self.queue({'de2-115': dict(flow('lock', str(lock_path)), quartus_lock='flow')})
        with open(lock_path, 'a') as external:
            fcntl.flock(external, fcntl.LOCK_EX)
            job = q.submit('n2t', 'de2-115', self.sha)
            await until(lambda: job.state == 'running' and job.process is not None)
            await asyncio.sleep(0.2)
            await q.cancel(job.id)
            await until(lambda: job.state == 'cancelled')
            self.assertEqual(self.images(), [])
            with open(lock_path, 'a') as contender:
                with self.assertRaises(BlockingIOError):
                    fcntl.flock(contender, fcntl.LOCK_EX | fcntl.LOCK_NB)

    async def test_external_quartus_lock_blocks_and_gate_is_rechecked(self):
        q = self.queue({'de2-115': flow('pass')})
        with open(q.quartus_lock, 'a') as external:
            fcntl.flock(external, fcntl.LOCK_EX)
            job = q.submit('n2t', 'de2-115', self.sha)
            await until(lambda: job.state == 'waiting')
            self.assertIn('Quartus lock', job.reason)
            self.assertIsNone(job.started)
            self.gate_values = [dict(ROOMY, mem_available_gib=0.5)]
        await until(lambda: 'MemAvailable' in job.reason)
        self.assertIsNone(job.started)
        await q.cancel(job.id)
        await until(lambda: job.state == 'cancelled')

    async def test_delayed_exit_keeps_slot_and_receipt_unpublished(self):
        q = self.queue({'de2-115': flow('hold', str(self.release))})
        first = q.submit('n2t', 'de2-115', self.sha)
        await until(lambda: first.state == 'running')
        exited = False
        pending = first.owner.pending
        with mock.patch.object(first.owner, 'pending', side_effect=lambda: pending() or (set() if exited else {(123, 1)})):
            other = synthesis.Queue(q.registry, root=self.repo, workdir=self.root / 'other',
                                    read_gate=self.read_gate, gate_poll=0.02, lock_path=q.lock_path,
                                    quartus_lock=q.quartus_lock)
            worker = asyncio.create_task(other.run())
            async def stop_other():
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
            self.addAsyncCleanup(stop_other)
            second = other.submit('n2t', 'de2-115', self.sha)
            self.release.write_text('go')
            await until(lambda: first.cleaning and second.state == 'waiting')
            await asyncio.sleep(0.1)
            self.assertIsNone(first.finished)
            self.assertEqual(self.images(), [])
            self.assertIsNone(second.started)
            self.assertTrue(q.marker.exists())
            exited = True
            await until(lambda: second.state == 'passed')
            self.assertEqual(first.state, 'passed')
            self.assertGreaterEqual(second.started, first.finished)
            self.assertFalse(q.marker.exists())

    async def test_unconfirmed_exit_quarantines_slot_across_daemon_exit(self):
        q = self.queue({'de2-115': flow('hold', str(self.release))}, cleanup_timeout=0.05)
        first = q.submit('n2t', 'de2-115', self.sha)
        await until(lambda: first.state == 'running')
        with mock.patch.object(first.owner, 'pending', return_value={(123, 1)}):
            self.release.write_text('go')
            await until(lambda: first.state == 'failed')
        self.assertIn('cleanup unconfirmed', first.reason)
        self.assertTrue(q.marker.exists())
        self.assertEqual(self.images(), [])
        with open(q.lock_path, 'a') as external:
            with self.assertRaises(BlockingIOError):
                fcntl.flock(external, fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Simulate OS lock release at daemon exit. The durable marker must
        # still prevent the next daemon from starting any command.
        for fd in q._retained_locks:
            os.close(fd)
        q._retained_locks.clear()
        other = synthesis.Queue(q.registry, root=self.repo, workdir=self.root / 'other',
                                read_gate=self.read_gate, gate_poll=0.02, lock_path=q.lock_path,
                                quartus_lock=q.quartus_lock)
        worker = asyncio.create_task(other.run())
        second = other.submit('n2t', 'de2-115', self.sha)
        try:
            await until(lambda: 'quarantined' in second.reason)
            self.assertIsNone(second.started)
            self.assertFalse((other.workdir / 'jobs' / second.id / 'tree').exists())
            await other.cancel(second.id)
        finally:
            worker.cancel()
            await asyncio.gather(worker, return_exceptions=True)
            # Test-only verified recovery after restoring the real exit oracle.
            self.assertTrue(first.owner.stop(1))
            first.owner.close()
            q.marker.unlink()

    async def test_missing_pidfd_support_refuses_before_any_process_launch(self):
        q = self.queue({'de2-115': flow('pass')})
        with mock.patch.object(synthesis.TaggedProcesses, 'require_support',
                               side_effect=RuntimeError('pidfd unavailable')):
            job = q.submit('n2t', 'de2-115', self.sha)
            await until(lambda: job.state == 'failed')
        self.assertIn('pidfd unavailable', job.reason)
        self.assertIsNone(job.started)
        self.assertFalse(q.marker.exists())
        self.assertFalse((q.workdir / 'jobs' / job.id / 'tree').exists())

    async def test_cancel_during_subprocess_creation_keeps_and_reaps_handle(self):
        q = self.queue({'de2-115': flow('pass')})
        original = asyncio.create_subprocess_exec
        created, release = asyncio.Event(), asyncio.Event()
        children = []
        async def delayed(*args, **kwargs):
            process = await original(*args, **kwargs)
            children.append(process)
            created.set()
            await release.wait()
            return process
        with mock.patch.object(asyncio, 'create_subprocess_exec', side_effect=delayed):
            job = q.submit('n2t', 'de2-115', self.sha)
            await created.wait()
            cancellation = asyncio.create_task(q.cancel(job.id))
            await asyncio.sleep(0.05)
            self.assertFalse(cancellation.done())
            self.assertTrue(q.marker.exists())
            release.set()
            await asyncio.wait_for(cancellation, 2)
        self.assertEqual(job.state, 'cancelled')
        self.assertTrue(all(child.returncode is not None for child in children))
        self.assertIsNone(job.process)
        self.assertFalse(q.marker.exists())

    async def test_gate_block_waits_shows_why_and_is_never_bypassed(self):
        low = dict(ROOMY, mem_available_gib=1.25, disk_free_gib=3.0)
        self.gate_values = [low] * 5 + [dict(ROOMY)]
        q = self.queue({'de2-115': flow('pass')})
        job = q.submit('n2t', 'de2-115', self.sha)
        await until(lambda: job.state == 'waiting')
        self.assertEqual(job.reason, 'MemAvailable 1.25 GiB < 2 GiB; free disk 3.00 GiB < 15 GiB')
        self.assertEqual(q.view()['gate']['blocked'], job.reason.split('; '))
        self.assertFalse((self.root / 'workdir/bench/jobs' / job.id / 'tree').exists(), 'no export before the gate')
        await until(lambda: job.state not in synthesis.ACTIVE)
        self.assertEqual(job.state, 'passed')
        self.assertIn('start gate blocked: MemAvailable 1.25 GiB', q.log_path(job).read_text())

    async def test_gate_that_stays_blocked_never_starts_and_cancel_ends_the_wait(self):
        self.gate_values = [dict(ROOMY, swap_free_gib=0.5)]
        q = self.queue({'de2-115': flow('pass')})
        job = q.submit('n2t', 'de2-115', self.sha)
        await until(lambda: job.state == 'waiting')
        await asyncio.sleep(0.3)
        self.assertEqual((job.state, job.started), ('waiting', None))
        await q.cancel(job.id)
        self.assertEqual(job.state, 'cancelled')
        self.assertEqual(self.images(), [])

    async def test_cancel_stops_only_the_jobs_processes(self):
        q = self.queue({'de2-115': flow('hang')})
        bystander = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'], start_new_session=True)
        self.addCleanup(bystander.wait)
        self.addCleanup(bystander.kill)
        job = q.submit('n2t', 'de2-115', self.sha)
        pid_file = self.root / 'workdir/bench/jobs' / job.id / 'tree/workdir/child.pid'
        await until(lambda: pid_file.exists() and pid_file.read_text())
        child = int(pid_file.read_text())
        self.assertNotEqual(os.getpgid(child), os.getpgid(job.process.pid), 'the tool leads its own group')
        flow_pid = job.process.pid
        await q.cancel(job.id)
        await until(lambda: job.state not in synthesis.ACTIVE)
        self.assertEqual(job.state, 'cancelled')
        self.assertFalse(alive(child) or alive(flow_pid), "cancel returns only after exit")
        self.assertIsNone(job.process, "direct child was awaited and released")
        self.assertTrue(alive(bystander.pid), 'an untagged process is never signalled')
        self.assertEqual(synthesis.tagged(job.tag), set())
        self.assertEqual(self.images(), [])
        self.assertEqual([(e['action'], e['result']) for e in self.log()], [('synthesis', 'cancelled')])

    async def test_cancel_of_a_queued_job_and_of_a_finished_one(self):
        q = self.queue({'de2-115': flow('hold', str(self.release)), 'de10-lite': flow('pass')})
        first = q.submit('n2t', 'de2-115', self.sha)
        second = q.submit('n2t', 'de10-lite', self.sha)
        await until(lambda: first.state == 'running')
        await q.cancel(second.id)
        self.assertEqual(second.state, 'cancelled')
        self.release.write_text('go')
        await until(lambda: first.state == 'passed')
        await asyncio.sleep(0.2)
        self.assertEqual(second.started, None)
        with self.assertRaises(synthesis.SynthesisError) as refused:
            await q.cancel(first.id)
        self.assertEqual(refused.exception.category, 'state')

    async def test_submission_needs_a_declared_flow_and_a_resolved_commit(self):
        q = self.queue({'de2-115': flow('pass')})
        self.assertEqual(await q.resolve('main'), self.sha)
        self.assertEqual(await q.resolve(self.sha[:10]), self.sha)
        for bad in ('-c', 'main..x', 'no-such-ref', '', None, 'a b'):
            with self.assertRaises(synthesis.SynthesisError, msg=bad):
                await q.resolve(bad)
        with self.assertRaises(synthesis.SynthesisError) as refused:
            q.submit('n2t', 'de10-lite', self.sha)
        self.assertIn('no bench synthesis flow', refused.exception.reason)
        for project in ('n2x', None, ['n2t']):
            with self.assertRaises(synthesis.SynthesisError):
                q.submit(project, 'de2-115', self.sha)
        with self.assertRaises(synthesis.SynthesisError):
            q.submit('n2t', 'de2-115', 'main')
        self.assertEqual(q.subject('n2t', 'de2-115', self.sha),
                         f'Synthesize n2t (nand2tetris) for DE2-115 (EP4CE115F29C7) at commit {self.sha}')

    async def test_shutdown_stops_the_running_job(self):
        q = self.queue({'de2-115': flow('hang')})
        job = q.submit('n2t', 'de2-115', self.sha)
        pid_file = self.root / 'workdir/bench/jobs' / job.id / 'tree/workdir/child.pid'
        await until(lambda: pid_file.exists() and pid_file.read_text())
        child = int(pid_file.read_text())
        await self.stop()
        await until(lambda: not alive(child))
        self.assertEqual(synthesis.tagged(job.tag), set())


class ProcessIdentityTests(unittest.TestCase):
    def test_replacement_before_pin_is_never_signalled(self):
        owner = synthesis.TaggedProcesses('tag')
        with mock.patch.object(synthesis, 'tagged', return_value={123}), \
             mock.patch.object(synthesis, 'process_identity', side_effect=[10, 11]), \
             mock.patch.object(os, 'pidfd_open', return_value=55), \
             mock.patch.object(os, 'close') as close, \
             mock.patch.object(signal, 'pidfd_send_signal') as send, \
             mock.patch.object(os, 'kill', side_effect=AssertionError('bare PID signal')):
            owner.capture()
            owner.send(signal.SIGSTOP)
            owner.send(signal.SIGKILL)
            send.assert_not_called()
            close.assert_called_once_with(55)

    def test_replacement_after_pin_cannot_receive_stop_or_kill(self):
        owner = synthesis.TaggedProcesses('tag')
        targets = []
        # Descriptor 55 pins the original; the integer PID now names a
        # replacement. Signalling through the descriptor stays on the original.
        with mock.patch.object(synthesis, 'tagged', return_value={123}), \
             mock.patch.object(synthesis, 'process_identity', return_value=10), \
             mock.patch.object(os, 'pidfd_open', return_value=55), \
             mock.patch.object(os, 'close'), \
             mock.patch.object(signal, 'pidfd_send_signal', side_effect=lambda fd, sig: targets.append((fd, sig))), \
             mock.patch.object(os, 'kill', side_effect=AssertionError('replacement was signalled')):
            owner.capture()
            with mock.patch.object(synthesis, 'process_identity', return_value=11), \
                 mock.patch.object(synthesis, 'tagged', return_value=set()):
                owner.capture()
                owner.send(signal.SIGSTOP)
                owner.send(signal.SIGKILL)
            owner.close()
        self.assertEqual(targets, [(55, signal.SIGSTOP), (55, signal.SIGKILL)])


class GateTests(unittest.TestCase):
    def test_job_ids_do_not_repeat_across_daemon_processes_at_the_same_time(self):
        code = "import synthesis; print(synthesis.Job('p','b','d','c',{},lambda:0).id)"
        ids = [subprocess.run([sys.executable, '-B', '-c', code], cwd=HERE.parent,
                              capture_output=True, text=True, check=True, timeout=10).stdout.strip()
               for _ in range(2)]
        self.assertNotEqual(*ids)
        self.assertTrue(all(synthesis.JOB_ID.fullmatch(value) for value in ids))

    def test_read_gate_parses_meminfo_and_disk(self):
        root = Path(tempfile.mkdtemp(prefix='bench-gate-', dir=os.environ.get('TMPDIR')))
        self.addCleanup(shutil.rmtree, root)
        meminfo = root / 'meminfo'
        meminfo.write_text('MemTotal: 7000000 kB\nMemAvailable: 2097152 kB\nSwapFree: 1048576 kB\n')
        values = synthesis.read_gate(root / 'not/yet/created', meminfo)
        self.assertEqual((values['mem_available_gib'], values['swap_free_gib']), (2.0, 1.0))
        self.assertGreater(values['disk_free_gib'], 0)
        self.assertEqual(synthesis.gate_reasons(GATE, dict(values, disk_free_gib=20.0)),
                         ['free swap 1.00 GiB < 4 GiB'])
        self.assertEqual(synthesis.gate_reasons(GATE, ROOMY), [])
        meminfo.write_text('MemAvailable: 2097151 kB\nSwapFree: 4194304 kB\n')
        almost = synthesis.read_gate(root, meminfo)
        self.assertLess(almost['mem_available_gib'], 2)
        self.assertTrue(synthesis.gate_reasons(GATE, dict(almost, disk_free_gib=20.0)))


class RegistryTests(unittest.TestCase):
    def test_committed_flows_are_the_projects_own_and_n2l_has_none(self):
        boards, projects, _gate = registry.load_committed()
        flows = {(pid, bid): pair['synthesis'] for pid, p in projects.items()
                 for bid, pair in p['boards'].items() if 'synthesis' in pair}
        self.assertEqual(set(flows), {('n2t', 'de2-115'), ('n2m', 'de2-115'), ('n2m', 'de10-lite'),
                                      ('n2d', 'de2-115'), ('n2d', 'de10-lite')})
        self.assertNotIn('synthesis', projects['n2l']['boards']['de2-115'])
        for (pid, bid), entry in flows.items():
            self.assertTrue((registry.ROOT / entry['argv'][0]).is_file(), entry['argv'][0])

    def test_each_flow_builds_for_its_board_device(self):
        """The SOF each flow produces is the project for the tab's device, per the project's own config."""
        boards, projects, _gate = registry.load_committed()
        root = registry.ROOT
        n2d = json.loads((root / 'src/nand2doom/cfg/n2d_quartus.json').read_text())
        expect = {('n2d', 'de10-lite'): (n2d['project'], n2d['device']),
                  ('n2d', 'de2-115'): (n2d['boards']['de2_115']['project'], n2d['boards']['de2_115']['device'])}
        for bid, path in (('de10-lite', 'n2m_quartus.json'), ('de2-115', 'n2m_de2_115_quartus.json')):
            config = json.loads((root / 'src/nand2mario/cfg' / path).read_text())
            expect[('n2m', bid)] = (config['project'], config['device'])
        qsf = (root / 'src/nand2tetris/fpga/hack_de2_115.qsf').read_text()
        expect[('n2t', 'de2-115')] = ('hack_de2_115', re.search(r'set_global_assignment -name DEVICE (\S+)', qsf)[1])
        for (pid, bid), (project, device) in expect.items():
            entry = projects[pid]['boards'][bid]['synthesis']
            self.assertEqual(Path(entry['sof']).name, f'{project}.sof', (pid, bid))
            self.assertEqual(device, boards[bid].device, (pid, bid))

    def test_invalid_flows_are_refused(self):
        good = flow('pass')
        bad = [dict(good, quartus_lock='none'), dict(good, argv=[]), dict(good, argv=['/usr/bin/quartus_sh']), dict(good, argv=['src/../x.py']),
               dict(good, argv=['src/x.py', 'a b']), dict(good, argv=['src/x.py', '$(x)']),
               dict(good, sof='/tmp/x.sof'), dict(good, sof='workdir/x.pof'), dict(good, sof='workdir/../x.sof'),
               dict(good, checks=[dict(file='workdir/x.json', key='k')]),
               dict(good, checks=[dict(file='src/x.json', key='k', equals=True)]),
               dict(good, checks=[dict(file='workdir/x.json', key='k', equals=[1])]),
               dict(good, extra=1)]
        registry._synthesis(good, 'good')
        for entry in bad:
            with self.assertRaises(registry.RegistryError, msg=entry):
                registry._synthesis(entry, 'bad')


if __name__ == '__main__':
    unittest.main()
