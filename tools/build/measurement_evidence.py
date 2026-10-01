"""Verify retained run evidence before a separate reviewed qualification audit.

This module is read-only: it cannot run tools, publish membership, or relabel the
database's original unknown profile/cache as qualified.
"""
import hashlib
import json
from pathlib import Path
import argparse
import sqlite3
import sys

from .regression import finite, recipe_digest
from .run_history import History, database_path


def verify(entry, receipt, row, outcome):
    """Return a pending candidate only when the independent records agree."""
    def require(condition, reason):
        if not condition:
            raise ValueError(reason)

    require(row is not None, 'recorded run absent')
    for key in ('entry', 'profile', 'cache', 'revision', 'started', 'finished',
                'duration', 'result', 'returncode'):
        require(key in receipt and receipt[key] == row[key], f'database/receipt mismatch: {key}')
    require(receipt.get('run_id') == row['id'], 'run identity mismatch')
    require(receipt['entry'] == 'regression:' + entry.id, 'entry mismatch')
    require(receipt['result'] in ('PASS', 'FAIL'), 'incomplete run cannot qualify')
    require(receipt['returncode'] == (0 if receipt['result'] == 'PASS' else 1), 'unexpected terminal code')
    require(bool(receipt['finished']) and finite(receipt['duration']), 'missing terminal timing')
    metadata = receipt['metadata']
    original = json.loads(row['metadata'])
    require(all(key in metadata and metadata[key] == value for key, value in original.items()),
            'initial metadata changed')
    identity = metadata['execution_identity']
    identity_body = {k: v for k, v in identity.items() if k != 'snapshot_sha256'}
    encoded = json.dumps(identity_body, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    require(hashlib.sha256(encoded).hexdigest() == identity.get('snapshot_sha256'), 'identity digest mismatch')
    require(identity.get('revision') == receipt['revision'], 'revision mismatch')
    require(identity.get('entry') == entry.id, 'snapshot entry mismatch')
    require(identity.get('recipe_sha256') == recipe_digest(entry), 'recipe mismatch or missing old recipe')
    require(identity.get('clean_checkout') is True, 'dirty source snapshot')
    stability = metadata['post_run_identity_check']
    require(all(stability.get(key) is True for key in ('unchanged', 'clean_before', 'clean_after')),
            'source/tool stability unproven')
    require(stability.get('before') == stability.get('after') == identity['snapshot_sha256'],
            'stability identity mismatch')
    elapsed = metadata['preparation_inclusive_seconds']
    require(finite(elapsed) and outcome.get('elapsed') == elapsed, 'campaign timing mismatch')
    require(outcome.get('result') == receipt['result'], 'campaign result mismatch')
    metrics = outcome['metrics']
    require(metrics.get('identity_stability') == stability, 'campaign stability mismatch')
    require('monitor_error' in metrics and metrics.get('leftover_owned') == {} and metrics['monitor_error'] is None
            and metrics.get('cancelled') is False and metrics.get('unexpected_descendants') is False
            and not metrics.get('recording_failed'), 'cleanup/recording incomplete')
    require(type(metrics.get('returncode')) is int and finite(metrics.get('elapsed'))
            and type(metrics.get('owned_recorded')) is int and metrics['owned_recorded'] >= 0,
            'missing/invalid worker terminal fields')
    raw_pass = metrics.get('result') == 'PASS' and metrics['returncode'] == 0
    raw_fail = metrics.get('result') == 'FAIL' and metrics['returncode'] not in (0, 75)
    if receipt['result'] == 'PASS':
        accepted = (raw_fail and metrics['returncode'] not in (124, 130)
                    and metrics.get('expected_fatal_matched') is True
                    if entry.expected_fatal else raw_pass)
    else:
        # The adapter can reject artifacts after a successful child process.
        accepted = raw_fail or (raw_pass and isinstance(outcome.get('detail'), str)
                                and bool(outcome['detail'].strip()))
    require(accepted, 'worker/oracle result mismatch')
    return dict(entry=entry.id, run_id=receipt['run_id'], result=receipt['result'],
                elapsed=elapsed, recipe_sha256=recipe_digest(entry),
                profile=receipt['profile'], cache=receipt['cache'],
                revision=receipt['revision'], identity_sha256=identity['snapshot_sha256'],
                qualification='pending adapter/source/input/tool/resource audit')


def read_candidate(entry, database, receipt_path, summary_path):
    """Read explicitly supplied evidence, never discover or repair a database."""
    def read(path):
        path = Path(path)
        if (any(p.is_symlink() for p in (path, *path.parents))
                or not path.is_file() or path.stat().st_size > 16 * 1024 * 1024):
            raise ValueError('evidence must be regular, unlinked and at most 16 MiB')
        raw = path.read_bytes()
        return json.loads(raw), hashlib.sha256(raw).hexdigest()

    receipt, receipt_hash = read(receipt_path)
    summary, summary_hash = read(summary_path)
    with History(Path(database), readonly=True) as store:
        row = store.db.execute('SELECT * FROM runs WHERE id=?', (receipt['run_id'],)).fetchone()
        candidate = verify(entry, receipt, row, summary['outcomes'][entry.id])
    return candidate | {'receipt_sha256': receipt_hash, 'campaign_sha256': summary_hash}


def main(argv=None):
    from .regress import load
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--entry', required=True)
    parser.add_argument('--receipt', type=Path, required=True)
    parser.add_argument('--summary', type=Path, required=True)
    parser.add_argument('--database', type=Path)
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[2]
    try:
        entries, _, _ = load(root)
        matches = [entry for entry in entries if entry.id == args.entry]
        if len(matches) != 1:
            raise ValueError('unknown or ambiguous entry')
        candidate = read_candidate(matches[0], database_path(root, args.database),
                                   args.receipt, args.summary)
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
        print(f'evidence rejected: {error}', file=sys.stderr)
        return 1
    print(json.dumps(candidate, sort_keys=True, indent=2, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
