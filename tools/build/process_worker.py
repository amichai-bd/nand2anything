"""One Linux regression process-tree owner; internal, never kills by name."""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


def processes():
    result = {}
    for item in Path("/proc").iterdir():
        if not item.name.isdecimal():
            continue
        try:
            text = (item / "stat").read_text()
            fields = text[text.rfind(")") + 2:].split()
            result[int(item.name)] = (int(fields[1]), int(fields[19]), fields[0])
        except (OSError, ValueError, IndexError):
            continue
    return result


def descendants(table, parent):
    selected = {parent}
    while True:
        found = {pid for pid, (ppid, _, _) in table.items() if ppid in selected}
        if found <= selected:
            break
        selected |= found
    return {pid: table[pid] for pid in selected - {parent} if pid in table}


def signal_identity(pid, start, signum):
    """pidfd pins the process; verify its start tick before signalling."""
    try:
        fd = os.pidfd_open(pid)
    except ProcessLookupError:
        return
    try:
        current = processes().get(pid)
        if current is not None and current[1] == start:
            signal.pidfd_send_signal(fd, signum)
    except ProcessLookupError:
        pass
    finally:
        os.close(fd)


def run_owned(argv, cwd, timeout, log_path, *, deadline=None):
    if (not argv or any(not isinstance(a, str) or not a for a in argv)
            or isinstance(timeout, bool) or not isinstance(timeout, (float, int))
            or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError("explicit argv and finite positive timeout required")
    if not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
        raise ValueError("Linux pidfd ownership support required")
    # Every job has its own worker, so adopted orphan descendants cannot be
    # confused with another concurrent job. PR_SET_CHILD_SUBREAPER=36.
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(36, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "cannot establish child subreaper")
    if descendants(processes(), os.getpid()):
        raise ValueError("worker already owns children; refuse ambiguous assignment")
    cancelled = False
    def cancel(_signum, _frame):
        nonlocal cancelled
        cancelled = True
    signal.signal(signal.SIGTERM, cancel)
    signal.signal(signal.SIGINT, cancel)
    started = time.monotonic()
    if deadline is not None and (isinstance(deadline, bool) or not isinstance(deadline, (float, int)) or not math.isfinite(deadline)):
        raise ValueError('finite absolute deadline required')
    deadline = min(started + timeout, deadline) if deadline is not None else started + timeout
    owned = {}
    own_start = processes()[os.getpid()][1]
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    def persist_ownership():
        path = log_path.with_name('ownership.json')
        temporary = path.with_suffix('.pending')
        with temporary.open('w') as stream:
            json.dump(dict(boot=boot, owned={os.getpid(): own_start, **owned}), stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    persist_ownership()
    with log_path.open("xb") as log:
        if cancelled or time.monotonic() >= deadline:
            return dict(result='CANCELLED' if cancelled else 'TIMEOUT', returncode=None,
                        elapsed=time.monotonic()-started, owned_recorded=0, leftover_owned={},
                        unexpected_descendants=False, cancelled=cancelled, monitor_error=None)
        child = subprocess.Popen(argv, cwd=cwd, stdout=log, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
        result, code = None, None
        monitor_error = None
        try:
            while result is None:
                current = descendants(processes(), os.getpid())
                before_owned = dict(owned)
                owned.update({pid: row[1] for pid, row in current.items()})
                if owned != before_owned:
                    persist_ownership()
                # Reap only adopted, already-exited descendants while the tool
                # is running. Otherwise a tool waiting for its killed process
                # group to disappear sees our zombies until it itself exits.
                # The original child stays exclusively owned by Popen.poll().
                for pid, (ppid, _, state) in current.items():
                    if ppid == os.getpid() and pid != child.pid and state == 'Z':
                        try:
                            os.waitpid(pid, os.WNOHANG)
                        except ChildProcessError:
                            pass
                code = child.poll()
                if cancelled:
                    result = "CANCELLED"
                elif time.monotonic() >= deadline:
                    result = "TIMEOUT"
                elif code is not None:
                    result = "PASS" if code == 0 else "FAIL"
                else:
                    time.sleep(0.01)
        except BaseException as error:
            # Even monitor exceptions must go through descendant cleanup.
            # Retain the supervision failure separately from the tool's status.
            monitor_error = f"{type(error).__name__}: {error}"
            result = "FAIL"

        # Cleanup includes detached/reparented grandchildren, even when the
        # original tool has exited. Never stop at leader exit alone.
        survivors = {}
        unexpected = False
        for signum, grace in ((signal.SIGTERM, 0.25), (signal.SIGKILL, 1.0)):
            deadline = time.monotonic() + grace
            while True:
                child.poll()  # Reap the original Popen child through its owner.
                table = processes()
                current = descendants(table, os.getpid())
                owned.update({pid: row[1] for pid, row in current.items()})
                persist_ownership()
                for pid, (ppid, _, state) in current.items():
                    if ppid == os.getpid() and pid != child.pid and state == "Z":
                        try:
                            os.waitpid(pid, os.WNOHANG)
                        except ChildProcessError:
                            pass
                survivors = {pid: tick for pid, tick in owned.items()
                             if pid in table and table[pid][1] == tick and table[pid][2] != "Z"}
                if not survivors:
                    break
                unexpected |= result == "PASS"
                for pid, tick in survivors.items():
                    signal_identity(pid, tick, signum)
                if time.monotonic() >= deadline:
                    break
                time.sleep(0.01)
            if not survivors:
                break
        child.poll()
        if survivors or unexpected:
            result = "FAIL"
        return dict(result=result, returncode=code, elapsed=time.monotonic()-started,
                    owned_recorded=len(owned), leftover_owned=survivors,
                    unexpected_descendants=unexpected, cancelled=cancelled,
                    monitor_error=monitor_error)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", type=Path)
    args = parser.parse_args()
    job = json.loads(args.job.read_text())
    root = Path(job["cwd"]).resolve()
    output = args.job.resolve().parent
    # Runner constructs each fresh job below its own repository workdir.
    if not output.is_relative_to(root / "workdir"):
        raise ValueError("job output outside workdir")
    result = run_owned(job["argv"], root, job["timeout"], output / "tool.log", deadline=job.get('deadline'))
    destination = output / "result.json"
    with destination.open("x") as stream:
        json.dump(result, stream, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    return 0 if result["result"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
