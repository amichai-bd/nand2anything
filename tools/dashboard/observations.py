"""Explicit bounded evidence-history import; never executes tests or commits files."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import tempfile

MAX_RECORDS = 4096
MAX_PER_GATE = 32
RESULTS = ('PASS', 'FAIL', 'TIMEOUT', 'incomplete', 'unknown')


def text(value, limit=2048):
    return isinstance(value, str) and 0 < len(value) <= limit and all(c.isprintable() or c == '\n' for c in value)


def number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:
        return False


def utc(value):
    if not isinstance(value, str):raise ValueError('timestamp requires UTC')
    stamp=datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.utcoffset() is None or stamp.utcoffset().total_seconds()!=0:
        raise ValueError('timestamp requires UTC')
    return stamp


def validate(record):
    if not isinstance(record, dict):
        raise ValueError('observation must be an object')
    r = dict(record)
    required = ('id', 'revision', 'evidence', 'evidence_sha256', 'command', 'scope')
    if any(not text(r.get(k)) for k in required):
        raise ValueError('missing/bounded provenance text')
    if not re.fullmatch(r'[0-9a-f]{40}', r['revision']) or not re.fullmatch(r'[0-9a-f]{64}', r['evidence_sha256']):
        raise ValueError('exact revision/evidence hashes required')
    if r.get('observed_at') is not None:
        utc(r['observed_at'])
    costs = [r.get(k) for k in ('total_s', 'build_s', 'execution_s')]
    if any(v is not None and not number(v) for v in costs):
        raise ValueError('costs must be finite nonnegative seconds or null')
    if costs[0] is not None and sum(v or 0 for v in costs[1:]) > costs[0]:
        raise ValueError('components exceed wall time')
    if 'run_id' not in r:  # A run-ID-less curated import is not retroactive result proof.
        if r.get('observed_at') is None or all(v is None for v in costs):
            raise ValueError('invalid run-ID-less observation')
        r.update(run_id='import-' + r['evidence_sha256'][:16], result='unknown',
                 cache='unknown', tool_profile='unknown', recorded_at=r['observed_at'], metrics={})
    allowed = set(required) | {'run_id','result','cache','tool_profile','recorded_at','observed_at',
                               'metrics','total_s','build_s','execution_s','command_provenance'}
    if set(r)-allowed or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}', r['run_id']):
        raise ValueError('unknown fields or invalid run ID')
    if r.get('result') not in RESULTS or r.get('cache') not in ('cold','warm','unknown'):
        raise ValueError('invalid result/cache')
    if not text(r.get('tool_profile'), 256):
        raise ValueError('missing tool profile')
    utc(r.get('recorded_at'))
    metrics = r.get('metrics', {})
    if not isinstance(metrics, dict) or len(metrics)>16 or any(not re.fullmatch(r'[a-z][a-z0-9_]{0,47}', k) or not number(v) for k,v in metrics.items()):
        raise ValueError('invalid bounded numeric metrics')
    for k in ('command_provenance',):
        if k in r and not text(r[k]):raise ValueError('invalid provenance')
    # Publication is explicit and curated. Refuse common private absolute paths;
    # do not pretend arbitrary free text can be automatically privacy-reviewed.
    for value in r.values():
        if isinstance(value,str) and any(p in value for p in ('/home/','/Users/','/mnt/','Bearer ','PRIVATE KEY')):
            raise ValueError('private path/credential marker: sanitize metadata')
    return r


def normalize(records):
    if not isinstance(records,list) or len(records)>MAX_RECORDS:
        raise ValueError('history limit4096 exceeded')
    result=[];seen=set();counts=defaultdict(int)
    for record in records:
        r=validate(record);key=(r['id'],r['run_id'])
        if key in seen:raise ValueError('duplicate gate/run identity')
        seen.add(key);counts[r['id']]+=1
        if counts[r['id']]>MAX_PER_GATE:raise ValueError('per-gate history limit32 exceeded; curate explicitly')
        result.append(r)
    return result


def append(records, record):
    old=normalize(records);new=validate(record)
    for r in old:
        if (r['id'],r['run_id'])==(new['id'],new['run_id']):
            if r!=new:raise ValueError('conflicting run identity; no overwrite')
            return records,False
    normalize(old+[new])
    return records+[new],True


def summaries(records):
    groups=defaultdict(list)
    for r in records:
        # Unknown profile/cache cannot establish comparability: singleton only.
        profile=r.get('tool_profile','unknown');cache=r.get('cache','unknown')
        key=(profile,cache,r.get('result','unknown'),r.get('revision'),
             r.get('timing_scope', 'curated import'),
             r.get('run_id',r.get('evidence_sha256')) if 'unknown' in (profile,cache) else '')
        groups[key].append(r)
    result=[]
    for key,group in groups.items():
        values=[r['total_s'] for r in group if r.get('total_s') is not None]
        result.append(dict(profile=key[0],cache=key[1],result=key[2],revision=key[3],timing_scope=key[4],samples=len(values),
                           records=len(group),minimum=min(values) if values else None,
                           maximum=max(values) if values else None,median=statistics.median(values) if values else None))
    return result


def load(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size>1024*1024:
        raise ValueError('bounded regular JSON file required')
    return json.loads(path.read_text())


def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--record',required=True,type=Path,help='sanitized metadata JSON record')
    ap.add_argument('--evidence',required=True,type=Path,help='retained terminal result; hashed, never copied')
    ap.add_argument('--history',type=Path,default=Path('cfg/dashboard-observations.json'))
    ap.add_argument('--import-result',action='store_true',help='derive result/total only from supervisor JSON verdict, timed_out, elapsed_s')
    ap.add_argument('--write',action='store_true',help='explicit append; default validates/prints plan only')
    args=ap.parse_args(argv)
    try:
        record=load(args.record);evidence=args.evidence
        if evidence.is_symlink() or not evidence.is_file() or evidence.stat().st_size>16*1024*1024:
            raise ValueError('evidence must be regular and <=16MiB')
        raw=evidence.read_bytes();digest=hashlib.sha256(raw).hexdigest()
        if record.get('evidence_sha256',digest)!=digest:
            raise ValueError('evidence hash differs from supplied pin')
        record=dict(record,evidence_sha256=digest)
        if args.import_result:
            terminal=json.loads(raw)
            verdict=terminal.get('verdict')
            if verdict not in ('PASS','FAIL') or type(terminal.get('timed_out')) is not bool:
                raise ValueError('explicit terminal PASS/FAIL and timed_out required')
            record.update(result='TIMEOUT' if terminal['timed_out'] else verdict,total_s=terminal.get('elapsed_s'))
            if not number(record['total_s']):raise ValueError('measured elapsed_s required')
        records=load(args.history) if args.history.exists() else []
        original=args.history.read_bytes() if args.history.exists() else None
        updated,changed=append(records,record)
        encoded=(json.dumps(updated,indent=2)+'\n').encode()
        if len(encoded)>1024*1024:raise ValueError('history exceeds1MiB')
        if args.write and changed:
            # Never overwrite concurrent source edits; source commits remain manual.
            if (args.history.read_bytes() if args.history.exists() else None)!=original:
                raise ValueError('history changed concurrently')
            with tempfile.NamedTemporaryFile(dir=args.history.parent,delete=False) as f:
                temp=Path(f.name);f.write(encoded);f.flush();os.fsync(f.fileno())
            try:os.replace(temp,args.history)
            finally:temp.unlink(missing_ok=True)
        print(json.dumps(dict(action='append' if changed else 'duplicate-noop',written=args.write and changed,records=len(updated))))
        return 0
    except (OSError,ValueError,TypeError,KeyError) as exc:
        print(str(exc),file=__import__('sys').stderr);return 2


if __name__=='__main__':raise SystemExit(main())
