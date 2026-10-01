"""Durable cooperative claims, not proof of native device exclusivity.

Callers hold a SQLite write transaction across campaign admission and claim
reservation. No timeout, PID disappearance or absent UI automatically releases
a claim. Native adapters must additionally own real device handles/leases.
"""
import json
import re
import time

from . import campaign_resources


def _transaction(store):
    if not store.db.in_transaction:
        raise ValueError('explicit admission transaction required')


def _identity(cid, token):
    if any(not isinstance(value, str) or re.fullmatch('[0-9a-f]{32}', value) is None
           for value in (cid, token)):
        raise ValueError('exact campaign and lease token required')


def conflicts(store, requested):
    """Passive observation only; reserve repeats this under the transaction."""
    return [dict(row) for row in store.db.execute(
        "SELECT * FROM physical_resource_claims WHERE state != 'RELEASED'")
        if campaign_resources.conflicts(frozenset(requested), frozenset((row['resource'],)))]


def reserve(store, cid, requested, token):
    _transaction(store)
    _identity(cid, token)
    if (not isinstance(requested, (list, tuple)) or not requested
            or len(set(requested)) != len(requested)
            or any(not campaign_resources.valid_resource(item) for item in requested)):
        raise ValueError('exact nonempty distinct resource list required')
    campaign = store.db.execute('SELECT preview,status FROM campaigns WHERE id=?', (cid,)).fetchone()
    if campaign is None or campaign['status'] not in ('PREPARING', 'QUEUED', 'RUNNING'):
        raise ValueError('claim requires an admitted active campaign')
    approved = json.loads(campaign['preview'])
    if approved.get('kind') != 'physical' or campaign_resources.resources(approved) != frozenset(requested):
        raise ValueError('resources differ from approved physical campaign')
    existing = [dict(row) for row in store.db.execute(
        'SELECT * FROM physical_resource_claims WHERE campaign_id=? OR token=?', (cid, token))]
    if existing:
        if (all(row['campaign_id'] == cid and row['token'] == token and row['state'] == 'RESERVED'
                for row in existing) and {row['resource'] for row in existing} == set(requested)):
            return
        raise ValueError('claim identity reused, interrupted or already completed; no replay')
    if campaign_resources.held_campaigns(store, frozenset(requested)) or conflicts(store, requested):
        raise ValueError('physical resource busy or unresolved; new launch required after release')
    store.db.executemany('INSERT INTO physical_resource_claims(resource,campaign_id,token,state,created) '
                        "VALUES(?,?,?,'RESERVED',?)",
                        [(resource, cid, token, time.time()) for resource in requested])


def quarantine(store, cid, token, reason):
    _transaction(store)
    _identity(cid, token)
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('explicit quarantine reason required')
    changed = store.db.execute("UPDATE physical_resource_claims SET state='UNKNOWN',evidence=? "
                              "WHERE campaign_id=? AND token=? AND state!='RELEASED'",
                              (json.dumps(dict(reason=reason)), cid, token))
    if not changed.rowcount and not store.db.execute(
            'SELECT 1 FROM physical_resource_claims WHERE campaign_id=? AND token=?', (cid, token)).fetchone():
        raise ValueError('no matching active claim to quarantine')
    # A final guard-cleanup failure may follow durably recorded native closure
    # and a released claim. Keep that proof intact but quarantine the campaign;
    # never resurrect a claim over a subsequent owner's unique reservation.
    store.db.execute("UPDATE campaigns SET hold=1,result='UNKNOWN' WHERE id=?", (cid,))


def release(store, cid, token, proof, *, verify_native_completion):
    """Release only after the trusted native adapter independently verifies proof.

    This is an internal service API, not a client-supplied verification callback.
    UNKNOWN claims require the separate manual recovery workflow. A tool result
    of PASS alone, a WSL shim exit or a deadline is never completion proof.
    """
    _transaction(store)
    _identity(cid, token)
    rows = [dict(row) for row in store.db.execute(
        'SELECT * FROM physical_resource_claims WHERE campaign_id=? AND token=?', (cid, token))]
    if not rows or any(row['state'] != 'RESERVED' for row in rows):
        raise ValueError('only current reserved claims can be completed; UNKNOWN is manual')
    if not isinstance(proof, dict) or not proof or not callable(verify_native_completion):
        raise ValueError('native completion evidence and verifier required')
    evidence = json.dumps(proof, sort_keys=True, allow_nan=False)
    if verify_native_completion(json.loads(evidence), rows) is not True:
        raise ValueError('native ownership remains unresolved')
    store.db.execute("UPDATE physical_resource_claims SET state='RELEASED',released=?,evidence=? "
                     "WHERE campaign_id=? AND token=? AND state='RESERVED'",
                     (time.time(), evidence, cid, token))
