"""Detached, single-owner campaign queue. Recovery is explicit and manual."""
import argparse
from dataclasses import asdict
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from . import campaign_client, campaign_resources, campaign_store, process_worker, regress, regression, run_history


def owner():
    return dict(pid=os.getpid(), start=process_worker.processes()[os.getpid()][1],
                boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip())


def alive(identity):
    if not identity or identity.get('boot') != Path('/proc/sys/kernel/random/boot_id').read_text().strip():
        return False
    row = process_worker.processes().get(identity['pid'])
    return row is not None and row[1] == identity['start'] and row[2] != 'Z'


def external_conflicts(store, requested=None):
    """Conservative admission observation, never process takeover or a lock claim."""
    requested = requested if requested is not None else frozenset((campaign_resources.CPU,))
    resolved = [dict(row) for row in store.db.execute('SELECT DISTINCT c.id,c.root FROM campaigns c '
        'JOIN campaign_resolutions r ON c.id=r.campaign_id WHERE c.hold=0')]
    conflicts = []
    audits = dict(store.db.execute('SELECT run_id,original_sha256 FROM external_run_resolutions'))
    for row in store.db.execute('SELECT * FROM runs WHERE finished IS NULL LIMIT 2000'):
        if audits.get(row['id']) == campaign_client._hash(dict(row)):
            continue
        metadata = json.loads(row['metadata'])
        if not campaign_resources.conflicts(requested, campaign_resources.resources(metadata)):
            continue
        covered = any(metadata.get('campaign') == item['id'] or any(
            str(metadata.get(key, '')).startswith(str(Path(item['root']) / 'workdir/campaigns' / item['id']) + '/')
            for key in ('output', 'workdir')) for item in resolved)
        if not covered:
            conflicts.append(f"unfinished recorded run {row['id']}")
    for pid in process_worker.processes() if campaign_resources.conflicts(
            requested, frozenset((campaign_resources.CPU,))) else ():
        try:
            executable = Path(f'/proc/{pid}/exe').resolve(strict=True).name
            argv = Path(f'/proc/{pid}/cmdline').read_bytes().split(b'\0')
            if (executable in {'verilator_bin', 'verilator_bin_dbg', 'quartus_sh', 'quartus_map',
                               'quartus_fit', 'quartus_sta'}
                    or any(arg.endswith((b'tools/build/regress.py', b'tools/build/build.py')) for arg in argv)):
                conflicts.append(f'external build process {pid}')
        except (OSError, ValueError):
            continue
    return conflicts


def run_campaign(database, cid):
    with campaign_store.Store(database) as store:
        campaign = campaign_store.decode(store.db.execute('SELECT * FROM campaigns WHERE id=?', (cid,)).fetchone())
        approved = campaign['preview']
        if approved.get('kind') == 'physical':
            from . import physical_executor, physical_service
            return physical_executor.run(database, cid, adapter_factory=physical_service.Adapter,
                                         lease_service=physical_service.LeaseService(database, approved))
        root = Path(campaign['root'])
        output = root / 'workdir/campaigns' / cid
        run_history._no_symlinks(output)
        output.mkdir(parents=True, exist_ok=False)
        run_history._receipt(output / 'executor.json', owner())
    entries = [regression.Entry(**job['definition']) for job in approved['jobs']]
    recording_failed = False
    interrupted = False
    def command():
        nonlocal recording_failed, interrupted
        if not alive(campaign['owner']):
            interrupted = True
            return 'stop_after'
        try:
            with campaign_store.Store(database, readonly=True) as store:
                row = store.db.execute('SELECT command,status FROM campaigns WHERE id=?', (cid,)).fetchone()
                if row['status'] != 'RUNNING':
                    interrupted = True
                    return 'stop_after'
                return row['command']
        except (OSError, ValueError, run_history.sqlite3.Error):
            recording_failed = True
            return 'cancel'
    def execute(entry, cancelled):
        nonlocal recording_failed
        # Recheck inside the worker thread, after scheduler admission and before
        # writing RUNNING or launching the adapter, to close the dispatch race.
        if command() == 'stop_after':
            return regression.Outcome('CANCELLED', 0, 'not started: dispatcher stopped')
        try:
            with campaign_store.Store(database) as store:
                with store.db:
                    store.db.execute("UPDATE campaign_jobs SET status='RUNNING',started=? WHERE campaign_id=? AND id=?",
                                     (time.time(), cid, entry.id))
        except (OSError, ValueError, run_history.sqlite3.Error) as error:
            recording_failed = True
            return regression.Outcome('RECORDING_ERROR', 0, 'job not launched: ' + str(error))
        job = next(job for job in approved['jobs'] if job['id'] == entry.id)
        if job['missing_prerequisites']:
            outcome = regression.Outcome('SKIPPED', 0, 'missing prerequisites: ' + ', '.join(job['missing_prerequisites']))
        else:
            outcome = regress.execute(root, output, entry, cancelled)
        if outcome.result == 'RECORDING_ERROR' or outcome.metrics.get('recording_failed'):
            # A recovered live-state connection does not repair the adapter's
            # mandatory recorder. Keep its real result in the receipt and hold
            # admission until that separate evidence has been recovered.
            recording_failed = True
            if outcome.result != 'RECORDING_ERROR':
                metrics = dict(outcome.metrics)
                metrics.setdefault('actual_result', outcome.result)
                outcome = regression.Outcome('RECORDING_ERROR', outcome.elapsed,
                                             outcome.detail, metrics)
        # Durable fallback remains available if the live projection cannot write.
        receipt = output / (campaign_client._hash(entry.id) + '.outcome.json')
        try:
            run_history._receipt(receipt, asdict(outcome))
            with campaign_store.Store(database) as store:
                with store.db:
                    store.db.execute('UPDATE campaign_jobs SET status=?,finished=?,outcome=? WHERE campaign_id=? AND id=?',
                                     ('INTERRUPTED' if interrupted else outcome.result,
                                      time.time(), json.dumps(asdict(outcome)), cid, entry.id))
        except (OSError, ValueError, run_history.sqlite3.Error) as error:
            recording_failed = True
            metrics = dict(outcome.metrics)
            metrics.setdefault('actual_result', outcome.result)
            return regression.Outcome('RECORDING_ERROR', outcome.elapsed, str(error),
                                      metrics)
        return outcome
    report = None
    def action():
        nonlocal report
        report = regression.run(entries, execute, cancelled=lambda: command() == 'cancel',
                                stop_after=lambda: recording_failed or command() == 'stop_after')
        return report['returncode']
    recording_error = None
    try:
        run_history.record_action(root, 'regression-campaign',
            dict(schema_version=1, campaign=cid, members=sorted(e.id for e in entries),
                 groups=[dict(area=area, level=level) for area, level in sorted({(e.area,e.level) for e in entries}, key=str)],
                 timing_scope='whole campaign including scheduling and recording setup', preview_sha256=approved['id'],
                 membership_sha256=regression.membership_digest(entries), mode='LIVE WORKING TREE'),
            action, classify=lambda _: 'PASS' if report['returncode'] == 0 else 'INCOMPLETE')
    except run_history.RecordingError as error:
        recording_error = str(error)
    if report is None:
        raise RuntimeError(recording_error or 'campaign produced no report')
    report['outcomes'] = {key: asdict(value) for key, value in report['outcomes'].items()}
    recording_error = recording_error or ('mandatory adapter/live recording failed; inspect retained receipts'
                                         if recording_failed else None)
    run_history._receipt(output / 'summary.json', report | dict(recording_error=recording_error))
    interrupted |= not alive(campaign['owner'])
    hold = interrupted or any(outcome['metrics'].get('leftover_owned') for outcome in report['outcomes'].values())
    with campaign_store.Store(database) as store:
        with store.db:
            store.db.execute('BEGIN IMMEDIATE')
            current = store.db.execute('SELECT status,owner,hold FROM campaigns WHERE id=?', (cid,)).fetchone()
            interrupted |= (current['status'] != 'RUNNING' or current['hold'] == 1
                            or json.loads(current['owner']) != campaign['owner']
                            or not alive(campaign['owner']))
            hold |= interrupted
            for key, outcome in report['outcomes'].items():
                previous = store.db.execute('SELECT status FROM campaign_jobs WHERE campaign_id=? AND id=?', (cid,key)).fetchone()[0]
                status = outcome['result']
                if interrupted:
                    status = 'INTERRUPTED' if previous == 'RUNNING' else outcome['result'] if previous == 'QUEUED' else previous
                store.db.execute('UPDATE campaign_jobs SET status=?,finished=COALESCE(finished,?),outcome=? WHERE campaign_id=? AND id=?',
                                 (status,
                                  time.time(), json.dumps(outcome), cid, key))
            store.db.execute('UPDATE campaigns SET status=?,finished=?,result=?,report=?,hold=?,recording_error=? WHERE id=?',
                ('INTERRUPTED' if hold or recording_error else 'COMPLETED', time.time(),
                 'UNKNOWN' if interrupted else 'PASS' if report['returncode'] == 0 else 'INCOMPLETE', json.dumps(report),
                 int(hold or bool(recording_error)), recording_error, cid))


def serve(database):
    run_history._no_symlinks(database)
    # OS ownership lock is independent of SQLite transactions and released on
    # death. Persistent RUNNING/hold rows then prevent adoption or replay.
    with database.with_suffix('.supervisor.lock').open('a') as lock:
        deadline = time.monotonic() + 6
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                with campaign_store.Store(database, readonly=True) as store:
                    if store.db.execute("SELECT 1 FROM campaigns WHERE status='RUNNING' LIMIT 1").fetchone():
                        return
                if time.monotonic() >= deadline:
                    raise RuntimeError('dispatcher ownership unavailable; queued campaign retained')
                time.sleep(.05)
        with campaign_store.Store(database) as store:
            with store.db:
                store.db.execute("UPDATE campaigns SET status='INTERRUPTED',hold=1,result='UNKNOWN' WHERE status='RUNNING'")
                store.db.execute("UPDATE campaign_jobs SET status='INTERRUPTED' WHERE status='RUNNING' AND campaign_id IN (SELECT id FROM campaigns WHERE status='INTERRUPTED')")
        while True:
            with campaign_store.Store(database) as store:
                campaign = None
                for row in store.db.execute("SELECT * FROM campaigns WHERE status='QUEUED' ORDER BY created"):
                    candidate = campaign_store.decode(row)
                    requested = campaign_resources.resources(candidate['preview'])
                    if not campaign_resources.held_campaigns(store, requested):
                        campaign = candidate
                        break
                if campaign is None:
                    return
                conflicts = external_conflicts(store, requested)
                if conflicts:
                    with store.db:
                        store.db.execute("UPDATE campaigns SET status='PAUSED',report=? WHERE id=? AND status='QUEUED'",
                                         (json.dumps(dict(reason='; '.join(conflicts))), campaign['id']))
                    continue
                try:
                    if campaign['preview'].get('kind') == 'physical' and campaign['command'] in ('cancel', 'stop_after'):
                        # Close the original reservation without validating new
                        # programming inputs. No stage permit is issued on this
                        # executor path; native identity still gates cleanup.
                        from . import fpga_program
                        fresh = campaign['preview']
                        valid = hashlib.sha256(fpga_program._regular(fresh['python'], 512 * 1024 * 1024)).hexdigest() == fresh['physical_plan']['tools'][fresh['python']]
                    else:
                        fresh = campaign_client._repreview(campaign['preview'], environment=campaign['preview'].get('environment'))
                        valid = fresh['id'] == campaign['preview']['id']
                except (OSError, ValueError, subprocess.SubprocessError):
                    valid = False
                with store.db:
                    if not valid:
                        store.db.execute("UPDATE campaigns SET status='PAUSED' WHERE id=? AND status='QUEUED'", (campaign['id'],))
                        continue
                    updated = store.db.execute("UPDATE campaigns SET status='RUNNING',recording_error=NULL,started=?,owner=? WHERE id=? AND status='QUEUED'",
                                               (time.time(), json.dumps(owner()), campaign['id']))
                    if updated.rowcount != 1:
                        continue
            env = dict(fresh['environment'])
            env['N2A_RUN_DB'] = str(database)
            child = subprocess.Popen([fresh['python'], '-B', '-m', 'tools.build.campaign_supervisor',
                                      '--database', str(database), '--campaign', campaign['id']],
                                     cwd=fresh['root'], env=env, stdin=subprocess.DEVNULL)
            code = child.wait()
            if code:
                with campaign_store.Store(database) as store:
                    with store.db:
                        store.db.execute("UPDATE campaigns SET status='INTERRUPTED',result='UNKNOWN',hold=1 WHERE id=? AND status='RUNNING'",
                                         (campaign['id'],))
                return


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--campaign')
    args = parser.parse_args()
    if args.campaign:
        run_campaign(args.database, args.campaign)
    else:
        serve(args.database)


if __name__ == '__main__':
    main()
