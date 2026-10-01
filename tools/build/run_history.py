"""Machine-local run metadata; no build artifacts or git-tracked database."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from contextvars import ContextVar
import json
import math
import os
from pathlib import Path
import sqlite3
import statistics
import subprocess
import time
import uuid

TERMINAL = frozenset({"PASS", "FAIL", "SKIPPED", "TIMEOUT", "CANCELLED", "INTERRUPTED", "INCOMPLETE"})
APPLICATION_ID = 0x4E324152  # N2AR; refuse adoption of an unrelated SQLite file.
CURRENT = ContextVar("recorded_run", default=None)


class RecordingError(RuntimeError):
    """Fix recording and recover the retained result before considering a rerun."""


def revision(root: Path) -> str:
    result = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                            capture_output=True, text=True, check=True, timeout=5)
    return result.stdout.strip()


def database_path(root: Path, explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit
    return Path(os.environ["N2A_RUN_DB"]) if "N2A_RUN_DB" in os.environ else default_path(root)


def _receipt(path: Path, data: dict) -> None:
    _no_symlinks(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".pending")
    with temporary.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, allow_nan=False, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def child_environment() -> dict[str, str]:
    session = CURRENT.get()
    return {} if session is None else {"N2A_RUN_CONTEXT": json.dumps(session)}


def call_step(name: str, action, *, classify=None):
    """Persist step evidence before allowing the next named stage to start."""
    session = CURRENT.get()
    if session is None and "N2A_RUN_CONTEXT" in os.environ:
        session = json.loads(os.environ["N2A_RUN_CONTEXT"])
    if session is None:
        return action()  # Internal unit calls; public build supplies the context.
    started = datetime.now(timezone.utc)
    begin = time.monotonic()
    store = None
    try:
        store = History(Path(session["database"]))
        ordinal = store.start_step(session["run_id"], name, now=started)
    except (OSError, ValueError, sqlite3.Error) as error:
        if store is not None:
            store.close()
        raise RecordingError(f"stage {name} not started: repair recording ({error})") from error
    failure = None
    try:
        code = action()
        result = "PASS" if code in (None, 0) else "TIMEOUT" if code == 124 else "FAIL"
        if classify is not None:
            result = classify(code)
            if result not in TERMINAL:
                raise ValueError('invalid terminal step classification')
    except BaseException as error:
        failure = error
        code = getattr(error, "returncode", None)
        if not isinstance(code, int):
            code = None
        result = ("CANCELLED" if isinstance(error, KeyboardInterrupt) else
                  "TIMEOUT" if isinstance(error, subprocess.TimeoutExpired) else "FAIL")
    finished = datetime.now(timezone.utc)
    elapsed = time.monotonic() - begin
    receipt = dict(run_id=session["run_id"], ordinal=ordinal, name=name,
                   started=timestamp(started), finished=timestamp(finished),
                   result=result, duration=elapsed, returncode=code)
    step_path = Path(session["receipt"]).with_suffix(f".step-{ordinal:04d}.json")
    try:
        _receipt(step_path, receipt)
        store.finish_step(session["run_id"], ordinal, result, elapsed, code, now=finished)
    except (OSError, ValueError, sqlite3.Error) as error:
        raise RecordingError(f"stage {name} result {result} rc={code}; repair recording and recover {step_path} ({error})") from error
    finally:
        store.close()
    if failure is not None:
        raise failure
    return code


def record_action(root: Path, entry: str, metadata: dict, action, *, classify=None) -> int:
    """Record one existing command without changing its correctness oracle.

    Public integration initially records whole-action cost; it does not invent
    compile/test components. The store's named-step API serves instrumented tools.
    """
    begin = time.monotonic()
    started = datetime.now(timezone.utc)
    store = None
    try:
        path = database_path(root)
        store = History(path)
        head = revision(root)
        # Requested tool paths are not resolved binary/version identities.
        # Callers without a fully established comparison key stay unpooled.
        profile = metadata.get("execution_profile", "unknown")
        rid = store.start(entry, profile, head, metadata=metadata, now=started)
        receipt_path = root / "workdir" / "run-history" / f"{rid}.json"
        # A writable fallback receipt must exist before invoking the tool.
        base = dict(run_id=rid, entry=entry, profile=profile, revision=head,
                    cache="unknown", started=timestamp(started), metadata=metadata)
        _receipt(receipt_path, base | {"result": "RUNNING"})
    except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
        if store is not None:
            store.close()
        raise RecordingError(f"run not started: repair run recording ({error})") from error
    failure = None
    token = CURRENT.set(dict(database=str(path), run_id=rid, receipt=str(receipt_path)))
    try:
        code = action()
        result = ("PASS" if code == 0 else "TIMEOUT" if code == 124 else
                  "INCOMPLETE" if code == 75 else "FAIL")
        if classify is not None:
            result = classify(code)
            if result not in TERMINAL:
                raise ValueError("invalid classified result")
    except BaseException as error:
        failure = error
        code = 75 if isinstance(error, RecordingError) else None
        result = ("CANCELLED" if isinstance(error, KeyboardInterrupt) else
                  "INCOMPLETE" if isinstance(error, RecordingError) else "FAIL")
    finally:
        CURRENT.reset(token)
    elapsed = time.monotonic() - begin
    finished = datetime.now(timezone.utc)
    receipt = base | dict(result=result, returncode=code, duration=elapsed,
                          finished=timestamp(finished))
    if result in {"TIMEOUT", "CANCELLED"}:
        receipt["parent_confirmed_termination"] = True
    try:
        # Persist the parent outcome before even querying the database: the
        # query itself can fail after a child was successfully terminated.
        _receipt(receipt_path, receipt)
        if result in {"TIMEOUT", "CANCELLED"}:
            # The execution adapter returns only after terminating/reaping its
            # owned child. A killed child cannot write its terminal step receipt.
            # Preserve unknown component cost rather than deriving it from total.
            for step in store.db.execute("SELECT * FROM steps WHERE run_id=? AND result='RUNNING'", (rid,)).fetchall():
                terminal = dict(step) | dict(finished=timestamp(finished), duration=None,
                                            result=result, returncode=None,
                                            reason="parent-confirmed termination; stage duration unavailable")
                _receipt(receipt_path.with_suffix(f".step-{step['ordinal']:04d}.json"), terminal)
                store.finish_step(rid, step["ordinal"], result, None, None, now=finished)
        store.finish(rid, result, elapsed, code, now=finished)
    except (OSError, ValueError, sqlite3.Error) as error:
        raise RecordingError(
            f"tool result {result} rc={code}; recording failed ({error}). "
            f"Repair database and recover {receipt_path}; do not blindly rerun.") from error
    finally:
        store.close()
    if failure is not None:
        raise failure
    return code


def recover_receipt(path: Path, database: Path) -> str:
    """Apply a terminal receipt to its original run; never invoke its command."""
    _no_symlinks(path)
    if path.stat().st_size > 1024 * 1024:
        raise ValueError("receipt exceeds 1 MiB")
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("result") not in TERMINAL:
        raise ValueError("no terminal evidence: investigate original operation, do not guess")
    with History(database) as store:
        existing = store.db.execute("SELECT * FROM runs WHERE id=?", (record["run_id"],)).fetchone()
        if existing is None:
            raise ValueError("original run missing: restore database before recovery")
        for field in ("entry", "profile", "revision", "cache", "started"):
            if existing[field] != record[field]:
                raise ValueError(f"receipt identity mismatch: {field}")
        for step_path in sorted(path.parent.glob(path.stem + ".step-*.json")):
            _no_symlinks(step_path)
            if step_path.stat().st_size > 1024 * 1024:
                raise ValueError("step receipt exceeds 1 MiB")
            step = json.loads(step_path.read_text(encoding="utf-8"))
            original = store.db.execute("SELECT * FROM steps WHERE run_id=? AND ordinal=?",
                                        (record["run_id"], step["ordinal"])).fetchone()
            if (step["run_id"] != record["run_id"] or original is None
                    or original["name"] != step["name"] or original["started"] != step["started"]):
                raise ValueError("step receipt identity mismatch")
            store.finish_step(record["run_id"], step["ordinal"], step["result"],
                              step["duration"], step["returncode"],
                              now=datetime.fromisoformat(step["finished"]))
        if (record.get("parent_confirmed_termination") is True
                and record["result"] in {"TIMEOUT", "CANCELLED"}):
            # A query/step write may have failed before step receipts existed.
            # The durable parent receipt establishes termination, not duration.
            active = store.db.execute(
                "SELECT ordinal FROM steps WHERE run_id=? AND result='RUNNING'",
                (record["run_id"],)).fetchall()
            for step in active:
                store.finish_step(record["run_id"], step["ordinal"], record["result"],
                                  None, None, now=datetime.fromisoformat(record["finished"]))
        store.finish(record["run_id"], record["result"], record["duration"], record["returncode"],
                     now=datetime.fromisoformat(record["finished"]))
    return record["run_id"]


def main() -> int:
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path)
    actions = parser.add_subparsers(dest="action", required=True)
    recovery = actions.add_parser("recover", help="apply retained result, never rerun the tool")
    recovery.add_argument("receipt", type=Path)
    showing = actions.add_parser("show", help="read completed history only")
    showing.add_argument("entry")
    actions.add_parser("prune", help="retain 90-day details plus long-term daily aggregates")
    args = parser.parse_args()
    path = database_path(Path(__file__).resolve().parents[2], args.database)
    try:
        if args.action == "recover":
            print(recover_receipt(args.receipt.absolute(), path))
        else:
            with History(path, readonly=args.action == "show") as store:
                value = store.completed(args.entry) if args.action == "show" else {"pruned": store.prune()}
                print(json.dumps(value, indent=2))
        return 0
    except (OSError, ValueError, KeyError, sqlite3.Error) as error:
        print(f"run history: {error}")
        return 75


SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
 id TEXT PRIMARY KEY, entry TEXT NOT NULL, profile TEXT NOT NULL,
 cache TEXT NOT NULL, revision TEXT NOT NULL, started TEXT NOT NULL,
 finished TEXT, duration REAL, result TEXT NOT NULL, returncode INTEGER,
 metadata TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS runs_lookup ON runs(entry, finished);
CREATE TABLE IF NOT EXISTS steps (
 run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
 ordinal INTEGER NOT NULL, name TEXT NOT NULL, started TEXT NOT NULL,
 finished TEXT, duration REAL, result TEXT NOT NULL, returncode INTEGER,
 PRIMARY KEY(run_id, ordinal)
);
CREATE TABLE IF NOT EXISTS daily (
 day TEXT NOT NULL, entry TEXT NOT NULL, profile TEXT NOT NULL,
 cache TEXT NOT NULL, revision TEXT NOT NULL, result TEXT NOT NULL,
 count INTEGER NOT NULL, total REAL NOT NULL, minimum REAL NOT NULL,
 maximum REAL NOT NULL,
 PRIMARY KEY(day, entry, profile, cache, revision, result)
);
CREATE TABLE IF NOT EXISTS qualifications (
 run_id TEXT PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
 profile TEXT NOT NULL, cache TEXT NOT NULL, duration REAL NOT NULL,
 evidence_sha256 TEXT NOT NULL, audit TEXT NOT NULL, recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS qualified_daily (
 day TEXT NOT NULL, entry TEXT NOT NULL, profile TEXT NOT NULL,
 cache TEXT NOT NULL, revision TEXT NOT NULL, result TEXT NOT NULL,
 count INTEGER NOT NULL, total REAL NOT NULL, minimum REAL NOT NULL,
 maximum REAL NOT NULL,
 PRIMARY KEY(day, entry, profile, cache, revision, result)
);
"""


def timestamp(value: datetime | None = None) -> str:
    value = value or datetime.now(timezone.utc)
    if value.tzinfo is None:
        raise ValueError("timezone-aware timestamp required")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def duration(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError("duration must be finite nonnegative seconds")
    return float(value)


def default_path(root: Path) -> Path:
    """Linked issue worktrees use the main checkout's sibling sql-db directory."""
    result = subprocess.run(
        ["git", "-C", str(root), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True, text=True, check=True, timeout=5)
    common = Path(result.stdout.strip()).resolve()
    if common.name != ".git":
        raise ValueError("nonstandard git common directory: explicit history path required")
    return common.parent.parent / "sql-db" / "nand2anything-runs.sqlite3"


def _no_symlinks(path: Path) -> None:
    if not path.is_absolute():
        raise ValueError("history database path must be absolute")
    for part in (path, *path.parents):
        if part.is_symlink():
            raise ValueError("history database symlink refused")


class History:
    """Transactions fail closed; callers must not launch on recording failure.

    A terminal receipt can be replayed idempotently to finish an existing run.
    This class never executes tools, retries actions or invents interrupted results.
    """

    def __init__(self, path: Path, *, readonly: bool = False):
        self.path = Path(path)
        _no_symlinks(self.path)
        if not readonly:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        uri = self.path.as_uri() + ("?mode=ro" if readonly else "?mode=rwc")
        self.db = sqlite3.connect(uri, uri=True, timeout=5)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA foreign_keys=ON")
            if not readonly:
                self.db.execute("BEGIN IMMEDIATE")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            application = self.db.execute("PRAGMA application_id").fetchone()[0]
            tables = self.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if application != APPLICATION_ID and (application != 0 or tables or version):
                raise ValueError("not a nand2anything run-history database")
            if version not in ((1, 2) if readonly else (0, 1, 2)):
                raise ValueError(f"unsupported run history schema {version}")
            if not readonly:
                # executescript implicitly commits: use individual statements so
                # schema plus application/version identity become visible together.
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        self.db.execute(statement)
                self.db.execute(f"PRAGMA application_id={APPLICATION_ID}")
                self.db.execute("PRAGMA user_version=2")
                self.db.commit()
                # SQLite can return BUSY immediately when changing journal mode,
                # even with busy_timeout set. Retry only this idempotent metadata
                # transition, never a tool action, within one bounded deadline.
                deadline = time.monotonic() + 5
                while True:
                    try:
                        self.db.execute("PRAGMA journal_mode=WAL")
                        break
                    except sqlite3.OperationalError as error:
                        if (getattr(error, "sqlite_errorcode", None) not in
                                (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)
                                or time.monotonic() >= deadline):
                            raise
                        time.sleep(0.01)
                self.db.execute("PRAGMA synchronous=FULL")
        except BaseException:
            self.db.close()
            raise

    def close(self) -> None:
        self.db.close()

    def annotate_qualification(self, run_id, *, profile, elapsed, evidence_sha256, audit, now=None):
        """Store an explicit reviewed audit without rewriting original run facts.

        The caller must verify retained evidence and the adapter audit first.
        This storage API validates linkage/shape, not engineering correctness.
        Conflicting annotations require investigation, never silent replacement.
        """
        if not isinstance(profile, str) or not profile.strip() or profile == 'unknown':
            raise ValueError('qualified profile required')
        if (not isinstance(evidence_sha256, str) or len(evidence_sha256) != 64
                or any(c not in '0123456789abcdef' for c in evidence_sha256)):
            raise ValueError('verified evidence digest required')
        required = {'review', 'source', 'inputs', 'tools', 'resources', 'clean_build'}
        if (not isinstance(audit, dict) or set(audit) != required
                or any(not isinstance(v, str) or not v.strip() for v in audit.values())):
            raise ValueError('complete reviewed qualification audit required')
        elapsed = duration(elapsed)
        encoded = json.dumps(audit, sort_keys=True, allow_nan=False)
        values = (profile, 'clean', elapsed, evidence_sha256, encoded)
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            row = self.db.execute('SELECT result,finished FROM runs WHERE id=?', (run_id,)).fetchone()
            if row is None or row['finished'] is None or row['result'] not in ('PASS', 'FAIL'):
                raise ValueError('completed qualifying run required')
            previous = self.db.execute('SELECT profile,cache,duration,evidence_sha256,audit '
                                       'FROM qualifications WHERE run_id=?', (run_id,)).fetchone()
            if previous is not None:
                if tuple(previous) != values:
                    raise ValueError('conflicting qualification annotation')
                return
            self.db.execute('INSERT INTO qualifications VALUES (?,?,?,?,?,?,?)',
                            (run_id, *values, timestamp(now)))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def start(self, entry: str, profile: str, revision: str, *, cache: str = "unknown",
              metadata: dict | None = None, now: datetime | None = None) -> str:
        if not all(isinstance(x, str) and x for x in (entry, profile, revision)):
            raise ValueError("entry/profile/revision identities are required")
        if cache not in {"clean", "cached", "unknown"}:
            raise ValueError("invalid cache state")
        raw = json.dumps(metadata or {}, allow_nan=False, sort_keys=True)
        run_id = uuid.uuid4().hex
        with self.db:
            self.db.execute("INSERT INTO runs VALUES (?,?,?,?,?,?,NULL,NULL,'RUNNING',NULL,?)",
                            (run_id, entry, profile, cache, revision, timestamp(now), raw))
        return run_id

    def start_step(self, run_id: str, name: str, *, now: datetime | None = None) -> int:
        if not isinstance(name, str) or not name:
            raise ValueError("named stage required")
        with self.db:
            # Acquire a write reservation before reading the next sequence number.
            self.db.execute("UPDATE runs SET result=result WHERE id=?", (run_id,))
            run = self.db.execute("SELECT result FROM runs WHERE id=?", (run_id,)).fetchone()
            if run is None or run[0] != "RUNNING":
                raise ValueError("step requires an active recorded run")
            if self.db.execute("SELECT 1 FROM steps WHERE run_id=? AND result='RUNNING'", (run_id,)).fetchone():
                raise ValueError("previous step is still active")
            ordinal = self.db.execute("SELECT coalesce(max(ordinal),0)+1 FROM steps WHERE run_id=?", (run_id,)).fetchone()[0]
            self.db.execute("INSERT INTO steps VALUES (?,?,?,?,NULL,NULL,'RUNNING',NULL)",
                            (run_id, ordinal, name, timestamp(now)))
        return ordinal

    def finish_step(self, run_id: str, ordinal: int, result: str, elapsed: float,
                    returncode: int | None, *, now: datetime | None = None) -> None:
        self._finish("steps", (run_id, ordinal), result, elapsed, returncode, now)

    def finish(self, run_id: str, result: str, elapsed: float, returncode: int | None,
               *, now: datetime | None = None) -> None:
        self._finish("runs", (run_id,), result, elapsed, returncode, now)

    def _finish(self, table, key, result, elapsed, returncode, now):
        if result not in TERMINAL:
            raise ValueError("terminal result required")
        if not (table == "steps" and elapsed is None and result in {"TIMEOUT", "CANCELLED", "INTERRUPTED"}):
            elapsed = duration(elapsed)
        if returncode is not None and (isinstance(returncode, bool) or not isinstance(returncode, int)):
            raise ValueError("returncode must be integer or null")
        where = "id=?" if table == "runs" else "run_id=? AND ordinal=?"
        finished = timestamp(now)
        with self.db:
            self.db.execute(f"UPDATE {table} SET result=result WHERE {where}", key)
            row = self.db.execute(f"SELECT * FROM {table} WHERE {where}", key).fetchone()
            if row is None:
                raise ValueError("unknown recorded identity")
            if row["result"] != "RUNNING":
                if (row["result"], row["duration"], row["returncode"]) == (result, elapsed, returncode):
                    return  # Retained receipt already applied; never rerun the tool.
                raise ValueError("conflicting terminal receipt")
            if finished < row["started"]:
                raise ValueError("finish precedes start")
            if table == "runs" and self.db.execute(
                    "SELECT 1 FROM steps WHERE run_id=? AND result='RUNNING'", key).fetchone():
                raise ValueError("finish active steps before their run")
            self.db.execute(f"UPDATE {table} SET finished=?,duration=?,result=?,returncode=? WHERE {where}",
                            (finished, elapsed, result, returncode, *key))

    def prune(self, *, now: datetime | None = None) -> int:
        """Fold terminal details older than 90 days into daily groups atomically."""
        cutoff = timestamp((now or datetime.now(timezone.utc)) - timedelta(days=90))
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            qualified = self.db.execute('''SELECT substr(r.finished,1,10),r.entry,q.profile,q.cache,
                r.revision,r.result,count(*),sum(q.duration),min(q.duration),max(q.duration)
                FROM runs r JOIN qualifications q ON q.run_id=r.id
                WHERE r.finished < ? GROUP BY 1,2,3,4,5,6''', (cutoff,)).fetchall()
            for group in qualified:
                self.db.execute('''INSERT INTO qualified_daily VALUES (?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(day,entry,profile,cache,revision,result) DO UPDATE SET
                    count=qualified_daily.count+excluded.count,total=qualified_daily.total+excluded.total,
                    minimum=min(qualified_daily.minimum,excluded.minimum),
                    maximum=max(qualified_daily.maximum,excluded.maximum)''', tuple(group))
            groups = self.db.execute("""SELECT substr(finished,1,10),entry,profile,cache,revision,result,
                count(*),sum(duration),min(duration),max(duration) FROM runs
                WHERE finished < ? GROUP BY 1,2,3,4,5,6""", (cutoff,)).fetchall()
            for group in groups:
                self.db.execute("""INSERT INTO daily VALUES (?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(day,entry,profile,cache,revision,result) DO UPDATE SET
                    count=daily.count+excluded.count,total=daily.total+excluded.total,
                    minimum=min(daily.minimum,excluded.minimum),
                    maximum=max(daily.maximum,excluded.maximum)""", tuple(group))
            deleted = self.db.execute("DELETE FROM runs WHERE finished < ?", (cutoff,)).rowcount
            if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='campaign_daily'").fetchone():
                physical_claims = bool(self.db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='physical_resource_claims'").fetchone())
                claim_guard = (" AND NOT EXISTS (SELECT 1 FROM physical_resource_claims p "
                               "WHERE p.campaign_id=campaigns.id AND p.state!='RELEASED')"
                               if physical_claims else '')
                rows = self.db.execute("SELECT * FROM campaigns WHERE finished < ? AND hold=0 AND status IN ('COMPLETED','CANCELLED')" + claim_guard,
                    (datetime.fromisoformat(cutoff).timestamp(),)).fetchall()
                for row in rows:
                    elapsed = max(0, row['finished'] - row['started']) if row['started'] else 0
                    day = datetime.fromtimestamp(row['finished'], timezone.utc).date().isoformat()
                    self.db.execute('''INSERT INTO campaign_daily VALUES (?,?,?,?,?,?,?)
                        ON CONFLICT(day,preview_sha256,result) DO UPDATE SET
                        count=campaign_daily.count+1,total=campaign_daily.total+excluded.total,
                        minimum=min(campaign_daily.minimum,excluded.minimum),
                        maximum=max(campaign_daily.maximum,excluded.maximum)''',
                        (day, json.loads(row['preview'])['id'], row['result'], 1, elapsed, elapsed, elapsed))
                    self.db.execute('DELETE FROM campaign_jobs WHERE campaign_id=?', (row['id'],))
                    if physical_claims:
                        self.db.execute("DELETE FROM physical_resource_claims WHERE campaign_id=? AND state='RELEASED'",
                                        (row['id'],))
                    if self.db.execute("SELECT 1 FROM sqlite_master WHERE name='physical_reservations'").fetchone():
                        self.db.execute('DELETE FROM physical_reservations WHERE campaign_id=?', (row['id'],))
                    self.db.execute('DELETE FROM campaigns WHERE id=?', (row['id'],))
        return deleted

    def completed(self, entry: str, *, now: datetime | None = None) -> dict:
        cutoff = timestamp((now or datetime.now(timezone.utc)) - timedelta(days=90))
        rows = [dict(row) for row in self.db.execute(
            "SELECT * FROM runs WHERE entry=? AND finished>=? ORDER BY finished,id", (entry, cutoff))]
        groups = {}
        for row in rows:
            # Unknown cache/profile must never imply measured comparability.
            key = (row["profile"], row["cache"], row["revision"], row["result"],
                   row["id"] if row["cache"] == "unknown" or row["profile"] == "unknown" else "")
            groups.setdefault(key, []).append(row["duration"])
        return dict(latest=rows[-1] if rows else None, history=rows,
                    groups=[dict(profile=k[0], cache=k[1], revision=k[2], result=k[3],
                                 count=len(v), median=statistics.median(v), minimum=min(v), maximum=max(v))
                            for k, v in groups.items()])


if __name__ == "__main__":
    raise SystemExit(main())
