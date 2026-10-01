"""Bounded, read-only local worktree snapshots; no network or file contents."""

from datetime import datetime, timezone
import os
from pathlib import Path
import selectors
import subprocess
import time

from data import CollectionError


class LocalGit:
    """Drain only bounded stdout; never retain or display Git diagnostics."""

    def __init__(self, seconds=30, command_seconds=2, output_bytes=1024 * 1024):
        self.deadline = time.monotonic() + seconds
        self.command_seconds = command_seconds
        self.output_bytes = output_bytes

    def run(self, root, *args, deadline=None):
        end = min(
            self.deadline,
            deadline or self.deadline,
            time.monotonic() + self.command_seconds,
        )
        if time.monotonic() >= end:
            raise CollectionError("snapshot time budget exhausted")
        env = dict(
            os.environ,
            GIT_OPTIONAL_LOCKS="0",
            GIT_TERMINAL_PROMPT="0",
            GIT_NO_LAZY_FETCH="1",
        )
        # Do not inherit alternate index/repository selection from the launcher.
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
            env.pop(key, None)
        try:
            with subprocess.Popen(
                [
                    "git",
                    "--no-optional-locks",
                    "-c",
                    "core.fsmonitor=false",
                    "-c",
                    "core.untrackedCache=false",
                    "-C",
                    str(root),
                    *args,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                env=env,
            ) as proc:
                try:
                    result = bytearray()
                    with selectors.DefaultSelector() as selector:
                        selector.register(proc.stdout, selectors.EVENT_READ)
                        while True:
                            remaining = end - time.monotonic()
                            if remaining <= 0 or not selector.select(remaining):
                                raise CollectionError("Git command timed out")
                            chunk = os.read(
                                proc.stdout.fileno(),
                                min(65536, self.output_bytes + 1 - len(result)),
                            )
                            if not chunk:
                                break
                            result.extend(chunk)
                            if len(result) > self.output_bytes:
                                raise CollectionError("Git output limit exceeded")
                    proc.wait(timeout=max(0.001, end - time.monotonic()))
                    if proc.returncode:
                        raise CollectionError(
                            "Git command failed (path/ref/access unavailable)"
                        )
                    return bytes(result)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait()
        except subprocess.TimeoutExpired as exc:
            raise CollectionError("Git command timed out") from exc
        except OSError as exc:
            raise CollectionError("Git or worktree inaccessible") from exc


def decode(raw):
    return raw.decode("utf-8", errors="replace")


def parse_worktrees(raw):
    rows = []
    row = {}
    for token in raw.split(b"\0"):
        if not token:
            if row:
                rows.append(row)
                row = {}
            continue
        key, _, value = token.partition(b" ")
        row[decode(key)] = os.fsdecode(value) if key == b"worktree" else decode(value)
    if row:
        rows.append(row)
    if any("worktree" not in row for row in rows):
        raise CollectionError("invalid worktree listing")
    return rows


def parse_status(raw, limit=100):
    counts = dict(staged=0, unstaged=0, untracked=0, conflicts=0)
    files = []
    tokens = raw.split(b"\0")
    index = 0
    total = 0
    while index < len(tokens) - 1:
        token = tokens[index]
        index += 1
        if len(token) < 4 or token[2:3] != b" ":
            raise CollectionError("invalid Git status record")
        xy, path = decode(token[:2]), decode(token[3:])
        old = None
        if "R" in xy or "C" in xy:
            if index >= len(tokens) - 1:
                raise CollectionError("incomplete Git rename record")
            old = decode(tokens[index])
            index += 1
        if xy == "??":
            counts["untracked"] += 1
        elif xy in ("DD", "AU", "UD", "UA", "DU", "AA", "UU"):
            counts["conflicts"] += 1
        else:
            counts["staged"] += xy[0] != " "
            counts["unstaged"] += xy[1] != " "
        total += 1
        if len(files) < limit:
            files.append({"status": xy, "path": path, "from": old})
    if tokens[-1]:
        raise CollectionError("incomplete Git status output")
    return counts, files, total


def collect_worktrees(
    root, ref="origin/main", *, runner=None, max_worktrees=128, file_limit=100
):
    runner = runner or LocalGit()
    common = Path(
        os.fsdecode(
            runner.run(root, "rev-parse", "--path-format=absolute", "--git-common-dir")
        ).removesuffix("\n")
    ).resolve()
    records = parse_worktrees(runner.run(root, "worktree", "list", "--porcelain", "-z"))
    current = Path(root).resolve()
    # --root may point inside a checkout rather than its top directory.
    try:
        current = Path(
            os.fsdecode(runner.run(root, "rev-parse", "--show-toplevel")).removesuffix(
                "\n"
            )
        ).resolve()
    except CollectionError:
        pass
    # The first porcelain record is the main checkout; locations are relative to it.
    main_root = Path(records[0]["worktree"]) if records else Path(root)
    registered = [Path(r["worktree"]) for r in records]

    def location(path):
        if path == main_root:
            return "."
        if path.is_relative_to(main_root):
            return str(path.relative_to(main_root))
        return str(path)

    def nested(path):
        # Linked worktrees normally live under the main checkout; nesting means
        # living inside another linked worktree (for example a review snapshot).
        return any(
            other not in (path, main_root) and path.is_relative_to(other)
            for other in registered
        )

    rows, notes = [], []
    if len(records) > max_worktrees:
        notes.append(
            f"worktree limit: showing {max_worktrees}/{len(records)} registered worktrees"
        )
    for record in records[:max_worktrees]:
        path = Path(record["worktree"])
        head_id = record.get("HEAD", "")
        row = dict(
            path=str(path),
            location=location(path),
            nested=nested(path),
            current=path.resolve() == current,
            branch=record.get("branch", "").removeprefix("refs/heads/")
            or ("detached @ " + head_id[:12] if head_id else "detached"),
            head=record.get("HEAD"),
            locked=record.get("locked"),
            prunable=record.get("prunable"),
            bare="bare" in record,
            status="unknown",
            counts=None,
            files=[],
            file_total=None,
            upstream=None,
            upstream_divergence=None,
            base=ref,
            base_divergence=None,
            errors=[],
        )
        rows.append(row)
        row_end = time.monotonic() + 5

        def run(*args):
            return runner.run(path, *args, deadline=row_end)

        def attempt(label, fn):
            try:
                return fn()
            except (CollectionError, ValueError, OSError) as exc:
                row["errors"].append(
                    f"{label}: {'path inaccessible' if isinstance(exc, OSError) else exc}"
                )
                return None

        exists = attempt("path", path.exists)
        if exists is None:
            continue
        if not exists:
            row["status"] = "missing"
            row["errors"].append("registered path missing")
            continue
        if row["bare"]:
            row["errors"].append("bare repository has no working files")
            continue

        def identity():
            top = Path(
                os.fsdecode(run("rev-parse", "--show-toplevel")).removesuffix("\n")
            ).resolve()
            actual_common = Path(
                os.fsdecode(
                    run("rev-parse", "--path-format=absolute", "--git-common-dir")
                ).removesuffix("\n")
            ).resolve()
            if top != path.resolve() or actual_common != common:
                raise CollectionError(
                    "registered path is no longer this repository worktree"
                )
            return True

        if not attempt("identity", identity):
            continue
        status = attempt(
            "status",
            lambda: parse_status(
                run(
                    "status",
                    "--porcelain=v1",
                    "-z",
                    "--untracked-files=all",
                    "--ignore-submodules=none",
                ),
                file_limit,
            ),
        )
        if status is not None:
            row["counts"], row["files"], row["file_total"] = status
            row["status"] = (
                "conflicted"
                if row["counts"]["conflicts"]
                else ("dirty" if any(row["counts"].values()) else "clean")
            )
        head = attempt(
            "HEAD",
            lambda: decode(run("rev-parse", "--verify", "HEAD^{commit}")).strip(),
        )
        row["head"] = head
        if (
            head is None
            and record.get("branch")
            and set(record.get("HEAD", "0")) == {"0"}
        ):
            row["branch"] += " (unborn)"

        def upstream():
            output = run(
                "for-each-ref",
                "--format=%(refname)%00%(upstream)",
                "--",
                record["branch"],
            )
            for line in decode(output).splitlines():
                name, target = line.split("\0", 1)
                if name == record["branch"]:
                    return target or None
            return None

        if record.get("branch"):
            row["upstream"] = attempt("upstream", upstream)

        def divergence(target):
            oid = decode(
                run("rev-parse", "--verify", "--end-of-options", target + "^{commit}")
            ).strip()
            ahead, behind = map(
                int,
                run(
                    "rev-list", "--left-right", "--count", f"{head}...{oid}", "--"
                ).split(),
            )
            return {"ahead": ahead, "behind": behind}

        if head:
            row["base_divergence"] = attempt("base", lambda: divergence(ref))
            if row["upstream"]:
                row["upstream_divergence"] = attempt(
                    "upstream divergence", lambda: divergence(row["upstream"])
                )
    return {
        "rows": rows,
        "notes": notes,
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "partial": bool(notes or any(r["errors"] for r in rows)),
    }


def demo_worktrees():
    row = dict(
        path="/demo/nand2anything",
        location=".",
        nested=False,
        current=True,
        branch="main",
        head="a" * 40,
        locked=None,
        prunable=None,
        bare=False,
        status="clean",
        counts=dict(staged=0, unstaged=0, untracked=0, conflicts=0),
        files=[],
        file_total=0,
        upstream="refs/remotes/origin/main",
        upstream_divergence=dict(ahead=0, behind=0),
        base="origin/main",
        base_divergence=dict(ahead=0, behind=0),
        errors=[],
    )
    dirty = dict(
        row,
        path="/demo/nand2anything/worktrees/feature work",
        location="worktrees/feature work",
        current=False,
        branch="feature",
        status="dirty",
        counts=dict(staged=1, unstaged=1, untracked=1, conflicts=0),
        files=[
            dict(status="MM", path="tools/example.py", **{"from": None}),
            dict(status="??", path="new file.py", **{"from": None}),
        ],
        file_total=2,
        upstream=None,
        upstream_divergence=None,
        base_divergence=dict(ahead=2, behind=1),
        errors=[],
    )
    snapshot = dict(
        row,
        path="/demo/nand2anything/worktrees/feature work/workdir/review-b0b/snapshot",
        location="worktrees/feature work/workdir/review-b0b/snapshot",
        nested=True,
        current=False,
        branch="detached @ " + "b" * 12,
        head="b" * 40,
        upstream=None,
        upstream_divergence=None,
        base_divergence=dict(ahead=0, behind=3),
    )
    return {
        "rows": [row, dirty, snapshot],
        "notes": [],
        "partial": False,
        "collected_at": "2026-09-18T12:00:00+00:00",
    }
