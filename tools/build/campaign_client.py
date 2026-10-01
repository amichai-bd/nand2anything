"""Passive previews/read paths and explicit, idempotent campaign admission."""
from dataclasses import asdict
from datetime import datetime
import codecs
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import time
import uuid

from . import campaign_store, execution_identity, regress, regression, run_history


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


def preview(root, entry_ids=None, *, areas=None, levels=None, python=None,
            campaign_id=None, environment=None):
    root = Path(root).resolve(strict=True)
    entries, discovered, aliases = regress.load(root)
    index = {e.id: e for e in entries}
    campaign_id = campaign_id or uuid.uuid4().hex
    if not isinstance(campaign_id, str) or not re.fullmatch('[0-9a-f]{32}', campaign_id):
        raise ValueError('invalid campaign output identity')
    supplied = os.environ if environment is None else environment
    allowed = {'PATH', 'HOME', 'LANG', 'LC_ALL', 'TZ', 'TMPDIR', 'CC', 'CXX',
               'VERILATOR', 'VERILATOR_ROOT', 'RISCV_PREFIX', 'PYTHONPATH', 'PYTHONHOME'}
    allowed.update(name for entry in entries for name in entry.tools)
    environment = {name: supplied[name] for name in sorted(allowed) if name in supplied}
    environment.setdefault('PATH', os.defpath)
    def resolve(requested):
        return execution_identity.resolve_tool(root, requested, environment=environment)
    python = resolve(python or os.environ.get('N2A_RUN_PYTHON', 'python3'))
    if not python:
        raise ValueError('runner Python interpreter unavailable')
    selection = dict(entry_ids=sorted(set(entry_ids or ())), areas=sorted(set(areas or ())),
                     levels=sorted(set(levels or ())))
    if selection['entry_ids']:
        if areas or levels:
            raise ValueError('select explicit entries OR area/level')
        if set(selection['entry_ids']) & aliases.keys():
            raise ValueError('select canonical entries instead of aliases')
        selected = set(selection['entry_ids'])
        if selected - index.keys():
            raise ValueError('unknown selected identities: ' + ', '.join(sorted(selected - index.keys())))
    else:
        if not areas or not levels:
            raise ValueError('explicit entries or both area and level required')
        selected = {e.id for e in regression.select(entries, set(areas),
                    set(regression.LEVELS) if 'all-tests' in levels else set(levels))}
    requested = sorted(selected)
    def visit(key):
        if index[key].physical:
            raise ValueError('physical entry unavailable in automated runner')
        for dependency in index[key].dependencies:
            if dependency not in selected:
                selected.add(dependency)
                visit(dependency)
    if selection['entry_ids']:
        for key in list(selected):
            visit(key)
    elif any(index[key].physical for key in selected):
        raise ValueError('physical entry unavailable in automated runner')
    if not selected:
        raise ValueError('empty selection')
    kinds = {e['id']: e for e in discovered['entries']}
    needs_cocotb = any(kinds.get(key, {}).get('kind') == 'cocotb' for key in selected)
    cocotb = True
    if needs_cocotb:
        check = subprocess.run([python, '-B', '-c',
            'import importlib.util; raise SystemExit(importlib.util.find_spec("cocotb") is None)'],
            cwd=root, env=environment, stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
        cocotb = check.returncode == 0
    jobs = []
    tool_digests = {}
    for key in sorted(selected):
        entry = index[key]
        output = root / 'workdir/campaigns' / campaign_id / hashlib.sha256(key.encode()).hexdigest()[:20]
        argv = regress.effective_argv(entry, output, python)
        tools = [argv[0]] + ([environment.get('VERILATOR', 'verilator')] if key.startswith('registry:') else [])
        tools += [environment.get(name, default) for name, default in entry.tools.items()]
        missing = [tool for tool in tools if resolve(tool) is None]
        missing += [path for path in entry.inputs if not execution_identity.input_available(root, path)]
        if kinds.get(key, {}).get('kind') == 'cocotb' and not cocotb:
            missing.append('cocotb in selected Python interpreter')
        identities = {}
        for tool in tools:
            resolved = resolve(tool)
            if resolved and resolved not in tool_digests:
                tool_digests[resolved] = execution_identity.digest(resolved)
            identities[tool] = tool_digests.get(resolved)
        jobs.append(dict(id=key, argv=argv, dependencies=list(entry.dependencies),
                         timeout=entry.timeout, workers=entry.workers, heavy=entry.heavy,
                         stages=[dict(name=name, status='unavailable', elapsed=None)
                                 for name in kinds.get(key, {}).get('stages', [entry.stage or 'unavailable'])],
                         missing_prerequisites=missing,
                         typical_seconds=entry.measurement['elapsed'] if entry.measurement else None,
                         typical_source='configured qualifying measurement; single sample' if entry.measurement else 'UNKNOWN',
                         input_identities={name: execution_identity.digest(root / name)
                                           if execution_identity.input_available(root, name) else None
                                           for name in entry.inputs},
                         output=str(output),
                         recipe_sha256=regression.recipe_digest(entry), tool_identities=identities,
                         definition=asdict(entry), dependency_only=key not in requested))
    result = dict(root=str(root), selection=selection, requested=requested, jobs=jobs,
                  campaign_id=campaign_id, environment=environment,
                  selection_digest=_hash(dict(selection=selection, recipes=[(key, regression.recipe_digest(index[key])) for key in sorted(selected)])),
                  python=python, mode='LIVE WORKING TREE',
                  revision=run_history.revision(root),
                  dirty=bool(subprocess.run(['git', '-C', str(root), 'status', '--porcelain'],
                             capture_output=True, check=True, timeout=5).stdout),
                  cost=regression.cost([index[key] for key in sorted(selected)]))
    # Revision/dirty are observation labels, not a source snapshot or freeze.
    result['id'] = _hash({key: value for key, value in result.items() if key not in ('revision', 'dirty')})
    return result


def _repreview(approved, *, environment=None):
    if approved.get('kind') == 'physical':
        from . import physical_actions, physical_admission
        reservation = physical_admission.read_reservation(
            run_history.database_path(Path(approved['root'])), approved['campaign_id'])
        return physical_actions.preview(approved['root'], approved['physical_plan']['actions'][0]['id'],
            approved['binding_path'], campaign_id=approved['campaign_id'],
            reservation=reservation['descriptor'], native_plan=approved['programmer_plan'])
    return preview(approved['root'], python=approved['python'],
                   campaign_id=approved['campaign_id'], environment=environment, **approved['selection'])


def _launch(root, python):
    database = run_history.database_path(Path(root))
    output = Path(root) / 'workdir/campaign-supervisor'
    run_history._no_symlinks(output)
    output.mkdir(parents=True, exist_ok=True)
    with (output / 'supervisor.log').open('ab') as log:
        env = os.environ.copy()
        env['N2A_RUN_DB'] = str(database)
        subprocess.Popen([python, '-B', '-m', 'tools.build.campaign_supervisor', '--database', str(database)],
                         cwd=root, env=env, stdin=subprocess.DEVNULL, stdout=log,
                         stderr=subprocess.STDOUT, start_new_session=True)


def submit(approved, *, request_id=None):
    current = _repreview(approved)
    if current['id'] != approved['id']:
        raise ValueError('preview changed; review a fresh preview before Start')
    request_id = request_id or uuid.uuid4().hex
    root = Path(current['root'])
    with campaign_store.Store(run_history.database_path(root)) as store:
        with store.db:
            store.db.execute('BEGIN IMMEDIATE')
            existing = store.db.execute('SELECT id,preview FROM campaigns WHERE request_id=?', (request_id,)).fetchone()
            if existing:
                if json.loads(existing['preview'])['id'] != current['id']:
                    raise ValueError('request identity reused for another preview')
                cid = existing['id']
            else:
                cid = current['campaign_id']
                if not isinstance(cid, str) or re.fullmatch(r'[0-9a-f]{32}', cid) is None:
                    raise ValueError('invalid approved campaign output identity')
                duplicate = store.db.execute('SELECT preview FROM campaigns WHERE id=?', (cid,)).fetchone()
                if duplicate:
                    if json.loads(duplicate['preview'])['id'] != current['id']:
                        raise ValueError('campaign output identity belongs to another preview')
                else:
                    store.db.execute('INSERT INTO campaigns(id,request_id,root,status,created,preview) VALUES(?,?,?,?,?,?)',
                             (cid, request_id, str(root), 'QUEUED', time.time(), json.dumps(current)))
                    store.db.executemany('INSERT INTO campaign_jobs(campaign_id,id,status) VALUES(?,?,?)',
                                 [(cid, job['id'], 'QUEUED') for job in current['jobs']])
    try:
        _launch(root, current['python'])
    except OSError as error:
        with campaign_store.Store(run_history.database_path(root)) as store, store.db:
            store.db.execute("UPDATE campaigns SET recording_error=? WHERE id=? AND status='QUEUED'",
                             ('dispatcher launch failed; repeat same Start request: ' + str(error), cid))
        raise
    return cid


def campaigns(root):
    path = run_history.database_path(Path(root))
    if not path.exists():
        return []
    from .physical_admission import observe_preparing
    observe_preparing(path)
    with campaign_store.Store(path, readonly=True) as store:
        if not store.db.execute("SELECT 1 FROM sqlite_master WHERE name='campaigns'").fetchone():
            return []
        return [_observed(campaign_store.decode(row)) for row in store.db.execute('SELECT * FROM campaigns ORDER BY created DESC LIMIT 200')]


def _observed(result):
    from .campaign_supervisor import alive
    if result['status'] == 'RUNNING' and not alive(result['owner']):
        result.update(status='INTERRUPTED', result='UNKNOWN', hold=1)
    return result


def detail(root, cid):
    from .physical_admission import observe_preparing
    observe_preparing(run_history.database_path(Path(root)), cid)
    with campaign_store.Store(run_history.database_path(Path(root)), readonly=True) as store:
        row = store.db.execute('SELECT * FROM campaigns WHERE id=?', (cid,)).fetchone()
        if row is None:
            raise ValueError('unknown campaign')
        result = _observed(campaign_store.decode(row))
        jobs = []
        for row in store.db.execute('SELECT * FROM campaign_jobs WHERE campaign_id=? ORDER BY id', (cid,)):
            job = campaign_store.decode(row)
            approved_job = next(item for item in result['preview']['jobs'] if item['id'] == job['id'])
            job['typical_seconds'] = approved_job.get('typical_seconds')
            job['typical_source'] = approved_job.get('typical_source', 'UNKNOWN')
            if result['status'] == 'INTERRUPTED' and job['status'] == 'RUNNING':
                job['status'] = 'INTERRUPTED'
            job['elapsed'] = max(0, (job['finished'] or time.time()) - job['started']) if job['started'] else 0
            out = Path(result['root']) / 'workdir/campaigns' / cid / hashlib.sha256(job['id'].encode()).hexdigest()[:20]
            job.update(log_path=str(out / 'tool.log'), stage='unavailable', stages=[], detail='')
            if job['outcome']:
                job['detail'] = job['outcome']['detail']
            # Match output identity rather than guessing stages from process age.
            runs = store.db.execute("SELECT id,metadata FROM runs WHERE entry IN (?,?) AND "
                "(json_extract(metadata,'$.output')=? OR json_extract(metadata,'$.workdir')=?) LIMIT 4",
                (job['id'], 'regression:' + job['id'], str(out), str(out / 'build'))).fetchall()
            for run in runs:
                meta = json.loads(run['metadata'])
                if meta.get('output') == str(out) or meta.get('workdir') == str(out / 'build'):
                    for stage in store.db.execute('SELECT * FROM steps WHERE run_id=? ORDER BY ordinal', (run['id'],)):
                        elapsed = stage['duration']
                        if elapsed is None and stage['result'] == 'RUNNING':
                            elapsed = max(0, time.time() - datetime.fromisoformat(stage['started']).timestamp())
                        job['stages'].append(dict(name=stage['name'], status=stage['result'], elapsed=elapsed))
                        if stage['result'] == 'RUNNING':
                            job['stage'] = stage['name']
            jobs.append(job)
        result.update(jobs=jobs, total=len(jobs), active=sum(j['status'] == 'RUNNING' for j in jobs),
                      completed=sum(j['status'] not in ('QUEUED', 'RUNNING') for j in jobs),
                      failures=sum(j['status'] in ('FAIL', 'TIMEOUT', 'RECORDING_ERROR') for j in jobs),
                      elapsed=max(0, (result['finished'] or time.time()) - result['started']) if result['started'] else 0)
        return result


def control(root, cid, action):
    if action not in ('stop_after', 'cancel'):
        raise ValueError('unknown campaign control')
    from .physical_admission import observe_preparing
    observe_preparing(run_history.database_path(Path(root)), cid)
    launch = None
    with campaign_store.Store(run_history.database_path(Path(root))) as store:
        with store.db:
            store.db.execute('BEGIN IMMEDIATE')
            row = store.db.execute('SELECT status,preview FROM campaigns WHERE id=?', (cid,)).fetchone()
            if row is None:
                raise ValueError('unknown campaign')
            physical = json.loads(row['preview']).get('kind') == 'physical'
            if physical and row['status'] in ('PREPARING', 'QUEUED', 'PAUSED', 'RUNNING'):
                # A queued physical campaign already owns a native reservation.
                # Leave it dispatchable for verified close-only cleanup.
                store.db.execute("UPDATE campaigns SET command=?,status=CASE WHEN status='PAUSED' THEN 'QUEUED' ELSE status END WHERE id=? AND (command IS NULL OR command!='cancel')", (action, cid))
                if row['status'] in ('QUEUED', 'PAUSED'):
                    launch = json.loads(row['preview'])
            elif row['status'] in ('QUEUED', 'PAUSED'):
                store.db.execute("UPDATE campaigns SET status='CANCELLED',finished=?,result='INCOMPLETE' WHERE id=?", (time.time(), cid))
                store.db.execute("UPDATE campaign_jobs SET status='CANCELLED',finished=? WHERE campaign_id=?", (time.time(), cid))
            elif row['status'] == 'RUNNING':
                store.db.execute("UPDATE campaigns SET command=? WHERE id=? AND (command IS NULL OR command!='cancel')", (action, cid))
    if launch is not None:
        _launch(launch['root'], launch['python'])


def refresh(root, cid):
    return _repreview(detail(root, cid)['preview'])


def approve(root, cid, approved):
    if approved.get('kind') == 'physical':
        raise ValueError('physical approval cannot be replaced; cancel/recover the reservation and launch a new preview')
    if approved.get('campaign_id') != cid:
        raise ValueError('preview belongs to a different campaign')
    fresh = _repreview(approved)
    if fresh['id'] != approved['id']:
        raise ValueError('preview changed')
    with campaign_store.Store(run_history.database_path(Path(root))) as store:
        with store.db:
            row = store.db.execute('SELECT status,root,preview FROM campaigns WHERE id=?', (cid,)).fetchone()
            if row is None or row['status'] != 'PAUSED' or row['root'] != fresh['root']:
                raise ValueError('only a paused campaign can receive fresh approval')
            if json.loads(row['preview'])['selection'] != fresh['selection']:
                raise ValueError('queued selection identities cannot be substituted')
            changed = store.db.execute("UPDATE campaigns SET preview=?,status='QUEUED' WHERE id=? AND status='PAUSED'",
                                       (json.dumps(fresh), cid))
            if changed.rowcount != 1:
                raise ValueError('campaign changed while approval was being checked')
            store.db.execute('DELETE FROM campaign_jobs WHERE campaign_id=?', (cid,))
            store.db.executemany('INSERT INTO campaign_jobs(campaign_id,id,status) VALUES(?,?,?)',
                                 [(cid, job['id'], 'QUEUED') for job in fresh['jobs']])
    _launch(fresh['root'], fresh['python'])


def retry_failed(root, cid):
    if detail(root, cid)['preview'].get('kind') == 'physical':
        raise ValueError('physical actions require a new Physical Actions preview and approval; no automatic retry')
    failed = [job['id'] for job in detail(root, cid)['jobs'] if job['status'] in ('FAIL', 'TIMEOUT')]
    if not failed:
        raise ValueError('no failed jobs eligible for retry; UNKNOWN is manual only')
    old = detail(root, cid)['preview']
    return preview(old['root'], failed, python=old['python'])


def _clean_log(data, state=None):
    """Strip terminal sequences in linear time, carrying no control payload."""
    state = state if state is not None else dict(mode='text', utf8='')
    modes = ('text', 'esc', 'esc_intermediate', 'csi', 'osc', 'string', 'osc_esc', 'string_esc')
    if (not isinstance(state, dict) or set(state) != {'mode', 'utf8'}
            or state['mode'] not in modes or not isinstance(state['utf8'], str)
            or re.fullmatch(r'(?:[0-9a-f]{2}){0,3}', state['utf8']) is None):
        raise ValueError('invalid log sanitizer state')
    decoder = codecs.getincrementaldecoder('utf-8')(errors='replace')
    pending = bytes.fromhex(state['utf8'])
    # Only an incomplete UTF-8 prefix may be carried, never arbitrary text.
    if decoder.decode(pending, final=False):
        raise ValueError('invalid pending log UTF-8')
    text = decoder.decode(data, final=False)
    mode, output = state['mode'], []
    for c in text:
        if mode in ('osc', 'string', 'osc_esc', 'string_esc'):
            base = 'osc' if mode.startswith('osc') else 'string'
            if c == '\x9c' or (mode.endswith('_esc') and c == '\\') or (base == 'osc' and c == '\x07'):
                mode = 'text'
            elif c == '\x1b':
                mode = base + '_esc'
            else:
                mode = base
            continue
        if c == '\x1b':
            mode = 'esc'
        elif c in ('\x9d', '\x90', '\x98', '\x9e', '\x9f'):
            mode = 'osc' if c == '\x9d' else 'string'
        elif c == '\x9b':
            mode = 'csi'
        elif mode == 'esc':
            if c == '[':
                mode = 'csi'
            elif c in ']PX^_':
                mode = 'osc' if c == ']' else 'string'
            elif ' ' <= c <= '/':
                mode = 'esc_intermediate'
            else:
                mode = 'text'
        elif mode == 'esc_intermediate':
            if not ' ' <= c <= '/':
                mode = 'text'
        elif mode == 'csi':
            if '@' <= c <= '~':
                mode = 'text'
        elif c in '\n\t' or ord(c) >= 32 and not 127 <= ord(c) <= 159:
            output.append(c)
    return ''.join(output), dict(mode=mode, utf8=decoder.getstate()[0].hex())


def read_log(root, cid, job_id, offset=0, limit=65536, state=None):
    if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 65536:
        raise ValueError('invalid log bounds')
    _, state = _clean_log(b'', state)
    campaign = detail(root, cid)
    job = next((job for job in campaign['jobs'] if job['id'] == job_id), None)
    if job is None:
        raise ValueError('unknown job')
    path = Path(job['log_path'])
    run_history._no_symlinks(path)
    try:
        directory = os.open('/', os.O_RDONLY | os.O_DIRECTORY)
        try:
            for part in path.parts[1:-1]:
                following = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
                os.close(directory)
                directory = following
            fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
        finally:
            os.close(directory)
        with os.fdopen(fd, 'rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ValueError('log must be a regular file')
            stream.seek(offset)
            data = stream.read(limit)
        text, state = _clean_log(data, state)
        return dict(text=text, next_offset=offset + len(data), available=True, state=state)
    except FileNotFoundError:
        return dict(text='', next_offset=offset, available=False, state=state)


def manual_resolve(root, cid, audit):
    """Resolve only after independent inspection; never stop/adopt/replay jobs.

    The human/firstmate audit is needed because a killed observer cannot prove
    its last process table contains every descendant ever spawned.
    """
    from .campaign_supervisor import alive
    from . import process_worker
    required = {'reviewer', 'process_inspection', 'resource_inspection', 'receipt_inspection'}
    if not isinstance(audit, dict) or set(audit) != required or any(
            not isinstance(value, str) or len(value.strip()) < 12 for value in audit.values()):
        raise ValueError('explicit reviewer, process/resource inspection and receipt audit required')
    campaign = detail(root, cid)
    if campaign['preview'].get('kind') == 'physical':
        raise ValueError('physical recovery requires native identity and reservation closure; generic process audit cannot release it')
    if campaign['status'] != 'INTERRUPTED' or alive(campaign['owner']):
        raise ValueError('manual recovery requires an interrupted, stopped supervisor')
    executor = Path(campaign['root']) / 'workdir/campaigns' / cid / 'executor.json'
    run_history._no_symlinks(executor)
    if executor.exists() and alive(json.loads(executor.read_text())):
        raise ValueError('campaign executor still alive; resource hold retained')
    table = process_worker.processes()
    for job in campaign['jobs']:
        evidence = Path(job['log_path']).parent / 'ownership.json'
        run_history._no_symlinks(evidence)
        if evidence.exists():
            if evidence.stat().st_size > 1024 * 1024:
                raise ValueError('oversized ownership evidence')
            record = json.loads(evidence.read_text())
            if record['boot'] == Path('/proc/sys/kernel/random/boot_id').read_text().strip():
                for pid, start in record['owned'].items():
                    row = table.get(int(pid))
                    if row and row[1] == start and row[2] != 'Z':
                        raise ValueError(f'owned process {pid} still alive; resource hold retained')
    with campaign_store.Store(run_history.database_path(Path(root))) as store:
        with store.db:
            store.db.execute('BEGIN IMMEDIATE')
            store.db.execute('INSERT INTO campaign_resolutions VALUES(?,?,?)', (cid, time.time(), json.dumps(audit)))
            store.db.execute("UPDATE campaigns SET status='INTERRUPTED',result=COALESCE(result,'UNKNOWN'),hold=0 WHERE id=?", (cid,))
    # Deliberately no dispatcher launch: recovery does not replay or resume.


def resolve_external_run(root, run_id, audit):
    """Audit one original interrupted external recorder row without rewriting it.

    No process ownership was established by this runner for historical external
    rows; independent process/resource/receipt inspection is mandatory evidence.
    """
    required = {'reviewer', 'process_inspection', 'resource_inspection', 'receipt_inspection'}
    if not isinstance(audit, dict) or set(audit) != required or any(
            not isinstance(value, str) or len(value.strip()) < 12 for value in audit.values()):
        raise ValueError('explicit reviewer, process/resource inspection and receipt audit required')
    with campaign_store.Store(run_history.database_path(Path(root))) as store:
        with store.db:
            store.db.execute('BEGIN IMMEDIATE')
            row = store.db.execute('SELECT * FROM runs WHERE id=?', (run_id,)).fetchone()
            if row is None or row['finished'] is not None:
                raise ValueError('exact unfinished original run required')
            digest = _hash(dict(row))
            previous = store.db.execute('SELECT original_sha256,audit FROM external_run_resolutions WHERE run_id=?', (run_id,)).fetchone()
            encoded = json.dumps(audit, sort_keys=True)
            if previous:
                if tuple(previous) != (digest, encoded):
                    raise ValueError('conflicting external recovery audit')
                return
            store.db.execute('INSERT INTO external_run_resolutions VALUES(?,?,?,?)', (run_id,digest,time.time(),encoded))


class CampaignClient:
    """Dashboard facade; constructing/reading this object never starts a tool."""
    def __init__(self, root, python=None):
        self.root, self.python = Path(root), python

    def preview(self, entry_ids=None, *, areas=None, levels=None):
        return preview(self.root, entry_ids, areas=areas, levels=levels, python=self.python)

    def physical_actions(self):
        from . import physical_actions
        return physical_actions.actions()

    def physical_preview(self, action_id, binding_path):
        from . import physical_actions
        return physical_actions.preview(self.root, action_id, binding_path)

    def physical_submit(self, approved, *, request_id=None):
        from . import physical_admission, physical_service
        if Path(approved['root']).resolve() != self.root.resolve():
            raise ValueError('physical preview belongs to another checkout')
        cid = physical_admission.submit(approved, request_id or uuid.uuid4().hex,
                                        service_factory=physical_service.Service)
        with campaign_store.Store(run_history.database_path(self.root), readonly=True) as store:
            state = store.db.execute('SELECT status FROM campaigns WHERE id=?', (cid,)).fetchone()[0]
        if state == 'QUEUED':
            _launch(self.root, approved['python'])
        return cid

    def physical_recovery_preview(self, cid):
        from . import physical_recovery
        preview = physical_recovery.preview(run_history.database_path(self.root), cid)
        if Path(preview['root']).resolve() != self.root.resolve():
            raise ValueError('physical recovery belongs to another checkout')
        return preview

    def physical_recover(self, approved_recovery, audit):
        from . import physical_recovery
        if Path(approved_recovery['root']).resolve() != self.root.resolve():
            raise ValueError('physical recovery belongs to another checkout')
        return physical_recovery.release(run_history.database_path(self.root), approved_recovery, audit)

    def submit(self, approved, *, request_id=None):
        return submit(approved, request_id=request_id)

    def list_campaigns(self):
        return campaigns(self.root)

    def detail(self, cid):
        return detail(self.root, cid)

    def control(self, cid, action):
        return control(self.root, cid, action)

    def retry_preview(self, cid):
        return retry_failed(self.root, cid)

    def refresh(self, cid):
        return refresh(self.root, cid)

    def reapprove(self, cid, approved):
        return approve(self.root, cid, approved)

    def log(self, cid, job_id, offset=0, limit=65536, state=None):
        return read_log(self.root, cid, job_id, offset, limit, state)
