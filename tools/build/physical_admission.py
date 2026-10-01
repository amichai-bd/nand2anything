"""Launch-confirmed physical acquisition before queue admission; never dispatch.

The mandatory injected service is trusted server code, not a request recipe.
PREPARING, uncertain acquisition and recording failures are manual recovery
states. Repeating an HTTP/UI request never reacquires native ownership.
"""
import json
from pathlib import Path
import re
import time
import uuid

from . import campaign_resources, campaign_store, physical_actions, physical_ownership, run_history
from .physical_executor import BusyError, _Stages


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def _alive(identity):
    from .campaign_supervisor import alive
    try:
        return alive(identity)
    except (KeyError, TypeError, ValueError):
        return False


def observe_preparing(database, cid=None):
    """Durably quarantine dead acquisition owners; no device probe or replay.

    Call before passive campaign-list/detail reads. Legacy missing owner identity
    is uncertainty, never evidence that acquisition had no native effects.
    """
    database = Path(database)
    if not database.exists():
        return []
    interrupted = []
    with campaign_store.Store(database) as store, store.db:
        store.db.execute('BEGIN IMMEDIATE')
        rows = store.db.execute("SELECT * FROM campaigns WHERE status='PREPARING'" +
            (' AND id=?' if cid is not None else ''), (cid,) if cid is not None else ()).fetchall()
        for row in rows:
            if json.loads(row['preview']).get('kind') != 'physical':
                continue
            try:
                identity = json.loads(row['owner']) if row['owner'] else None
            except (TypeError, ValueError):
                identity = None
            if _alive(identity):
                continue
            reason = 'physical acquisition owner lost; native ownership requires manual inspection'
            tokens = store.db.execute('SELECT DISTINCT token FROM physical_resource_claims WHERE campaign_id=?',
                                      (row['id'],)).fetchall()
            for token in tokens:
                physical_ownership.quarantine(store, row['id'], token[0], reason)
            store.db.execute("UPDATE campaigns SET status='INTERRUPTED',result='UNKNOWN',hold=1,finished=?,report=? "
                             "WHERE id=? AND status='PREPARING'",
                             (time.time(), _json(dict(reason=reason, actual_acquisition='UNKNOWN')), row['id']))
            interrupted.append(row['id'])
    return interrupted


def _existing(store, approved, request_id):
    rows = store.db.execute('SELECT * FROM campaigns WHERE request_id=? OR id=?',
                            (request_id, approved['campaign_id'])).fetchall()
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError('physical request and campaign identities belong to different launches')
    row = rows[0]
    if (row['request_id'] != request_id or row['id'] != approved['campaign_id']
            or _json(json.loads(row['preview'])) != _json(approved)):
        raise ValueError('physical request identity reused for a different approved plan')
    if (row['hold'] or row['result'] == 'UNKNOWN'
            or row['status'] not in ('QUEUED', 'RUNNING', 'COMPLETED', 'CANCELLED', 'REJECTED', 'FAILED')):
        raise ValueError('physical launch is preparing or unresolved; no automatic retry')
    return row['id']


def read_reservation(database, cid):
    """Read retained native descriptor and token without probing or opening devices."""
    with campaign_store.Store(Path(database), readonly=True) as store:
        row = store.db.execute('SELECT token,descriptor FROM physical_reservations WHERE campaign_id=?', (cid,)).fetchone()
    if row is None:
        raise ValueError('physical campaign has no recorded native reservation')
    return dict(token=row['token'], descriptor=json.loads(row['descriptor']))


def submit(approved, request_id, *, service_factory):
    """Return admitted/existing campaign ID; native acquisition errors are raised.

    ``service_factory(database, fresh_approved, token)`` supplies ``acquire(event)``
    returning a nonempty JSON descriptor and passive ``validate(descriptor)``
    returning exactly True. Only trusted BusyError proves no native effects or
    independently verified cleanup. Other exceptions retain UNKNOWN claims.
    The caller starts a dispatcher only after verifying this campaign is QUEUED.
    """
    if not callable(service_factory) or not isinstance(approved, dict) or approved.get('kind') != 'physical':
        raise ValueError('registered physical service and approved plan required')
    cid = approved.get('campaign_id')
    if not isinstance(cid, str) or re.fullmatch('[0-9a-f]{32}', cid) is None:
        raise ValueError('invalid physical campaign identity')
    if not isinstance(request_id, str) or not request_id.strip() or len(request_id) > 128:
        raise ValueError('stable physical request identity required')
    _json(approved)
    database = run_history.database_path(Path(approved['root']))
    observe_preparing(database, cid)
    # Existing native output may intentionally make a new preview impossible.
    # Observe idempotency before re-reading files; never invoke the service here.
    with campaign_store.Store(database) as store:
        existing = _existing(store, approved, request_id)
        if existing:
            return existing
    actions = approved.get('physical_plan', {}).get('actions', [])
    if len(actions) != 1:
        raise ValueError('one registered physical action is required for launch')
    fresh = physical_actions.preview(approved['root'], actions[0]['id'], approved['binding_path'], campaign_id=cid)
    if fresh.get('id') != approved.get('id') or _json(fresh) != _json(approved):
        raise ValueError('physical preview changed; review and confirm a fresh launch')
    if fresh.get('available') is not True or any(job.get('missing_prerequisites') for job in fresh['jobs']):
        raise ValueError(fresh.get('reason') or 'physical action prerequisites unavailable')
    token = uuid.uuid4().hex
    from .campaign_supervisor import owner
    acquisition_owner = owner() | dict(acquisition_token=token)
    owner_json = _json(acquisition_owner)
    rejection = None
    admission_started = time.monotonic()
    with campaign_store.Store(database) as store, store.db:
        store.db.execute('BEGIN IMMEDIATE')
        existing = _existing(store, fresh, request_id)
        if existing:
            return existing
        conflicts = physical_ownership.conflicts(store, fresh['resources'])
        held = campaign_resources.held_campaigns(store, frozenset(fresh['resources']))
        if conflicts or held:
            rejection = 'physical resource busy or unresolved; new launch required after release'
            metadata = dict(kind='physical', campaign=cid, resources=fresh['resources'],
                            approval=fresh, reason=rejection, actual_acquisition='NOT_STARTED',
                            conflicting_campaigns=sorted({item['campaign_id'] for item in conflicts} | set(held)))
            stamp = run_history.timestamp()
            store.db.execute('INSERT INTO campaigns(id,request_id,root,status,created,finished,preview,result,report) VALUES(?,?,?,?,?,?,?,?,?)',
                             (cid, request_id, fresh['root'], 'REJECTED', time.time(), time.time(), _json(fresh), 'INCOMPLETE', _json(metadata)))
            store.db.executemany('INSERT INTO campaign_jobs(campaign_id,id,status,finished) VALUES(?,?,?,?)',
                                 [(cid, job['id'], 'SKIPPED', time.time()) for job in fresh['jobs']])
            # One transaction records both rejection and mandatory history. No
            # native factory is called, and recording failure rolls it all back.
            store.db.execute('INSERT INTO runs(id,entry,profile,cache,revision,started,finished,duration,result,returncode,metadata) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
                (uuid.uuid4().hex, 'physical-launch-rejected', 'physical', 'unknown', fresh.get('revision') or 'unknown',
                 stamp, stamp, time.monotonic() - admission_started, 'FAIL', 75, _json(metadata)))
        else:
            store.db.execute('INSERT INTO campaigns(id,request_id,root,status,created,preview,owner) VALUES(?,?,?,?,?,?,?)',
                             (cid, request_id, fresh['root'], 'PREPARING', time.time(), _json(fresh), owner_json))
            store.db.executemany('INSERT INTO campaign_jobs(campaign_id,id,status) VALUES(?,?,?)',
                                 [(cid, job['id'], 'QUEUED') for job in fresh['jobs']])
            physical_ownership.reserve(store, cid, fresh['resources'], token)

    if rejection:
        raise BusyError(rejection)

    output = Path(fresh['root']) / 'workdir/physical-admission' / cid
    actual, descriptor = 'NOT_STARTED', None
    record = None
    stages = None
    finish_attempted = False
    started = time.monotonic()

    def boundary():
        with campaign_store.Store(database, readonly=True) as store:
            state = store.db.execute('SELECT status,command,hold,owner FROM campaigns WHERE id=?', (cid,)).fetchone()
        if (state is None or state['status'] != 'PREPARING' or state['command'] or state['hold']
                or state['owner'] != owner_json or not _alive(acquisition_owner)):
            raise ValueError('physical acquisition cancelled or no longer preparing')

    def finish(result):
        nonlocal finish_attempted
        finish_attempted = True
        elapsed = time.monotonic() - started
        if stages is not None and stages.active is not None and not stages.failed:
            stages.finish(stages.active[0], None, result='INTERRUPTED')
        receipt = record | dict(result=result, returncode=0 if result == 'PASS' else None,
                                duration=elapsed, finished=run_history.timestamp(),
                                actual_acquisition=actual, reservation=descriptor)
        run_history._receipt(output / 'history.json', receipt)
        with run_history.History(database) as history:
            history.finish(record['run_id'], result, elapsed, receipt['returncode'])

    try:
        run_history._no_symlinks(output)
        output.mkdir(parents=True, exist_ok=False)
        metadata = dict(kind='physical', campaign=cid, resources=fresh['resources'], approval=fresh,
                        token=token, owner=acquisition_owner, output=str(output), operation='launch ownership acquisition')
        with run_history.History(database) as history:
            rid = history.start('physical-acquire', 'physical', fresh.get('revision') or 'unknown', metadata=metadata)
            stamp = history.db.execute('SELECT started FROM runs WHERE id=?', (rid,)).fetchone()[0]
        record = dict(run_id=rid, entry='physical-acquire', profile='physical', revision=fresh.get('revision') or 'unknown',
                      cache='unknown', started=stamp, metadata=metadata)
        run_history._receipt(output / 'history.json', record | dict(result='RUNNING'))
        stages = _Stages(database, record, output / 'history.json', boundary)
        service = service_factory(database, fresh, token)
        boundary()
        actual = 'UNKNOWN'
        descriptor = service.acquire(stages.event)
        if not isinstance(descriptor, dict) or not descriptor:
            raise ValueError('native reservation descriptor missing')
        descriptor = json.loads(_json(descriptor))
        actual = 'ACQUIRED'
        run_history._receipt(output / 'reservation.json', dict(token=token, descriptor=descriptor))
        if service.validate(descriptor) is not True:
            raise ValueError('native reservation or approved inputs changed')
        if stages.failed or stages.active is not None:
            raise run_history.RecordingError('native acquisition stage recording is unresolved')
        finish('PASS')
        with campaign_store.Store(database) as store, store.db:
            store.db.execute('BEGIN IMMEDIATE')
            store.db.execute('INSERT INTO physical_reservations(campaign_id,token,descriptor,created) VALUES(?,?,?,?)',
                             (cid, token, _json(descriptor), time.time()))
            changed = store.db.execute("UPDATE campaigns SET status='QUEUED',owner=NULL WHERE id=? AND status='PREPARING' "
                "AND command IS NULL AND hold=0 AND owner=?", (cid, owner_json))
            if changed.rowcount != 1:
                physical_ownership.quarantine(store, cid, token, 'acquisition completed after cancellation or state change')
        if changed.rowcount != 1:
            raise ValueError('acquisition completed but campaign changed; native ownership requires manual recovery')
        return cid
    except BaseException as error:
        known_busy = isinstance(error, BusyError)
        if known_busy:
            actual = 'REJECTED'
            try:
                finish('FAIL')
            except Exception:
                known_busy = False  # Recording failure never silently releases.
        elif record is not None and not finish_attempted:
            # Never replace already stored actual acquisition PASS evidence.
            try:
                with run_history.History(database, readonly=True) as history:
                    result = history.db.execute('SELECT result FROM runs WHERE id=?', (record['run_id'],)).fetchone()[0]
                if result == 'RUNNING':
                    finish('INTERRUPTED')
            except Exception:
                pass  # Original native/stage receipts remain authoritative.
        reason = str(error) or type(error).__name__
        native_refusal = getattr(error.__cause__, 'proof', None) if known_busy else None
        run_history._receipt(output / f'failure-{token}.json', dict(reason=reason, actual_acquisition=actual,
                             reservation=descriptor, token=token, hold=not known_busy,
                             native_refusal=native_refusal))
        with campaign_store.Store(database) as store, store.db:
            store.db.execute('BEGIN IMMEDIATE')
            current = store.db.execute('SELECT status,hold,owner FROM campaigns WHERE id=?', (cid,)).fetchone()
            known_busy = bool(known_busy and current and current['status'] == 'PREPARING'
                              and not current['hold'] and current['owner'] == owner_json)
            if known_busy:
                proof = dict(rejected_before_acquisition=True)
                physical_ownership.release(store, cid, token, proof,
                    verify_native_completion=lambda evidence, _: evidence == proof)
            else:
                physical_ownership.quarantine(store, cid, token, reason or 'physical acquisition uncertain')
            store.db.execute('UPDATE campaigns SET status=?,result=?,hold=?,finished=?,report=? WHERE id=?',
                             ('REJECTED' if known_busy else 'INTERRUPTED', 'INCOMPLETE' if known_busy else 'UNKNOWN',
                              int(not known_busy), time.time(), _json(dict(reason=reason, actual_acquisition=actual)), cid))
            store.db.execute("UPDATE campaign_jobs SET status='SKIPPED',finished=? WHERE campaign_id=? AND status='QUEUED'",
                             (time.time(), cid))
        raise
