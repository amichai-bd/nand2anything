"""Compatibility Python campaigns through the mandatory regression recorder."""
from dataclasses import asdict, replace
import json
from pathlib import Path
import signal
import sys
import threading
import time
import uuid

from . import regression, regress


def run(root, plan, *, cap_each, cap_total=None):
    root = Path(root).resolve()
    if (not regression.finite(cap_each) or cap_each <= 0 or
            (cap_total is not None and (not regression.finite(cap_total) or cap_total <= 0))):
        raise ValueError('finite positive campaign bounds required')
    if not isinstance(plan, list) or not plan:
        raise ValueError('nonempty module plan required')
    entries = []
    for item in plan:
        if not isinstance(item, dict) or not {'start', 'pattern'} <= set(item) or set(item) - {'start', 'pattern', 'interpreter'}:
            raise ValueError('expected start/pattern/interpreter module plan')
        start, pattern = item['start'], item['pattern']
        if (not isinstance(start, str) or not isinstance(pattern, str)
                or not pattern.endswith('.py') or any(c in pattern for c in '/\\*?[]')
                or Path(start).is_absolute() or any(p in ('', '.', '..') for p in start.split('/'))):
            raise ValueError('exact repository-relative module required')
        source = f'{start}/{pattern}'
        entry = regression.Entry('python:' + source, regress.inventory.area_for(source), None,
            (item.get('interpreter') or sys.executable, '-B', '-m', 'unittest', 'discover', '-s', start, '-p', pattern),
            cap_each, inputs=(source,), stage='test')
        entries.append(entry)
    regression.validate(entries)
    directory = root / 'workdir/regression' / uuid.uuid4().hex
    directory.mkdir(parents=True, exist_ok=False)
    cancelled = threading.Event()
    previous = {sig: signal.signal(sig, lambda *_: cancelled.set()) for sig in (signal.SIGINT, signal.SIGTERM)}
    started = time.monotonic()
    outcomes = {}
    try:
        for entry in entries:
            remaining = cap_each if cap_total is None else min(cap_each, cap_total - (time.monotonic() - started))
            if cancelled.is_set() or remaining <= 0:
                break
            outcome = regress.execute(root, directory, replace(entry, timeout=remaining), cancelled.is_set,
                                      deadline=None if cap_total is None else started + cap_total)
            outcomes[entry.id] = asdict(outcome)
            if outcome.result != 'PASS':
                break
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    statuses = [v['result'] for v in outcomes.values()]
    code = (0 if len(outcomes) == len(entries) and all(s == 'PASS' for s in statuses) else
            75 if 'RECORDING_ERROR' in statuses else 124 if 'TIMEOUT' in statuses else
            130 if cancelled.is_set() else 1)
    summary = directory / 'summary.json'
    summary.write_text(json.dumps(dict(outcomes=outcomes, returncode=code,
                                      not_started=[e.id for e in entries if e.id not in outcomes]), indent=2))
    return code, summary
