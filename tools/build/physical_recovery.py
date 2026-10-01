"""Explicit release-only recovery of an already CLOSED physical reservation.

No finish permit, programmer, device open, process kill, adoption or replay is
available here. Native helpers must prove original CLOSED identity and OS exit.
Original campaign UNKNOWN and tool outcomes remain unchanged after release.
"""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time
import uuid

from . import campaign_store, fpga_program, physical_ownership, run_history


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _hash(value):
    return hashlib.sha256(_json(value).encode()).hexdigest()


def _state(store, cid):
    from .campaign_supervisor import alive
    row = store.db.execute('SELECT * FROM campaigns WHERE id=?', (cid,)).fetchone()
    if row is None:
        raise ValueError('unknown physical campaign')
    campaign = campaign_store.decode(row)
    approved = campaign['preview']
    if (approved.get('kind') != 'physical' or approved.get('campaign_id') != cid
            or approved.get('root') != campaign['root'] or campaign['status'] != 'INTERRUPTED'
            or campaign['hold'] != 1 or campaign['result'] != 'UNKNOWN'):
        raise ValueError('release-only recovery requires an interrupted held physical campaign')
    if alive(campaign['owner']):
        raise ValueError('supervisor still alive; recovery refused')
    executor = Path(campaign['root']) / 'workdir/campaigns' / cid / 'executor.json'
    run_history._no_symlinks(executor)
    if executor.exists():
        identity = json.loads(fpga_program._regular(executor, 65536))
        if alive(identity):
            raise ValueError('executor still alive; recovery refused')
    reservation = store.db.execute('SELECT * FROM physical_reservations WHERE campaign_id=?', (cid,)).fetchone()
    if reservation is None:
        raise ValueError('original native reservation missing; no inferred release')
    reservation = dict(reservation)
    reservation['descriptor'] = json.loads(reservation['descriptor'])
    token = reservation['token']
    if not isinstance(token, str) or re.fullmatch('[0-9a-f]{32}', token) is None:
        raise ValueError('invalid original reservation token')
    if reservation['descriptor'].get('record', {}).get('approval_id') != token:
        raise ValueError('native reservation and claim tokens differ')
    claims = [dict(item) for item in store.db.execute(
        'SELECT * FROM physical_resource_claims WHERE campaign_id=? ORDER BY resource,token', (cid,))]
    if (not claims or {item['resource'] for item in claims} != set(approved['resources'])
            or any(item['token'] != token or item['state'] not in ('RESERVED', 'UNKNOWN', 'RELEASED') for item in claims)):
        raise ValueError('claims do not match the exact original physical reservation')
    if any(item['campaign_id'] != cid or item['token'] != token
           for item in physical_ownership.conflicts(store, approved['resources'])):
        raise ValueError('another physical resource owner prevents recovery')
    return dict(campaign=campaign, reservation=reservation, claims=claims)


def _load(database, cid):
    with campaign_store.Store(Path(database), readonly=True) as store:
        return _state(store, cid)


def preview(database, cid, *, native=fpga_program):
    """Inspect exact existing proof only; no native device access or recovery.

    The default helper uses pinned native OS identity inspection. ``native`` is
    an internal Python test/service seam, never a caller-selected request field.
    Missing helpers or missing/live/mismatched closure evidence fail closed.
    """
    if not isinstance(cid, str) or re.fullmatch('[0-9a-f]{32}', cid) is None:
        raise ValueError('exact campaign identity required')
    state = _load(database, cid)
    inspect = getattr(native, 'recovery_preview', None)
    if not callable(inspect):
        raise ValueError('verified release-only native recovery helper unavailable')
    proof = inspect(state['campaign']['preview']['programmer_plan'], state['reservation']['descriptor'])
    if not isinstance(proof, dict) or not proof:
        raise ValueError('native CLOSED/exit recovery proof missing')
    result = dict(kind='physical-release-only', campaign_id=cid, root=state['campaign']['root'],
                  token=state['reservation']['token'], state_sha256=_hash(state), native_proof=proof,
                  effect='Remove only the original already-closed reservation guard; no device or tool operation.')
    return json.loads(_json(result | dict(id=_hash(result))))


@contextmanager
def _lock(root, cid):
    directory = Path(root) / 'workdir/physical-recovery'
    run_history._no_symlinks(directory)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (cid + '.lock')
    run_history._no_symlinks(path)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, 'a') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('recovery lock must be a regular file')
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError('physical recovery already active') from error
        yield directory


def release(database, approved_recovery, audit, *, native=fpga_program):
    """Apply one explicitly confirmed release-only preview with a human audit.

    Native release must freshly verify, invoke before_release(proof), then
    reverify the SAME guard/proof and remove that guard last. The callback records
    mandatory CLOSED/exit/audit evidence and releases only exact original claims.
    There are no mandatory database writes after successful guard removal.
    """
    fields = {'reviewer', 'process_inspection', 'resource_inspection', 'receipt_inspection'}
    if (not isinstance(audit, dict) or set(audit) != fields
            or any(not isinstance(value, str) or len(value.strip()) < 12 for value in audit.values())):
        raise ValueError('explicit reviewer, process, resource and receipt audit required')
    if not isinstance(approved_recovery, dict) or approved_recovery.get('kind') != 'physical-release-only':
        raise ValueError('explicit release-only preview confirmation required')
    cid = approved_recovery.get('campaign_id')
    fresh = preview(database, cid, native=native)
    if _json(fresh) != _json(approved_recovery):
        raise ValueError('physical recovery proof changed; inspect a new preview')
    helper = getattr(native, 'release_recovered', None)
    if not callable(helper):
        raise ValueError('verified release-only native guard remover unavailable')
    with _lock(fresh['root'], cid) as directory:
        if preview(database, cid, native=native) != fresh:
            raise ValueError('physical recovery changed before exclusive admission')
        state = _load(database, cid)
        approved = state['campaign']['preview']
        descriptor = state['reservation']['descriptor']
        output = directory / (cid + '-' + uuid.uuid4().hex)
        output.mkdir()
        metadata = dict(kind='physical', campaign=cid, resources=approved['resources'],
                        recovery=fresh, audit=audit, action='release-only',
                        pass_meaning='VERIFIED CLOSED/EXIT BEFORE GUARD RELEASE; not completed guard removal')
        with run_history.History(Path(database)) as history:
            rid = history.start('physical-closed-exit-verification', 'physical', approved.get('revision') or 'unknown', metadata=metadata)
            started = history.db.execute('SELECT started FROM runs WHERE id=?', (rid,)).fetchone()[0]
        record = dict(run_id=rid, entry='physical-closed-exit-verification', profile='physical', cache='unknown',
                      revision=approved.get('revision') or 'unknown', started=started, metadata=metadata)
        receipt = output / 'history.json'
        run_history._receipt(receipt, record | dict(result='RUNNING'))
        begin = time.monotonic()
        committed = False

        def before_release(proof):
            nonlocal committed
            if committed or proof != fresh['native_proof']:
                raise ValueError('native release supplied a different or repeated proof')
            elapsed = time.monotonic() - begin
            run_history._receipt(receipt, record | dict(result='PASS', returncode=0, duration=elapsed,
                                                        finished=run_history.timestamp(), native_proof=proof))
            with run_history.History(Path(database)) as history:
                history.finish(rid, 'PASS', elapsed, 0)
            with campaign_store.Store(Path(database)) as store, store.db:
                store.db.execute('BEGIN IMMEDIATE')
                if _hash(_state(store, cid)) != fresh['state_sha256']:
                    raise ValueError('physical recovery state changed before release')
                evidence = _json(dict(recovery_id=fresh['id'], native_proof=proof, audit=audit))
                store.db.execute("UPDATE physical_resource_claims SET state='RELEASED',released=?,evidence=? "
                                 "WHERE campaign_id=? AND token=? AND state IN ('RESERVED','UNKNOWN')",
                                 (time.time(), evidence, cid, fresh['token']))
                store.db.execute('INSERT INTO campaign_resolutions(campaign_id,resolved,audit) VALUES(?,?,?)',
                                 (cid, time.time(), evidence))
                store.db.execute('UPDATE campaigns SET hold=0 WHERE id=?', (cid,))
            committed = True

        try:
            helper(approved['programmer_plan'], descriptor, fresh['native_proof'], before_release=before_release)
            if not committed:
                raise ValueError('native helper omitted mandatory recovery recording')
        except Exception as error:
            # A failure after SQL release may coexist with a later owner's claim.
            # Quarantine the old campaign, never resurrect or alter another token.
            with campaign_store.Store(Path(database)) as store, store.db:
                reason = 'Manual guard release failed (verification PASS does not prove removal): ' + str(error)
                store.db.execute("UPDATE campaigns SET hold=1,result='UNKNOWN',recording_error="
                                 "CASE WHEN recording_error IS NULL THEN ? ELSE recording_error || char(10) || ? END "
                                 "WHERE id=?", (reason, reason, cid))
            run_history._receipt(output / 'failure.json', dict(recovery_id=fresh['id'], reason=str(error),
                                                              native_proof=fresh['native_proof'], hold=True))
            raise
        return dict(campaign_id=cid, recovery_id=fresh['id'], released=True,
                    original_result=state['campaign']['result'])
