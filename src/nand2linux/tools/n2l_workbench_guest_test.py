"""One explicit host-C test campaign; no SDK, target ELF, device or HDL action."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import signal
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[3]


def processes():
    result = {}
    for path in Path('/proc').iterdir():
        if not path.name.isdecimal():
            continue
        try:
            fields = (path/'stat').read_text().rsplit(')', 1)[1].split()
            result[int(path.name)] = (int(fields[1]), int(fields[19]))
        except (OSError, ValueError, IndexError):
            pass
    return result


def owned(snapshot, root, known):
    identities = {pid: start for pid, start in known.items()
                  if pid in snapshot and snapshot[pid][1] == start}
    parents = {os.getpid(), root, *identities}
    while True:
        added = {pid: start for pid, (ppid, start) in snapshot.items()
                 if ppid in parents and pid not in parents}
        if not added:
            break
        identities.update(added)
        parents.update(added)
    if root in snapshot:
        identities[root] = snapshot[root][1]
    return identities


def campaign(output, wire_oracle=None, child_oracle=None):
    if output.resolve() != output or not output.is_relative_to(ROOT/'workdir'):
        raise ValueError('canonical fresh issue workdir path required')
    output.mkdir(parents=True, exist_ok=False)
    (output/'tmp').mkdir()
    (output/'fixtures').mkdir()
    # Adopt escaped/session-separated descendants for bounded owned teardown.
    if ctypes.CDLL(None, use_errno=True).prctl(36, 1, 0, 0, 0):
        raise OSError(ctypes.get_errno(), 'PR_SET_CHILD_SUBREAPER')
    start = time.monotonic()
    deadline = start + 60
    records = []
    env = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TMPDIR': str(output/'tmp')}

    def run(label, argv, cap):
        rec = {'label': label, 'argv': argv, 'cap_seconds': cap}
        records.append(rec)
        proc, tracked, timed_out = None, {}, False
        begun = time.monotonic()
        try:
            with (output/(label+'.log')).open('xb') as log:
                proc = subprocess.Popen(argv, cwd=ROOT, env=env, stdin=subprocess.DEVNULL,
                                        stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                rec.update(pid=proc.pid, pgid=proc.pid)
                end = min(begun+cap, deadline-3)
                while True:
                    tracked = owned(processes(), proc.pid, tracked)
                    rc = proc.poll()
                    if time.monotonic() >= end:
                        timed_out = True
                        break
                    if rc is not None:
                        break
                    if log.tell() > 1024*1024:
                        raise RuntimeError('diagnostic output bound exceeded')
                    time.sleep(.01)
        finally:
            if proc is not None:
                tracked = owned(processes(), proc.pid, tracked)
                rec['precleanup_pids'] = sorted(tracked)
                # Cleanup runs after success, assertion failure, timeout or exception.
                for sig in (signal.SIGTERM, signal.SIGKILL):
                    snapshot = processes()
                    for pid, birth in tracked.items():
                        if pid in snapshot and snapshot[pid][1] == birth:
                            try:
                                os.kill(pid, sig)
                            except ProcessLookupError:
                                pass
                    until = min(time.monotonic()+.25, deadline)
                    while time.monotonic() < until:
                        proc.poll()  # reap Popen's child before general adopted children
                        if proc.returncode is not None:
                            while True:
                                try:
                                    if os.waitpid(-1, os.WNOHANG)[0] == 0:
                                        break
                                except ChildProcessError:
                                    break
                        tracked = owned(processes(), proc.pid, tracked)
                        if not tracked:
                            break
                        time.sleep(.01)
                rec.update(returncode=proc.poll(), timed_out=timed_out or time.monotonic()-begun >= cap,
                           remaining_owned_pids=sorted(tracked), elapsed_seconds=time.monotonic()-begun)
            (output/'commands.json').write_text(json.dumps(records, indent=2)+'\n')
        if (rec['returncode'] != 0 or rec['timed_out'] or rec['precleanup_pids'] or rec['remaining_owned_pids']):
            raise RuntimeError(label+' failed; no automatic retry')
        if time.monotonic() >= deadline:
            raise RuntimeError('campaign deadline exceeded')

    source = ROOT/'src/nand2linux/sw/workbench'
    selected_compiler = shutil.which(os.environ.get('N2L_HOST_CC', '/usr/bin/cc'))
    if selected_compiler is None:
        raise ValueError('host C compiler unavailable')
    compiler = Path(selected_compiler).resolve()
    paths = [source/'service.c', source/'child_reaper.c', source/'service.h', source/'fd_close.h', source/'fd_close_test.c', source/'host_test.c', source/'worker_files.c', source/'worker_files.h',
             source/'sha256.c', source/'sha256.h', source/'file_test.c',
             ROOT/'src/nand2linux/tools/n2l_file_service.py',
             ROOT/'src/nand2linux/tools/tests/test_n2l_file_service.py', compiler, Path(__file__).resolve()]
    extra_sources, extra_flags = [], []
    if wire_oracle is not None:
        import sys
        sys.path.insert(0, str(ROOT))
        from src.nand2linux.tools.n2l_workbench_wire_fixture import prepare
        paths += prepare(wire_oracle, output)
        paths += [source/'wire_adapter.c', source/'wire_adapter.h', source/'wire_test.c']
        extra_sources = [str(source/'wire_adapter.c'), str(source/'wire_test.c')]
        extra_flags = ['-DN2L_WORKBENCH_WIRE_TEST', '-I'+str(output)]
    if child_oracle is not None:
        import sys
        sys.path.insert(0, str(ROOT))
        from src.nand2linux.tools.n2l_workbench_child_fixture import prepare
        paths += prepare(child_oracle, output)
        paths += [source/'child_adapter.c', source/'child_adapter.h', source/'child_adapter_test.c']
        extra_sources += [str(source/'child_adapter.c'), str(source/'child_adapter_test.c')]
        extra_flags += ['-DN2L_WORKBENCH_CHILD_TEST', '-I'+str(output)]
    pins = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}
    (output/'pins.json').write_text(json.dumps(pins, indent=2)+'\n')
    try:
        run('compile', [str(compiler), '-std=c11', '-D_GNU_SOURCE', '-DN2L_WORKBENCH_HOST_TEST',
                        '-O2', '-Wall', '-Wextra', '-Werror', *extra_flags, str(source/'service.c'),
                        str(source/'child_reaper.c'), str(source/'worker_files.c'), str(source/'sha256.c'),
                        str(source/'file_test.c'), str(source/'fd_close_test.c'), str(source/'host_test.c'), *extra_sources, '-o', str(output/'host_test')], 20)
        if (output/'compile.log').read_bytes():
            raise RuntimeError('compiler diagnostics require disposition')
        run('host-test', [str(output/'host_test'), str(output/'fixtures')], 25)
        if 'ALL HOST_TEST CASES PASS; no children remain' not in (output/'host-test.log').read_text():
            raise RuntimeError('missing behavior evidence')
        run('python-reference', ['/usr/bin/python3', '-B', '-W', 'error', '-m', 'unittest',
                                'src.nand2linux.tools.tests.test_n2l_file_service'], 10)
        golden = bytes(range(256))*1024
        expected_hash = hashlib.sha256(golden).hexdigest()
        if ('SHA256-256K:'+expected_hash not in (output/'host-test.log').read_text() or
                (output/'fixtures/large.bin').read_bytes() != golden):
            raise RuntimeError('independent hashlib/binary fixture mismatch')
        if time.monotonic() >= deadline:
            raise RuntimeError('campaign deadline exceeded after reference validation')
        result = {'status': 'PASS' , 'elapsed_seconds': time.monotonic()-start,
                  'campaign_cap_seconds': 60, 'target_executed': False, 'commands': records}
    except BaseException as exc:
        result = {'status': 'FAIL', 'error': repr(exc), 'elapsed_seconds': time.monotonic()-start,
                  'campaign_cap_seconds': 60, 'commands': records}
        (output/'result.json').write_text(json.dumps(result, indent=2)+'\n')
        raise
    (output/'result.json').write_text(json.dumps(result, indent=2)+'\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--wire-oracle', type=Path, help='extracted exact approved Python codec snapshot')
    parser.add_argument('--child-oracle', type=Path, help='extracted exact child codec snapshot')
    args = parser.parse_args()
    print(json.dumps(campaign(Path(args.output).absolute(), args.wire_oracle, args.child_oracle)))
