#!/usr/bin/env python3
"""Plan, calibrate and run exclusive measured regression selections."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
import uuid

try:
    from . import inventory, regression, run_history, execution_identity, negative_oracle
except ImportError:
    import inventory
    import regression
    import run_history
    import execution_identity
    import negative_oracle

# Host-wide default for --jobs, so a shared host can bound every campaign.
JOBS_ENV = "N2A_REGRESS_JOBS"


def load(root, *, read_source=None, walk=None):
    discovered = inventory.discover(root, read_source=read_source, walk=walk)
    config_path = root / "cfg/regression.json"
    config = json.loads(read_source(config_path) if read_source else config_path.read_text())
    if config.get("schema_version") != 1 or set(config) != {"schema_version", "python_timeout_seconds", "aliases", "entries"}:
        raise ValueError("invalid regression configuration")
    by_id = {item["id"]: item for item in discovered["entries"]}
    for alias, target in config["aliases"].items():
        if alias == target or alias not in by_id or target not in by_id or target in config["aliases"]:
            raise ValueError("invalid or chained regression alias")
        if by_id[alias]["configuration_sha256"] != by_id[target]["configuration_sha256"]:
            raise ValueError(f"alias no longer has identical configuration: {alias}")
    if set(config["entries"]) - set(by_id):
        raise ValueError("regression overrides name absent entries")
    entries = []
    for item in discovered["entries"]:
        if item["id"] in config["aliases"]:
            continue
        override = config["entries"].get(item["id"], {})
        allowed = {"level", "timeout", "workers", "heavy", "dependencies", "measurement",
                   "failure_issue", "optimization_issue", "owner", "expected_fatal",
                   "argv", "inputs", "artifacts", "tools", "stage"}
        if set(override) - allowed:
            raise ValueError(f"unsupported override for {item['id']}")
        values = dict(id=item["id"], area=item["area"], level=None,
                      configuration_sha256=item['configuration_sha256'],
                      argv=tuple(item["argv"]),
                      timeout=item["timeout_seconds"] or config["python_timeout_seconds"])
        values.update(inputs=tuple(item.get('inputs', ())), artifacts=tuple(item.get('artifacts', ())))
        values['stage'] = item['stages'][0] if len(item['stages']) == 1 else None
        values['tools'] = item.get('tools', {})
        values.update(override)
        for field in ('argv', 'inputs', 'artifacts'):
            if field in override:
                if not isinstance(override[field], list):
                    raise ValueError(f'{item["id"]}: {field} override must be a list')
                values[field] = tuple(override[field])
        if (item['kind'] == 'cocotb' and type(values.get('workers', 2)) is int
                and values.get('workers', 2) < 2):
            raise ValueError(f"{item['id']}: cocotb adapter requires at least two compiler workers")
        if "dependencies" in values:
            values["dependencies"] = tuple(values["dependencies"])
        entries.append(regression.Entry(**values))
    regression.validate(entries)
    return entries, discovered, config["aliases"]


def effective_argv(entry, output, python):
    """One command expansion shared by launch preview and actual execution."""
    output = Path(output)
    argv = [str(output / 'artifacts') if arg == '{output}' else arg for arg in entry.argv]
    if entry.id.startswith('registry:'):
        argv[3:3] = ['--workdir', str(output / 'build')]
    if argv[0] == 'python3':
        argv[0] = python
    return argv


def execute(root: Path, campaign: Path, entry: regression.Entry, cancelled, *, deadline=None):
    """Each worker owns one process subtree; no timeout around the supervisor."""
    begin = time.monotonic()
    deadline = min(begin + entry.timeout, deadline) if deadline is not None else begin + entry.timeout
    out = campaign / hashlib.sha256(entry.id.encode()).hexdigest()[:20]
    out.mkdir(exist_ok=False)
    argv = effective_argv(entry, out, sys.executable)
    result = regression.Outcome("FAIL", 0, "not executed")
    def action():
        nonlocal result
        required = [argv[0]] + ([os.environ.get("VERILATOR", "verilator")] if entry.id.startswith("registry:") else [])
        required.extend(os.environ.get(name, default) for name, default in entry.tools.items())
        missing = [tool for tool in required if execution_identity.resolve_tool(root, tool) is None]
        missing.extend(path for path in entry.inputs if not execution_identity.input_available(root, path))
        if missing:
            result = regression.Outcome("SKIPPED", 0, "missing tools/inputs: " + ", ".join(missing))
            return 77
        if cancelled() or time.monotonic() >= deadline:
            status = 'CANCELLED' if cancelled() else 'TIMEOUT'
            result = regression.Outcome(status, time.monotonic() - begin, 'stopped before worker launch')
            return 130 if status == 'CANCELLED' else 124
        job = out / "job.json"
        job.write_text(json.dumps(dict(argv=argv, cwd=str(root), timeout=entry.timeout, deadline=deadline)))
        environment = os.environ.copy()
        environment.pop("N2A_RUN_CONTEXT", None)
        # The tool selected by preflight/provenance must also be the one the
        # adapter sees, including defaults when the caller has no override.
        environment.update({name: execution_identity.resolve_tool(root, os.environ.get(name, default))
                            for name, default in entry.tools.items()})
        # Fresh object directories alone do not prevent global compiler-cache hits.
        environment.update(execution_identity.COMPILER_CACHE_ENV)
        environment.update({"PYTHONDONTWRITEBYTECODE": "1", "OMP_NUM_THREADS": str(entry.workers),
                            "OPENBLAS_NUM_THREADS": str(entry.workers), "MAKEFLAGS": f"-j{entry.workers}"})
        if cancelled() or time.monotonic() >= deadline:
            status = 'CANCELLED' if cancelled() else 'TIMEOUT'
            result = regression.Outcome(status, time.monotonic() - begin, 'stopped before worker launch')
            return 130 if status == 'CANCELLED' else 124
        with (out / "worker.log").open("xb") as log:
            worker = subprocess.Popen([sys.executable, "-B", str(Path(__file__).with_name('process_worker.py')), str(job)],
                                      cwd=root, env=environment, stdout=log, stderr=subprocess.STDOUT,
                                      stdin=subprocess.DEVNULL, start_new_session=True)
            signalled = False
            while worker.poll() is None:
                if cancelled() and not signalled:
                    worker.send_signal(signal.SIGTERM)
                    signalled = True
                time.sleep(0.02)
            result_path = out / "result.json"
            try:
                if result_path.is_symlink() or result_path.stat().st_size > 1024*1024:
                    raise ValueError('invalid worker evidence file')
                evidence = json.loads(result_path.read_text())
                if (not isinstance(evidence, dict)
                        or 'returncode' not in evidence
                        or evidence.get('result') not in {'PASS', 'FAIL', 'TIMEOUT', 'CANCELLED'}
                        or not regression.finite(evidence.get('elapsed'))
                        or not isinstance(evidence.get('leftover_owned'), dict)
                        or type(evidence.get('owned_recorded')) is not int
                        or evidence['owned_recorded'] < 0
                        or type(evidence.get('cancelled')) is not bool
                        or type(evidence.get('unexpected_descendants')) is not bool
                        or (evidence.get('returncode') is not None and type(evidence['returncode']) is not int)
                        or (evidence['result'] == 'PASS' and (evidence['returncode'] != 0 or worker.returncode != 0))):
                    raise ValueError('invalid worker evidence schema')
            except (OSError, ValueError, TypeError, KeyError):
                result = regression.Outcome("CANCELLED" if signalled else "FAIL", time.monotonic()-begin,
                                            "worker did not produce valid terminal evidence; inspect worker.log",
                                            {"leftover_owned": {"unverified_worker": worker.pid}})
            else:
                status = evidence["result"]
                detail = ""
                if evidence['returncode'] == 75:
                    status, detail = 'INCOMPLETE', 'nested adapter recording failure; repair and recover before rerun'
                    evidence['recording_failed'] = True
                if entry.expected_fatal and status == 'FAIL':
                    try:
                        with run_history.History(run_history.database_path(root), readonly=True) as db:
                            matches = [run for run in db.db.execute('SELECT * FROM runs WHERE entry=?', (entry.id,))
                                       if json.loads(run['metadata']).get('workdir') == str(out / 'build')]
                            stages = list(db.db.execute('SELECT name,result FROM steps WHERE run_id=? ORDER BY ordinal',
                                                       (matches[0]['id'],))) if len(matches) == 1 else []
                        target = entry.id.split(':')[1]
                        test_log = out / 'build/cocotb' / target / 'test.log'
                        text = (test_log if test_log.exists() else out / 'tool.log').read_text(errors='replace')
                        accepted = negative_oracle.accepts(text, entry.expected_fatal,
                            builder_failed=(len(matches) == 1 and matches[0]['result'] == 'FAIL'
                                            and matches[0]['finished'] is not None
                                            and matches[0]['returncode'] == evidence['returncode']),
                            supervision_ok=(evidence.get('monitor_error', 'missing') is None
                                            and not evidence['cancelled'] and not evidence['unexpected_descendants']),
                            compile_passed=len(stages) == 2 and tuple(stages[0]) == ('compile', 'PASS'),
                            test_failed=len(stages) == 2 and tuple(stages[1]) == ('test', 'FAIL'),
                            returncode=evidence['returncode'], leftovers=bool(evidence['leftover_owned']))
                        evidence['expected_fatal_matched'] = accepted
                        if accepted:
                            status, detail = 'PASS', 'expected RTL fatal witnessed; raw builder failure retained'
                    except (OSError, ValueError, run_history.sqlite3.Error) as error:
                        status, detail = 'INCOMPLETE', f'expected-fatal evidence unavailable: {type(error).__name__}'
                if status == "PASS" and entry.id.startswith("python:"):
                    # unittest rc0 may mean no tests or all skipped. Require
                    # positive execution evidence instead of trusting rc alone.
                    import re
                    output = (out / "tool.log").read_text(errors="replace")
                    summaries = re.findall(r"^Ran (\d+) tests? in .+$", output, re.MULTILINE)
                    if len(summaries) != 1 or int(summaries[0]) < 1 or re.search(r"^OK \(skipped=", output, re.MULTILINE):
                        status, detail = "SKIPPED", "unittest has zero/ambiguous/skipped coverage"
                if status == 'PASS' and entry.artifacts:
                    try:
                        artifacts = {}
                        for name in entry.artifacts:
                            path = out / 'artifacts' / name
                            if (any(part.is_symlink() for part in (path, *path.parents))
                                    or not path.is_file() or path.stat().st_size == 0):
                                raise ValueError(f'missing/empty/linked artifact: {name}')
                            artifacts[name] = dict(size=path.stat().st_size,
                                                   sha256=execution_identity.digest(path))
                        evidence['artifacts'] = artifacts
                    except (OSError, ValueError) as error:
                        status, detail = 'FAIL', str(error)
                result = regression.Outcome(status, time.monotonic()-begin, detail, evidence)
        return {"PASS": 0, "TIMEOUT": 124, "CANCELLED": 130, "SKIPPED": 77}.get(result.result, 1)
    try:
        identity = execution_identity.snapshot(root, entry, effective_argv=argv)
        metadata = {"argv": argv, "workers": entry.workers, "heavy": entry.heavy,
                    "area": entry.area, "level": entry.level, "output": str(out),
                    "execution_identity": identity}
        def observed_action():
            nonlocal result
            code = (run_history.call_step(entry.stage, action, classify=lambda _: result.result)
                    if entry.stage else action())
            try:
                after = execution_identity.snapshot(root, entry, effective_argv=argv)
                stability = dict(before=identity['snapshot_sha256'], after=after['snapshot_sha256'],
                                 unchanged=identity['snapshot_sha256'] == after['snapshot_sha256'],
                                 clean_before=identity['clean_checkout'], clean_after=after['clean_checkout'])
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                stability = dict(unchanged=False, error=type(error).__name__)
            elapsed = time.monotonic() - begin
            metadata['post_run_identity_check'] = stability
            metadata['preparation_inclusive_seconds'] = elapsed
            result = regression.Outcome(result.result, elapsed, result.detail,
                                        result.metrics | {'identity_stability': stability})
            return code
        run_history.record_action(root, "regression:" + entry.id,
                                  metadata, observed_action, classify=lambda _: result.result)
    except run_history.RecordingError as error:
        return regression.Outcome("RECORDING_ERROR", time.monotonic()-begin, str(error),
                                  result.metrics | {'actual_result': result.result})
    if result.metrics.get('recording_failed'):
        return regression.Outcome('RECORDING_ERROR', result.elapsed, result.detail, result.metrics)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "plan", "run", "calibrate"))
    parser.add_argument("--area", action="append", choices=inventory.AREAS)
    parser.add_argument("--level", action="append", choices=(*regression.LEVELS, "all-tests"))
    parser.add_argument("--entry", action="append",
                        help="exact candidate identity (repeatable); required for bounded calibration. "
                             "With plan/run it selects exactly these entries, and with --level/--area "
                             "every named entry must lie in that selection")
    parser.add_argument("--jobs", type=int,
                        help=f"concurrent entries for plan/run/calibrate, 1..{regression.MAX_ADAPTERS} "
                             f"(default ${JOBS_ENV} or {regression.MAX_ADAPTERS})")
    args = parser.parse_args(argv)
    if args.jobs is not None and args.action == "list":
        parser.error("--jobs applies to plan, run and calibrate, not list")
    jobs = args.jobs
    if jobs is None and args.action != "list":
        try:
            jobs = int(os.environ.get(JOBS_ENV, regression.MAX_ADAPTERS))
        except ValueError:
            parser.error(f"{JOBS_ENV} must be an integer")
    if jobs is not None and not 1 <= jobs <= regression.MAX_ADAPTERS:
        parser.error(f"--jobs/{JOBS_ENV} must be in 1..{regression.MAX_ADAPTERS}, got {jobs}")
    root = Path(__file__).resolve().parents[2]
    entries, discovered, aliases = load(root)
    if args.action == "list":
        listed = [e for e in entries if not args.area or e.area in args.area]
        if args.level:
            levels = set(regression.LEVELS) if 'all-tests' in args.level else set(args.level)
            listed = [e for e in listed if e.level in levels]
        if args.entry:
            if set(args.entry) - {e.id for e in entries}:
                parser.error('unknown entry (an alias must use its canonical identity)')
            listed = [e for e in listed if e.id in args.entry]
        print(json.dumps(dict(entries=[asdict(e) for e in listed], aliases=aliases,
                              complete=discovered["complete"], notes=discovered["notes"]), indent=2))
        return 0
    if args.action == "calibrate":
        if not args.entry or args.level:
            parser.error("calibration needs explicit --entry identities, without level publication")
        selected = [e for e in entries if e.id in args.entry]
        if set(args.entry) != {e.id for e in selected}:
            parser.error("unknown entry (an alias must use its canonical identity)")
    elif args.entry:
        # Exact entries never fall back to a whole campaign: each must exist
        # and lie inside any --level/--area selection given with it.
        by_id = {e.id: e for e in entries}
        if set(args.entry) - set(by_id):
            parser.error("unknown entry (an alias must use its canonical identity)")
        named = [by_id[key] for key in dict.fromkeys(args.entry)]
        if any(e.physical for e in named):
            parser.error("physical entries require a separate authorized runner")
        levels = set(regression.LEVELS) if "all-tests" in (args.level or ()) else set(args.level or ())
        outside = [e.id for e in named
                   if (args.area and e.area not in args.area) or (levels and e.level not in levels)]
        if outside:
            parser.error("entry not in the selected --level/--area: " + ", ".join(outside))
        selected = named
    else:
        levels = set(args.level or ())
        if not levels:
            parser.error("select --level; no expensive default campaign")
        if "all-tests" in levels:
            levels = set(regression.LEVELS)
        selected = regression.select(entries, set(args.area or inventory.AREAS), levels)
    print(json.dumps(dict(entries=[e.id for e in selected], jobs=jobs, cost=regression.cost(selected)), indent=2),
          flush=True)
    if args.action == "plan":
        return 0
    campaign = root / "workdir/regression" / uuid.uuid4().hex
    campaign.mkdir(parents=True, exist_ok=False)
    cancelled = threading.Event()
    old = {sig: signal.signal(sig, lambda *_: cancelled.set()) for sig in (signal.SIGINT, signal.SIGTERM)}
    report = None
    def run_campaign():
        nonlocal report
        report = regression.run(selected, lambda entry, cancellation: execute(root, campaign, entry, cancellation),
                                cancelled=cancelled.is_set, adapters=jobs)
        return report['returncode']
    try:
        if args.action == 'run':
            groups = sorted({(e.area, e.level) for e in selected}, key=str)  # level None for pending entries
            metadata = dict(schema_version=1, campaign=campaign.name,
                            groups=[dict(area=a, level=l) for a, l in groups],
                            membership_sha256=regression.membership_digest(selected, jobs), jobs=jobs,
                            members=sorted(e.id for e in selected),
                            timing_scope='whole campaign including scheduling and recording setup')
            run_history.record_action(root, 'regression-campaign', metadata, run_campaign,
                                      classify=lambda _: 'PASS' if report['returncode'] == 0 else 'INCOMPLETE')
        else:
            run_campaign()
    except run_history.RecordingError as error:
        print(f'regression campaign recording: {error}', file=sys.stderr)
        return 75
    finally:
        for sig, handler in old.items():
            signal.signal(sig, handler)
    report["outcomes"] = {key: asdict(value) for key, value in report["outcomes"].items()}
    (campaign / "summary.json").write_text(json.dumps(report, indent=2))
    print(f"Results: {campaign / 'summary.json'}", flush=True)
    return report["returncode"]


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, OSError) as error:
        print(f"regression: {error}", file=sys.stderr)
        raise SystemExit(2)
