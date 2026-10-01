#!/usr/bin/env python3
"""Run Python tests with mandatory SQLite recording; read legacy JSON helpers.

Legacy helper APIs use one JSON object under ``workdir/dashboard/runs/`` in the
validated importer shape (see observations.validate) with ``result`` and
``total_s`` filled. The dashboard reads these files read-only on every refresh
and shows them as LOCAL unpublished observations; publishing one later is a
plain ``observations.py`` import. This module is stdlib only and never touches
``cfg/`` or git state.

Subcommands:

  unittest  run one Python test module in its own process group and record it
  campaign  run several modules sequentially, stop at the first non-PASS
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from observations import normalize, validate  # noqa: E402

RUNS = Path("workdir/dashboard/runs")
PRIVATE = ("/home/", "/Users/", "/mnt/")
POLL_S = 0.01


class RecordError(ValueError):
    pass


def repository_root():
    return HERE.parents[1]


def utcnow():
    return datetime.now(timezone.utc)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def git_state(root):
    """(revision or None, dirty) using read-only git with a short bound."""
    try:
        revision = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"], check=True,
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
        dirty = bool(subprocess.run(
            ["git", "-C", str(root), "status", "--porcelain"], check=True,
            capture_output=True, text=True, timeout=10,
        ).stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return None, True
    return (revision if re.fullmatch(r"[0-9a-f]{40}", revision) else None), dirty


def public_token(token, root):
    """Render a command token without machine paths: repository paths become relative."""
    root = str(Path(root).resolve())
    if token.startswith(root + os.sep):
        return token[len(root) + 1:]
    if any(marker in token for marker in PRIVATE):
        return Path(token).name or "<path>"
    return token


def public_command(argv, root):
    return shlex.join(public_token(str(token), root) for token in argv)


def run_id_for(slug, now=None):
    stamp = (now or utcnow()).strftime("%Y%m%dT%H%M%S%fZ")
    slug = re.sub(r"[^A-Za-z0-9_.:-]+", "-", slug).strip("-")[:80] or "run"
    return f"{stamp}-{slug}"


def runs_directory(root, runs_dir=None):
    """Records live under the selected workdir; the dashboard reads the default one."""
    return Path(runs_dir).resolve() if runs_dir else Path(root).resolve() / RUNS


def public_runs(root, runs_dir):
    """Repository-relative evidence prefix, or a bare name when outside the checkout."""
    try:
        return runs_directory(root, runs_dir).relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return "workdir-runs"


def known_run_ids(root, runs_dir=None):
    """(id, run_id) pairs already committed or already recorded locally."""
    known = set()
    committed = Path(root) / "cfg/dashboard-observations.json"
    if committed.is_file():
        try:
            for record in normalize(json.loads(committed.read_text())):
                known.add((record["id"], record["run_id"]))
        except (OSError, ValueError, TypeError, KeyError):
            pass
    runs = runs_directory(root, runs_dir)
    if runs.is_dir():
        for name in os.listdir(runs):
            path = runs / name
            if not name.endswith(".json") or path.is_symlink() or not path.is_file():
                continue
            try:
                record = json.loads(path.read_text())
                known.add((record["id"], record["run_id"]))
            except (OSError, ValueError, TypeError, KeyError):
                continue
    return known


def write_record(root, record, evidence_payload, runs_dir=None):
    """Validate, then atomically write evidence and record; nothing on failure.

    ``evidence_payload`` is a JSON-serializable result object; it becomes
    ``workdir/dashboard/runs/evidence/<run_id>/result.json`` and its SHA-256 is
    the record's evidence hash. Returns (record_path, evidence_path).
    """
    root = Path(root).resolve()
    runs = runs_directory(root, runs_dir)
    record = dict(record)
    run_id = str(record.get("run_id", ""))
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", run_id):
        raise RecordError("invalid run id")
    evidence_dir = runs / "evidence" / run_id
    evidence_path = evidence_dir / "result.json"
    record_path = runs / f"{run_id}.json"
    encoded = (json.dumps(evidence_payload, indent=1, sort_keys=True) + "\n").encode()
    record.setdefault("evidence", f"{public_runs(root, runs_dir)}/evidence/{run_id}/result.json")
    record["evidence_sha256"] = hashlib.sha256(encoded).hexdigest()
    record.setdefault("recorded_at", utcnow().isoformat())
    record = validate(record)
    if record.get("result") not in ("PASS", "FAIL", "TIMEOUT", "incomplete"):
        raise RecordError("terminal result required")
    if record["result"] in ("PASS", "FAIL") and record.get("total_s") is None:
        raise RecordError("measured total_s required for PASS/FAIL")
    if (record["id"], run_id) in known_run_ids(root, runs_dir):
        raise RecordError("gate/run id already recorded or committed")
    if record_path.exists() or evidence_dir.exists():
        raise RecordError("run id already exists on disk")
    runs.mkdir(parents=True, exist_ok=True)
    evidence_dir.mkdir(parents=True, exist_ok=False)
    evidence_path.write_bytes(encoded)
    body = (json.dumps(record, indent=1) + "\n").encode()
    with tempfile.NamedTemporaryFile(dir=runs, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(temp, record_path)
    finally:
        temp.unlink(missing_ok=True)
    return record_path, evidence_path


def base_record(root, gate_id, run_id, argv, result, total_s, *, tool_profile, scope,
                metrics=None, observed_at=None, command_provenance=None):
    revision, dirty = git_state(root)
    if revision is None:
        raise RecordError("cannot determine the measured git revision")
    record = dict(
        id=gate_id, run_id=run_id, revision=revision,
        observed_at=(observed_at or utcnow()).isoformat(),
        result=result, cache="unknown",
        tool_profile=(tool_profile + ("; dirty worktree" if dirty else ""))[:256],
        total_s=total_s, build_s=None, execution_s=None,
        command=public_command(argv, root), scope=scope,
        metrics={k: v for k, v in (metrics or {}).items() if v is not None},
    )
    if command_provenance:
        record["command_provenance"] = command_provenance
    return record


def supervise(argv, *, cwd, cap_s, log_dir, env=None):
    """Run argv once in its own process group; return an exit-observed result dict."""
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=False)
    with open(log_dir / "stdout.log", "wb") as out, open(log_dir / "stderr.log", "wb") as err:
        started_at = utcnow()
        supervised_start = time.monotonic()
        process = subprocess.Popen(argv, cwd=str(cwd), stdout=out, stderr=err,
                                   env=env, start_new_session=True)
        pgid = os.getpgid(process.pid)
        t0 = time.monotonic()
        timed_out = False
        while True:
            rc = process.poll()
            if rc is not None:
                break
            if time.monotonic() - t0 > cap_s:
                timed_out = True
                try:
                    os.killpg(pgid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                rc = process.wait()
                break
            time.sleep(POLL_S)
        elapsed = round(time.monotonic() - t0, 3)
        # Supervised time brackets the exit-observed wall, including fork/exec.
        supervised = max(round(time.monotonic() - supervised_start, 6), elapsed)
    try:
        os.killpg(pgid, 0)
        survivors = True
    except ProcessLookupError:
        survivors = False
    return dict(
        argv=list(argv), return_code=rc, timed_out=timed_out, elapsed_s=elapsed,
        supervised_elapsed_s=supervised, started_at=started_at.isoformat(),
        ended_at=utcnow().isoformat(), pid=process.pid, pgid=pgid,
        group_alive_after_wait=survivors,
        stdout_sha256=sha256(log_dir / "stdout.log"), stderr_sha256=sha256(log_dir / "stderr.log"),
    )


def parse_unittest(stderr_text):
    match = re.search(r"^Ran (\d+) tests? in ([\d.]+)s", stderr_text, re.M)
    tests = int(match.group(1)) if match else 0
    body = float(match.group(2)) if match else None
    skipped = re.search(r"skipped=(\d+)", stderr_text)
    ok = bool(re.search(r"^OK\s*(\(.*\))?\s*$", stderr_text, re.M))
    return tests, body, int(skipped.group(1)) if skipped else 0, ok


def status_metrics(return_code):
    """Metrics are nonnegative: a signal death is reported as the signal number."""
    if return_code is None:
        return {}
    return dict(return_code=return_code) if return_code >= 0 else dict(killed_by_signal=-return_code)


def unittest_verdict(result, tests, skipped, ok):
    if result["timed_out"]:
        return "TIMEOUT"
    if tests == 0 or skipped:
        return "incomplete"
    return "PASS" if ok and result["return_code"] == 0 else "FAIL"


UNITTEST_SCOPE = (
    "Single host-only module run recorded by tools/dashboard/runrecord.py, not "
    "HDL/native/device. Command wall is post-poll exit-observed elapsed (10ms polling, "
    "rounded to milliseconds), excluding settle/cleanup. Supervised elapsed and "
    "unittest-reported body time are separate metrics, not inferred build/run "
    "components. Cache state unknown. Skips or zero tests are incomplete, never PASS."
)


def record_unittest(root, start, pattern, *, interpreter=None, cap_s=600.0, runs_dir=None):
    """Run one module with unittest discovery and write its record. Returns (rc, record_path)."""
    root = Path(root).resolve()
    interpreter = interpreter or sys.executable
    gate_id = f"python:{Path(start).as_posix()}/{pattern}"
    run_id = run_id_for(f"unittest-{Path(pattern).stem}")
    argv = [interpreter, "-B", "-m", "unittest", "discover", "-s", str(start), "-p", pattern]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    log_dir = runs_directory(root, runs_dir) / "evidence" / run_id
    result = supervise(argv, cwd=root, cap_s=cap_s, log_dir=log_dir, env=env)
    tests, body, skipped, ok = parse_unittest((log_dir / "stderr.log").read_text(errors="replace"))
    verdict = unittest_verdict(result, tests, skipped, ok)
    module = root / start / pattern
    result.update(id=gate_id, verdict=verdict, tests=tests, skipped=skipped,
                  unittest_reported_body_s=body,
                  module_sha256=sha256(module) if module.is_file() else None,
                  interpreter_sha256=sha256(interpreter) if Path(interpreter).is_file() else None)
    # An incomplete run (skips or zero tests) keeps its wall time as a metric only,
    # never as a measured gate duration.
    total = None if verdict == "incomplete" else result["elapsed_s"]
    record = base_record(
        root, gate_id, run_id, argv, verdict, total,
        tool_profile=f"CPython{sys.version_info.major}.{sys.version_info.minor} host unittest via runrecord; exit-observed poll10ms",
        scope=UNITTEST_SCOPE,
        metrics=dict(tests=tests, skipped=skipped, unittest_reported_body_s=body,
                     supervised_elapsed_s=result["supervised_elapsed_s"], owned_processes=1,
                     wall_s=result["elapsed_s"] if total is None else None,
                     **status_metrics(result["return_code"])),
        observed_at=datetime.fromisoformat(result["started_at"]),
        command_provenance=(f"Module SHA256 {result['module_sha256']}; interpreter SHA256 "
                            f"{result['interpreter_sha256']}; stdout SHA256 {result['stdout_sha256']}; "
                            f"stderr SHA256 {result['stderr_sha256']}; pid {result['pid']} pgid {result['pgid']} "
                            f"rc {result['return_code']}"),
    )
    # The evidence directory already holds the logs; write result.json beside them.
    record_path, _ = write_record_in_existing_dir(root, record, result, log_dir, runs_dir)
    rc = 124 if result["timed_out"] else result["return_code"]
    return rc, record_path


def write_record_in_existing_dir(root, record, payload, evidence_dir, runs_dir=None):
    """Like write_record, but the evidence directory (with logs) already exists."""
    root = Path(root).resolve()
    runs = runs_directory(root, runs_dir)
    run_id = record["run_id"]
    evidence_path = Path(evidence_dir) / "result.json"
    record_path = runs / f"{run_id}.json"
    encoded = (json.dumps(payload, indent=1, sort_keys=True) + "\n").encode()
    record = dict(record, evidence=f"{public_runs(root, runs_dir)}/evidence/{run_id}/result.json",
                  evidence_sha256=hashlib.sha256(encoded).hexdigest())
    record.setdefault("recorded_at", utcnow().isoformat())
    record = validate(record)
    if (record["id"], run_id) in known_run_ids(root, runs_dir) or record_path.exists():
        raise RecordError("gate/run id already recorded or committed")
    evidence_path.write_bytes(encoded)
    body = (json.dumps(record, indent=1) + "\n").encode()
    with tempfile.NamedTemporaryFile(dir=runs, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    try:
        os.replace(temp, record_path)
    finally:
        temp.unlink(missing_ok=True)
    return record_path, evidence_path


BUILD_SCOPE = (
    "Build tool action recorded by tools/build/build.py through runrecord: wall time "
    "from action start to observed exit including Verilator/cocotb child processes, not "
    "a physical or synthesis result. Cache state unknown; build/execution components not "
    "separated. TIMEOUT means the configured wall cap expired; FAIL includes artifact "
    "validation failures with the builder's own exit status."
)


def record_build_action(root, target, action, kind, argv, status, elapsed_s, *,
                        verilator=None, seed=None, artifacts=(), runs_dir=None):
    """Record one executed build action; caller decides whether to swallow errors.

    Status mapping: 0 PASS; 124 TIMEOUT; 2/127 never executed (returns None);
    anything else FAIL. ``artifacts`` are (label, path) pairs hashed when present.
    """
    if status in (2, 127):
        return None
    result = "PASS" if status == 0 else "TIMEOUT" if status == 124 else "FAIL"
    run_id = run_id_for(f"build-{target}-{action}")
    payload = dict(id=f"registry:{target}:{action}", verdict=result, return_code=status,
                   timed_out=status == 124, elapsed_s=elapsed_s, argv=[str(a) for a in argv],
                   artifacts={label: (sha256(path) if Path(path).is_file() else None) for label, path in artifacts})
    metrics = dict(artifacts_present=sum(v is not None for v in payload["artifacts"].values()), **status_metrics(status))
    results_xml = dict(artifacts).get("results.xml")
    if results_xml and Path(results_xml).is_file():
        try:
            import xml.etree.ElementTree as ET
            suites = list(ET.parse(results_xml).getroot().iter("testsuite"))
            metrics["tests"] = sum(int(s.get("tests", "0")) for s in suites)
            metrics["failures"] = sum(int(s.get("failures", "0")) + int(s.get("errors", "0")) for s in suites)
        except (OSError, ValueError, ET.ParseError):
            pass
    profile = f"build.py {kind} {action}"
    if verilator:
        profile += f"; verilator {Path(str(verilator)).name}"
    if seed is not None:
        profile += f"; seed {seed}"
    record = base_record(root, f"registry:{target}:{action}", run_id, argv, result, elapsed_s,
                         tool_profile=profile, scope=BUILD_SCOPE, metrics=metrics)
    return write_record(root, record, payload, runs_dir)[0]


def campaign(root, plan, *, cap_each_s, cap_total_s, runs_dir=None):
    """Sequential modules, stop at first non-PASS, no retries. Returns 0 only if all PASS."""
    started = time.monotonic()
    outcomes = []
    for entry in plan:
        if time.monotonic() - started > cap_total_s:
            print("aggregate cap reached; remaining modules unmeasured", file=sys.stderr)
            break
        rc, record_path = record_unittest(root, entry["start"], entry["pattern"],
                                          interpreter=entry.get("interpreter"), cap_s=cap_each_s, runs_dir=runs_dir)
        verdict = json.loads(Path(record_path).read_text())["result"]
        outcomes.append(dict(start=entry["start"], pattern=entry["pattern"], verdict=verdict, rc=rc,
                             record=str(Path(record_path).relative_to(Path(root).resolve()))))
        print(json.dumps(outcomes[-1]))
        if verdict != "PASS":
            print("stop-first: module did not PASS; remaining modules unmeasured", file=sys.stderr)
            break
    return 0 if outcomes and len(outcomes) == len(plan) and all(o["verdict"] == "PASS" for o in outcomes) else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=repository_root(), help="checkout root (default: this script's checkout)")
    parser.add_argument("--runs-dir", type=Path, help="retired execution option; use N2A_RUN_DB for mandatory SQLite recording")
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("unittest", help="run one module and record it")
    one.add_argument("-s", "--start", required=True, help="repository-relative discovery directory")
    one.add_argument("-p", "--pattern", required=True, help="module file name, e.g. test_x.py")
    one.add_argument("--python", help="interpreter (default: this interpreter)")
    one.add_argument("--cap", type=float, default=600.0, help="wall cap in seconds")
    many = sub.add_parser("campaign", help="run several modules, stop at first non-PASS")
    many.add_argument("--plan", required=True, type=Path, help="JSON list of {start, pattern, interpreter?}")
    many.add_argument("--cap-each", type=float, default=120.0)
    many.add_argument("--cap-total", type=float, default=600.0)
    args = parser.parse_args(argv)
    try:
        if args.runs_dir is not None:
            raise RecordError('--runs-dir is retired for execution; use N2A_RUN_DB for the mandatory database')
        owner_root = repository_root()
        if str(owner_root) not in sys.path:
            sys.path.insert(0, str(owner_root))
        from tools.build.python_run import run
        if args.command == "unittest":
            rc, path = run(args.root, [dict(start=args.start, pattern=args.pattern, interpreter=args.python)], cap_each=args.cap)
            print(json.dumps(dict(record=str(path.relative_to(Path(args.root).resolve())), exit=rc)))
            return rc
        plan = json.loads(args.plan.read_text())
        if not isinstance(plan, list) or not all(isinstance(e, dict) and "start" in e and "pattern" in e for e in plan):
            raise RecordError("plan must be a list of {start, pattern}")
        rc, path = run(args.root, plan, cap_each=args.cap_each, cap_total=args.cap_total)
        print(json.dumps(dict(record=str(path.relative_to(Path(args.root).resolve())), exit=rc)))
        return rc
    except (RecordError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
