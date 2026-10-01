"""Read-only, bounded completed-run projection; never executes recorded commands."""
from datetime import datetime, timedelta, timezone
import importlib.util
import json
import math
from pathlib import Path
import sqlite3
import subprocess
import time


def history_api():
    source = Path(__file__).resolve().parents[1] / 'build/run_history.py'
    spec = importlib.util.spec_from_file_location('dashboard_run_history', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def attach(root, rows, *, database=None, now=None):
    """Use local history for matching rows, with curated history kept separately.

    Only recorded entry identities match; aliases never inherit another target's
    evidence. The read snapshot has a 2-second SQL budget and 20,000-row bound.
    """
    api = history_api()
    try:
        path = Path(database) if database is not None else api.database_path(root)
        if not path.exists():
            return ['Local run database absent; showing curated historical observations.']
        cutoff = api.timestamp((now or datetime.now(timezone.utc)) - timedelta(days=90))
        deadline = time.monotonic() + 2
        with api.History(path, readonly=True) as store:
            store.db.execute('PRAGMA busy_timeout=2000')
            store.db.set_progress_handler(lambda: int(time.monotonic() >= deadline), 1000)
            qualified = store.db.execute('PRAGMA user_version').fetchone()[0] >= 2
            qualification_columns = ('q.profile AS qualified_profile,q.cache AS qualified_cache,'
                                     'q.duration AS qualified_duration,q.evidence_sha256 AS qualification_digest'
                                     if qualified else
                                     'NULL AS qualified_profile,NULL AS qualified_cache,'
                                     'NULL AS qualified_duration,NULL AS qualification_digest')
            records = store.db.execute(
                'SELECT r.id,r.entry,r.profile,r.cache,r.revision,r.started,r.finished,r.duration,r.result,r.returncode,'
                + qualification_columns + ' FROM runs r '
                + ('LEFT JOIN qualifications q ON q.run_id=r.id ' if qualified else '')
                + 'WHERE r.finished>=? ORDER BY r.finished DESC,r.id DESC LIMIT 20001',
                (cutoff,)).fetchall()
            steps = store.db.execute(
                'SELECT steps.* FROM steps JOIN runs ON runs.id=steps.run_id '
                'WHERE runs.finished>=? ORDER BY steps.run_id,steps.ordinal LIMIT 100001',
                (cutoff,)).fetchall()
            campaigns = store.db.execute(
                "SELECT result,duration,revision,finished,substr(metadata,1,65537) AS metadata "
                "FROM runs WHERE entry='regression-campaign' AND finished>=? "
                "ORDER BY finished DESC,id DESC LIMIT 1001", (cutoff,)).fetchall()
        if len(records) > 20000 or len(steps) > 100000:
            return ['Local run history exceeds snapshot bound; no partial statistics shown.']
        stages = {}
        for step in steps:
            value = step['duration']
            if (step['result'] not in api.TERMINAL or (value is not None and
                    (not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0))):
                raise ValueError('invalid recorded step')
            stages.setdefault(step['run_id'], []).append(dict(name=step['name'], result=step['result'],
                                                              duration=value, returncode=step['returncode']))
        by_id = {r['id']: r for r in rows}
        grouped = {}
        for record in reversed(records):
            key = record['entry']
            orchestrated = key.startswith('regression:')
            if orchestrated:
                key = key.removeprefix('regression:')
            if key not in by_id:
                continue
            value = record['duration']
            if (record['result'] not in api.TERMINAL or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0):
                raise ValueError('invalid recorded result/duration')
            annotated = record['qualified_profile'] is not None
            if annotated:
                value = record['qualified_duration']
                if (not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0
                        or not record['qualified_profile'].strip() or record['qualified_profile'] == 'unknown'
                        or record['qualified_cache'] != 'clean' or record['result'] not in ('PASS', 'FAIL')):
                    raise ValueError('invalid qualification annotation')
            grouped.setdefault(key, []).append(dict(
                run_id=record['id'], result=record['result'], total_s=value, source='sqlite',
                build_s=None, execution_s=None, revision=record['revision'],
                cache=record['qualified_cache'] if annotated else record['cache'],
                tool_profile=record['qualified_profile'] if annotated else record['profile'],
                qualification='reviewed annotation' if annotated else 'original observation',
                qualification_digest=record['qualification_digest'],
                original_observation=dict(duration=record['duration'], profile=record['profile'], cache=record['cache']),
                timing_scope=('preparation-inclusive orchestration' if annotated and orchestrated else
                              'orchestration' if orchestrated else 'direct tool'),
                steps=stages.get(record['id'], []),
                recorded_at=record['finished'], observed_at=record['started'],
                scope=('Regression orchestration wall time' if orchestrated else 'Direct tool wall time')
                      + ('; reviewed qualification; original observation retained' if annotated else '')
                      + '; local last 90 days; raw logs may be unavailable.',
                evidence='machine-local SQLite run identity', returncode=record['returncode']))
        for key, history in grouped.items():
            row = by_id[key]
            row['curated_observations'] = row['observations']
            row['observations'] = history
            row['history_source'] = 'local SQLite / 90 days'
        if len(campaigns) <= 1000:
            attach_budgets(rows, campaigns)
        return [f'Local completed-run history: {len(grouped)} matching gates; 90-day window; '
                'latest means run completion, comparable profiles only.']
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError):
        return ['Local run database unavailable/invalid; showing curated historical observations.']


def attach_budgets(rows, campaigns):
    """Only one complete area/level campaign can establish that group's cost."""
    from durations import duration
    budgets = {'level0': 30, 'level1': 600, 'level2': 1800}
    latest = {}
    for record in campaigns:  # newest first
        if len(record['metadata']) > 65536:
            continue
        try:
            metadata = json.loads(record['metadata'])
        except (ValueError, TypeError):
            continue
        if not isinstance(metadata, dict) or metadata.get('schema_version') != 1:
            continue
        groups = metadata.get('groups')
        if not isinstance(groups, list) or len(groups) != 1 or not isinstance(groups[0], dict):
            continue  # Mixed campaigns do not prove isolated whole-level timing.
        area, level = groups[0].get('area'), groups[0].get('level')
        digest = metadata.get('membership_sha256')
        elapsed = record['duration']
        if (not all(isinstance(x, str) for x in (area, level, digest))
                or isinstance(elapsed, bool) or not isinstance(elapsed, (int, float))
                or not math.isfinite(elapsed) or elapsed < 0):
            continue
        latest.setdefault((area, level, digest), record)
    for row in rows:
        if row.get('regression_alias'):
            continue
        record = latest.get((row.get('area'), row.get('level'), row.get('regression_membership_sha256')))
        if record is None:
            continue
        bound = budgets.get(row['level'])
        elapsed = record['duration']
        budget = 'no whole-level ceiling' if bound is None else ('OVER BUDGET' if elapsed > bound else 'within budget')
        if record['result'] != 'PASS':
            budget = 'incomplete/failed; budget not established'
        row['budget_status'] = f"{record['result']} · {duration(elapsed)} · {budget} · historical"
        row['budget_observation'] = dict(revision=record['revision'], finished=record['finished'],
                                         duration=elapsed, result=record['result'])
