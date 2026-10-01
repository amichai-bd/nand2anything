"""Sequential physical campaign projection; adapters own all device operations.

There is no default adapter, subprocess launcher, lock, kill or recovery path.
The caller supplies a registered adapter factory and a native-aware lease service.
"""
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import re
import time

from . import campaign_store, regression, run_history


class BusyError(RuntimeError):
    """Lease service proved rejection had no effect and retained no claim."""


def _owner_alive(owner):
    from .campaign_supervisor import alive
    return alive(owner)


class _Stages:
    """One active recorded stage; native event delivery is a recording boundary."""
    def __init__(self, database, record, receipt, command):
        self.database, self.record, self.receipt, self.command = database, record, receipt, command
        self.active = None
        self.failed = False
        self.events = []

    def start(self, name):
        if self.failed or self.active is not None:
            raise run_history.RecordingError('previous physical stage is unresolved')
        self.command()  # Observe cancellation; the adapter owns its safe boundary.
        try:
            with run_history.History(self.database) as history:
                ordinal = history.start_step(self.record['run_id'], name)
            self.active = (name, ordinal, time.monotonic())
        except (OSError, ValueError, run_history.sqlite3.Error) as error:
            self.failed = True
            raise run_history.RecordingError('physical stage not started: ' + str(error)) from error

    def finish(self, name, returncode, *, result=None):
        if self.active is None or self.active[0] != name:
            raise run_history.RecordingError('physical stage completion has no matching start')
        if returncode is not None and type(returncode) is not int:
            raise ValueError('physical stage requires integer returncode')
        result = result or ('PASS' if returncode == 0 else 'TIMEOUT' if returncode == 124 else 'FAIL')
        _, ordinal, started = self.active
        elapsed = time.monotonic() - started
        try:
            run_history._receipt(self.receipt.with_suffix(f'.step-{ordinal:04d}.json'),
                dict(run_id=self.record['run_id'], ordinal=ordinal, name=name,
                     result=result, duration=elapsed, returncode=returncode, finished=run_history.timestamp()))
            with run_history.History(self.database) as history:
                history.finish_step(self.record['run_id'], ordinal, result, elapsed, returncode)
            self.active = None
        except (OSError, ValueError, run_history.sqlite3.Error) as error:
            self.failed = True
            raise run_history.RecordingError('physical stage recording failed: ' + str(error)) from error

    def __call__(self, name, operation):
        self.start(name)
        try:
            code = operation()
            if type(code) is not int:
                raise ValueError('physical stage must return an integer tool result')
        except BaseException:
            self.finish(name, None, result='INTERRUPTED')
            raise
        self.finish(name, code)
        return code

    def event(self, event):
        if self.failed or not isinstance(event, dict) or len(self.events) >= 1024:
            raise run_history.RecordingError('physical event stream invalid or recording already failed')
        try:
            run_history._receipt(self.receipt.with_suffix(f'.event-{len(self.events):04d}.json'), event)
            self.events.append(event)
            with run_history.History(self.database) as history, history.db:
                metadata = self.record['metadata'] | dict(events=self.events)
                history.db.execute("UPDATE runs SET metadata=? WHERE id=? AND result='RUNNING'",
                                   (json.dumps(metadata, allow_nan=False), self.record['run_id']))
                self.record['metadata'] = metadata
            if event.get('kind') == 'stage-start':
                self.start(event['stage'])
            elif event.get('kind') == 'stage-finish':
                self.finish(event['stage'], event['returncode'], result=event.get('actual_result'))
        except (OSError, ValueError, KeyError, run_history.sqlite3.Error) as error:
            self.failed = True
            raise run_history.RecordingError('physical event recording failed: ' + str(error)) from error


def run(database, cid, *, adapter_factory, lease_service):
    """Execute a newly dispatched physical campaign once, never adopt or replay.

    ``adapter_factory(approved)`` must select a registered implementation.
    ``lease_service.acquire(cid, resources)`` atomically obtains a lease or raises
    BusyError only for a definite no-claim rejection. Other failures are UNKNOWN.
    The lease provides ``quarantine(reason)`` and ``release()``; release must
    independently verify native completion and return exactly True.

    Before every action, ``adapter.validate(approved, lease)`` checks fresh device,
    image, input and ownership identities against the stored approval. It must
    raise on drift. ``execute(action, log_path=..., cancelled=..., stage=...)``
    returns regression.Outcome with a boolean metrics['safe_terminal']. The
    cancellation callback reports requests for ALL cancellation modes: adapters
    finish unsafe-to-stop operations and suppress their subsequent stages.
    ``stage(name, operation)`` records an integer-returning operation durably;
    ``stage.event(event)`` accepts native stage-start/stage-finish and audit events.
    No callback authorizes killing an active native programmer.
    """
    database = Path(database)
    if not isinstance(cid, str) or re.fullmatch('[0-9a-f]{32}', cid) is None:
        raise ValueError('invalid physical campaign identity')
    with campaign_store.Store(database) as store:
        row = store.db.execute('SELECT * FROM campaigns WHERE id=?', (cid,)).fetchone()
        if row is None:
            raise ValueError('unknown physical campaign')
        campaign = campaign_store.decode(row)
        approved = campaign['preview']
        if campaign['status'] == 'RUNNING' and not _owner_alive(campaign['owner']):
            with store.db:
                store.db.execute("UPDATE campaigns SET status='INTERRUPTED',result='UNKNOWN',hold=1 WHERE id=?", (cid,))
                store.db.execute("UPDATE campaign_jobs SET status='INTERRUPTED' WHERE campaign_id=? AND status='RUNNING'", (cid,))
            raise ValueError('dead physical supervisor requires manual recovery')
        if campaign['status'] != 'RUNNING' or campaign['hold'] or not _owner_alive(campaign['owner']):
            raise ValueError('physical campaign is not newly dispatched by a live owner')
        jobs = list(store.db.execute('SELECT id,status FROM campaign_jobs WHERE campaign_id=?', (cid,)))
    physical = approved.get('physical_plan', {})
    actions = physical.get('actions', [])
    identities = [action['id'] for action in actions]
    if (approved.get('kind') != 'physical' or physical.get('kind') != 'physical'
            or physical.get('campaign_id') != cid or not actions
            or len(set(identities)) != len(identities)
            or [job['id'] for job in approved['jobs']] != identities
            or set(identities) != {job['id'] for job in jobs}
            or any(job['status'] != 'QUEUED' for job in jobs)):
        raise ValueError('physical jobs must be the untouched ordered approved actions')
    output = Path(campaign['root']) / 'workdir/campaigns' / cid
    run_history._no_symlinks(output)
    output.mkdir(parents=True, exist_ok=False)  # Atomic replay refusal across executors.
    run_history._receipt(output / 'executor.json', campaign['owner'])
    outcomes = {}
    lease = None
    executed = False
    interrupted = recording_failed = cancel_seen = False
    reason = ''
    begin = time.monotonic()

    def command():
        nonlocal interrupted, recording_failed, cancel_seen
        if not _owner_alive(campaign['owner']):
            interrupted = True
            return 'cancel'
        try:
            with campaign_store.Store(database, readonly=True) as store:
                row = store.db.execute('SELECT status,owner,hold,command FROM campaigns WHERE id=?', (cid,)).fetchone()
            if (row is None or row['status'] != 'RUNNING' or row['hold']
                    or json.loads(row['owner']) != campaign['owner']):
                interrupted = True
                return 'cancel'
            if row['command'] == 'cancel' and not cancel_seen:
                cancel_seen = True
                with campaign_store.Store(database) as store, store.db:
                    store.db.execute("UPDATE campaigns SET report=? WHERE id=? AND status='RUNNING'",
                        (json.dumps(dict(reason='CANCELLATION REQUESTED; waiting for adapter safe boundary',
                                         cancellation_requested=True)), cid))
            return 'cancel' if cancel_seen else row['command']
        except (OSError, ValueError, run_history.sqlite3.Error):
            recording_failed = True
            return 'cancel'

    def start_record(entry, target, metadata):
        with run_history.History(database) as history:
            rid = history.start(entry, 'physical', approved.get('revision') or 'unknown', metadata=metadata)
            started = history.db.execute('SELECT started FROM runs WHERE id=?', (rid,)).fetchone()[0]
        record = dict(run_id=rid, entry=entry, profile='physical', cache='unknown',
                      revision=approved.get('revision') or 'unknown', started=started, metadata=metadata)
        path = target / 'history.json'
        run_history._receipt(path, record | dict(result='RUNNING'))
        return record, path

    def finish_record(record, path, result, elapsed, code, **extra):
        receipt = record | dict(result=result, duration=elapsed, returncode=code,
                                finished=run_history.timestamp(), **extra)
        run_history._receipt(path, receipt)
        with run_history.History(database) as history:
            history.finish(record['run_id'], result, elapsed, code)

    def project(key, outcome):
        run_history._receipt(output / (hashlib.sha256(key.encode()).hexdigest() + '.outcome.json'), asdict(outcome))
        with campaign_store.Store(database) as store, store.db:
            store.db.execute('UPDATE campaign_jobs SET status=?,finished=?,outcome=? WHERE campaign_id=? AND id=?',
                             (outcome.result, time.time(), json.dumps(asdict(outcome)), cid, key))

    metadata = dict(kind='physical', campaign=cid, resources=physical['resources'],
                    approval=physical, mode='physical', output=str(output))
    campaign_record = None
    try:
        campaign_record = start_record('physical-campaign', output, metadata)
        if command() in ('cancel', 'stop_after'):
            reason = 'not started: cancellation or drain requested'
            # Production admission already owns the native UART before queueing.
            # Attach that exact reservation for close-only cleanup, never acquire
            # a new device or issue identify/program permits after cancellation.
            with campaign_store.Store(database, readonly=True) as store:
                reserved = store.db.execute('SELECT 1 FROM physical_reservations WHERE campaign_id=?', (cid,)).fetchone()
            if reserved:
                lease = lease_service.acquire(cid, physical['resources'])
        else:
            adapter = adapter_factory(approved)
            lease = lease_service.acquire(cid, physical['resources'])
            for action, job in zip(actions, approved['jobs']):
                if command() in ('cancel', 'stop_after') or recording_failed or interrupted:
                    reason = 'later physical actions suppressed by control or lost owner/recording'
                    break
                if job.get('missing_prerequisites'):
                    reason = 'missing prerequisites: ' + ', '.join(job['missing_prerequisites'])
                    break
                key = action['id']
                # The adapter output stays fresh; executor receipts use a sibling.
                job_output = output / hashlib.sha256(key.encode()).hexdigest()[:20]
                record_output = output / ('record-' + hashlib.sha256(key.encode()).hexdigest()[:20])
                job_begin = time.monotonic()
                record, receipt = start_record(key, record_output, metadata | dict(output=str(job_output), action=action))
                with campaign_store.Store(database) as store, store.db:
                    changed = store.db.execute("UPDATE campaign_jobs SET status='RUNNING',started=? WHERE campaign_id=? AND id=? AND status='QUEUED'",
                                               (time.time(), cid, key))
                    if changed.rowcount != 1:
                        interrupted = True
                        raise RuntimeError('physical action was already claimed')

                def stage_boundary():
                    command()
                    if interrupted or recording_failed:
                        raise run_history.RecordingError('stage blocked by lost supervisor or mandatory recording')
                stage = _Stages(database, record, receipt, stage_boundary)
                try:
                    adapter.validate(approved, lease)
                    if command() in ('cancel', 'stop_after'):
                        outcome = regression.Outcome('CANCELLED', 0, 'not executed after boundary check', {'safe_terminal': True})
                    else:
                        executed = True
                        outcome = adapter.execute(action, log_path=job_output / 'tool.log',
                                                  cancelled=lambda: command() == 'cancel', stage=stage)
                    if (not isinstance(outcome, regression.Outcome) or outcome.result not in run_history.TERMINAL
                            or not regression.finite(outcome.elapsed)
                            or type(outcome.metrics.get('safe_terminal')) is not bool):
                        raise ValueError('adapter returned an unverified physical outcome')
                    if stage.active is not None or stage.failed:
                        recording_failed = interrupted = True
                        reason = 'adapter returned an outcome but physical stage recording is unresolved'
                        if stage.active is not None and not stage.failed:
                            stage.finish(stage.active[0], None, result='INTERRUPTED')
                except Exception as error:
                    recording_failed |= isinstance(error, run_history.RecordingError)
                    if stage.active is not None and not stage.failed:
                        try:
                            stage.finish(stage.active[0], None, result='INTERRUPTED')
                        except run_history.RecordingError:
                            recording_failed = True
                    outcome = regression.Outcome('INTERRUPTED', time.monotonic() - job_begin,
                                                 str(error), {'safe_terminal': False, 'actual_result': 'UNKNOWN'})
                outcomes[key] = outcome
                command()  # Owner/recording loss cannot be hidden by an actual PASS.
                if not outcome.metrics['safe_terminal']:
                    interrupted = True
                try:
                    project(key, outcome)
                    finish_record(record, receipt, outcome.result, outcome.elapsed,
                                  0 if outcome.result == 'PASS' else None, outcome=asdict(outcome))
                except (OSError, ValueError, run_history.sqlite3.Error) as error:
                    recording_failed = True
                    reason = 'actual action outcome retained; mandatory recording failed: ' + str(error)
                if outcome.result != 'PASS' or interrupted or recording_failed:
                    reason = reason or outcome.detail or 'physical action did not pass'
                    break
    except BusyError as error:
        reason = 'physical resource busy: ' + str(error)
    except Exception as error:
        interrupted = True
        recording_failed |= isinstance(error, (run_history.RecordingError, run_history.sqlite3.Error, OSError))
        reason = str(error)

    command()
    if lease is not None and not executed and not interrupted and not recording_failed:
        try:
            abort = getattr(lease, 'abort_unstarted', None)
            if abort is not None:
                stages = _Stages(database, *campaign_record, command)
                abort(stages.event)
        except Exception as error:
            interrupted = True
            recording_failed |= isinstance(error, (run_history.RecordingError, run_history.sqlite3.Error, OSError))
            reason = 'unstarted native reservation could not be safely closed: ' + str(error)
    for key in identities:
        if key not in outcomes:
            outcome = regression.Outcome('CANCELLED' if cancel_seen else 'SKIPPED', 0,
                                         reason or 'earlier physical action blocked this action', {'safe_terminal': True})
            outcomes[key] = outcome
            try:
                project(key, outcome)
            except (OSError, ValueError, run_history.sqlite3.Error):
                recording_failed = True
    hold = interrupted or recording_failed
    success = not hold and all(outcome.result == 'PASS' for outcome in outcomes.values())
    report = dict(outcomes={key: asdict(value) for key, value in outcomes.items()}, reason=reason,
                  returncode=0 if success else 75, cancellation_requested=cancel_seen,
                  recording_error=recording_failed, resources=physical['resources'])
    try:
        run_history._receipt(output / 'summary.json', report | dict(hold=hold))
        if campaign_record is not None:
            finish_record(*campaign_record, 'PASS' if success else 'INCOMPLETE', time.monotonic() - begin,
                          report['returncode'], report=report)
    except (OSError, ValueError, run_history.sqlite3.Error) as error:
        hold = recording_failed = True
        reason = 'mandatory campaign recording failed: ' + str(error)
    try:
        with campaign_store.Store(database) as store, store.db:
            store.db.execute('BEGIN IMMEDIATE')
            current = store.db.execute('SELECT status,owner,hold FROM campaigns WHERE id=?', (cid,)).fetchone()
            hold |= (current['status'] != 'RUNNING' or current['hold'] == 1
                     or json.loads(current['owner']) != campaign['owner'] or not _owner_alive(campaign['owner']))
            store.db.execute('UPDATE campaigns SET status=?,result=?,finished=?,report=?,hold=?,recording_error=? WHERE id=?',
                             ('INTERRUPTED' if hold else 'COMPLETED', 'UNKNOWN' if hold else 'PASS' if success else 'INCOMPLETE',
                              time.time(), json.dumps(report), int(hold), reason if recording_failed else None, cid))
    except (OSError, ValueError, run_history.sqlite3.Error) as error:
        reason = 'physical final projection failed; manual recovery required: ' + str(error)
        report.update(reason=reason, returncode=75, recording_error=True)
        run_history._receipt(output / 'summary.json', report | dict(hold=True))
        if lease is not None:
            lease.quarantine(reason)
        raise run_history.RecordingError(reason) from error
    # Keep the durable claim until ALL recording and projection writes succeeded.
    # An exception above deliberately leaves the claim untouched for recovery.
    if lease is not None:
        try:
            if hold:
                lease.quarantine(reason or 'physical outcome or recording is unresolved')
            elif lease.release() is not True:
                hold = True
                reason = 'native completion was not verified; physical resources remain held'
                lease.quarantine(reason)
        except Exception as error:
            hold = True
            reason = 'physical lease unresolved: ' + str(error)
            try:
                lease.quarantine(reason)
            except Exception:
                pass  # The existing claim must remain; never infer release.
    if hold:
        report.update(reason=reason or 'physical owner or outcome unresolved', returncode=75,
                      recording_error=recording_failed)
        run_history._receipt(output / 'summary.json', report | dict(hold=True))
        with campaign_store.Store(database) as store, store.db:
            store.db.execute("UPDATE campaigns SET status='INTERRUPTED',result='UNKNOWN',hold=1,report=? WHERE id=?",
                             (json.dumps(report), cid))
    return report
