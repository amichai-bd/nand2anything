"""Read-only collectors and deterministic dashboard metrics (UTC)."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import time
from urllib.parse import quote, urlparse

UTC = timezone.utc


def stamp(value):
    if not value:
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result.astimezone(UTC) if result.tzinfo else None
    except (ValueError, TypeError):
        return None


class CollectionError(RuntimeError):
    pass


class Runner:
    def __init__(self, seconds=120):
        self.deadline = time.monotonic() + seconds

    def run(self, args, cwd=None, payload=None):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise CollectionError(
                "Collection budget exhausted (120 s); reduce bounds and refresh"
            )
        try:
            proc = subprocess.run(
                args,
                cwd=cwd,
                input=payload,
                capture_output=True,
                timeout=min(15, remaining),
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise CollectionError(
                f"{args[0]} timed out; check connectivity and refresh"
            ) from exc
        except OSError as exc:
            raise CollectionError(f"{args[0]} unavailable; check installation") from exc
        if proc.returncode:
            # Do not echo subprocess diagnostics: they may include credential material.
            raise CollectionError(
                f"{args[0]} failed (exit {proc.returncode}); check auth/access, path or ref"
            )
        return proc.stdout


class GitHub:
    """Read-only GitHub REST/GraphQL access through existing `gh` authentication."""

    def __init__(self, project, runner, pages=3):
        parsed = urlparse(project)
        parts = parsed.path.strip("/").removesuffix(".git").split("/")
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or len(parts) != 2
            or not all(parts)
            or parsed.username
            or parsed.query
            or parsed.fragment
        ):
            raise CollectionError(
                "Project must be an HTTPS GitHub OWNER/REPO URL without credentials/query"
            )
        self.host = parsed.hostname
        self.owner, self.name = parts
        self.base = f"repos/{quote(self.owner, safe='')}/{quote(self.name, safe='')}"
        self.runner, self.pages = runner, pages
        self.notes = []

    def call(self, args):
        try:
            return json.loads(
                self.runner.run(["gh", "api", "--hostname", self.host, *args])
            )
        except (ValueError, UnicodeError) as exc:
            raise CollectionError("GitHub returned invalid JSON") from exc

    def get(self, endpoint):
        return self.call(["--method", "GET", self.base + endpoint])

    def listing(self, endpoint):
        rows = []
        for page in range(1, self.pages + 1):
            separator = "&" if "?" in endpoint else "?"
            batch = self.get(f"{endpoint}{separator}per_page=100&page={page}")
            if not isinstance(batch, list):
                raise CollectionError("GitHub returned an unexpected list response")
            rows.extend(batch)
            if len(batch) < 100:
                return rows
        self.notes.append(
            f"PARTIAL: {endpoint.split('?')[0]} reached {self.pages} pages"
        )
        return rows

    def closing_issues(self, number):
        """Issues the pull request's merge closes, as recorded by GitHub."""
        result = self.call(
            [
                "graphql",
                "-f",
                "query=" + CLOSING_QUERY,
                "-f",
                "owner=" + self.owner,
                "-f",
                "name=" + self.name,
                "-F",
                f"number={int(number)}",
            ]
        )
        try:
            refs = result["data"]["repository"]["pullRequest"][
                "closingIssuesReferences"
            ]
            nodes = refs["nodes"]
            if not isinstance(nodes, list):
                raise TypeError
        except (KeyError, TypeError) as exc:
            raise CollectionError(
                "GitHub returned an unexpected closing-issue response"
            ) from exc
        if refs.get("totalCount", 0) > len(nodes):
            self.notes.append(
                f"PARTIAL: closing issues for PR #{number} limited to {len(nodes)}"
            )
        return [
            {
                "id": node.get("id"),
                "number": node.get("number"),
                "created_at": node.get("createdAt"),
                "repo": (node.get("repository") or {}).get("nameWithOwner"),
            }
            for node in nodes
            if isinstance(node, dict) and node.get("id")
        ]


# Closing references are the GitHub analogue of "this change closes issue X";
# they include cross-repository issues, so each carries its own creation time.
CLOSING_QUERY = (
    "query($owner:String!,$name:String!,$number:Int!){"
    "repository(owner:$owner,name:$name){pullRequest(number:$number){"
    "closingIssuesReferences(first:100){totalCount "
    "nodes{id number createdAt repository{nameWithOwner}}}}}}"
)


def label_names(row):
    labels = row.get("labels")
    if not isinstance(labels, list):
        return []
    return [
        x["name"] if isinstance(x, dict) else x
        for x in labels
        if isinstance(x, str) or (isinstance(x, dict) and isinstance(x.get("name"), str))
    ]


def normalize(row, repo):
    """Stable dashboard record from a GitHub REST issue or pull request."""
    merged = row.get("merged_at")
    return {
        "id": row.get("node_id") or row.get("id"),
        "number": row["number"],
        "repo": repo,
        "title": row.get("title") or "",
        "state": "merged" if merged else row.get("state", "unknown"),
        "draft": bool(row.get("draft")),
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "closed_at": row.get("closed_at"),
        "merged_at": merged,
        "url": row.get("html_url"),
        "body": row.get("body"),
        "labels": label_names(row),
    }


def delivery_samples(prs, links):
    """One sample per global issue ID: earliest valid linked merge observed."""
    earliest = {}
    for pr in prs:
        merged = stamp(pr.get("merged_at"))
        if pr.get("state") != "merged" or merged is None:
            continue
        for issue in links.get(pr["number"], []):
            created = stamp(issue.get("created_at"))
            if created is None or merged < created:
                continue
            key = issue["id"]
            sample = {
                "issue": issue["number"],
                "repo": issue.get("repo"),
                "pr": pr["number"],
                "merged": merged.isoformat(),
                "hours": (merged - created).total_seconds() / 3600,
            }
            if key not in earliest or merged < stamp(earliest[key]["merged"]):
                earliest[key] = sample
    return sorted(earliest.values(), key=lambda x: x["merged"])


def collect_github(project, runner, pages, max_links):
    api = GitHub(project, runner, pages)
    repo = f"{api.owner}/{api.name}"
    # The REST issues list also returns pull requests; they are listed separately.
    issues = [
        normalize(x, repo)
        for x in api.listing("/issues?state=all&sort=updated&direction=desc")
        if "pull_request" not in x
    ]
    prs = [
        normalize(x, repo)
        for x in api.listing("/pulls?state=all&sort=updated&direction=desc")
    ]
    merged = [p for p in prs if p["state"] == "merged"]
    links = {p["number"]: api.closing_issues(p["number"]) for p in merged[:max_links]}
    if len(merged) > max_links:
        api.notes.append(
            f"PARTIAL: closing links checked for {max_links}/{len(merged)} merged PRs"
        )
    return {
        "issues": issues,
        "prs": prs,
        "samples": delivery_samples(prs, links),
        "notes": api.notes,
        "source": project,
        "coverage": f"{len(issues)} issues · {len(prs)} PRs · {len(links)} closing-link queries",
    }


def tree_stats(runner, root, sha):
    raw = runner.run(["git", "ls-tree", "-rz", sha], cwd=root)
    entries = []
    for record in raw.split(b"\0"):
        if not record:
            continue
        meta, name = record.split(b"\t", 1)
        mode, kind, oid = meta.split()
        if kind == b"blob" and mode != b"120000":
            entries.append((oid, name.decode("utf-8", errors="replace")))
    # A single cat-file batch avoids one process per file. Blob contents are bounded.
    unique = list(dict.fromkeys(oid for oid, _ in entries))
    sizes = runner.run(
        ["git", "cat-file", "--batch-check"],
        cwd=root,
        payload=b"".join(oid + b"\n" for oid in unique),
    )
    if sum(int(line.split()[2]) for line in sizes.splitlines()) > 64 * 1024 * 1024:
        raise CollectionError("Committed tree exceeds 64 MiB blob budget")
    content = runner.run(
        ["git", "cat-file", "--batch"],
        cwd=root,
        payload=b"".join(oid + b"\n" for oid in unique),
    )
    offset, counts = 0, {}
    for oid in unique:
        end = content.index(b"\n", offset)
        size = int(content[offset:end].split()[2])
        blob = content[end + 1 : end + 1 + size]
        offset = end + size + 2
        try:
            text = blob.decode("utf-8")
            counts[oid] = None if "\0" in text else len(text.splitlines())
        except UnicodeError:
            counts[oid] = None
    types = {}
    for oid, name in entries:
        kind = Path(name).suffix.lower() or "(no extension)"
        item = types.setdefault(kind, {"files": 0, "loc": 0, "binary": 0})
        item["files"] += 1
        item["loc"] += counts[oid] or 0
        item["binary"] += counts[oid] is None
    return {
        "files": len(entries),
        "loc": sum(counts[oid] or 0 for oid, _ in entries),
        "binary": sum(counts[oid] is None for oid, _ in entries),
        "types": types,
    }


def collect_git(root, ref, now, days, runner):
    def git(*args):
        return runner.run(["git", *args], cwd=root).decode().strip()

    sha = git("rev-parse", "--verify", ref + "^{commit}")
    shallow = git("rev-parse", "--is-shallow-repository") == "true"
    history = []
    cache = {}
    for i in range(8):
        at = now - timedelta(days=days * (7 - i) / 7)
        selected = git(
            "rev-list", "-1", "--first-parent", "--before=" + at.isoformat(), sha
        )
        if selected:
            if selected not in cache:
                cache[selected] = tree_stats(runner, root, selected)
            stats = cache[selected]
            commits = int(git("rev-list", "--count", selected))
        else:
            empty = None if shallow else 0
            stats, commits = {"files": empty, "loc": empty}, empty
        history.append(
            {
                "at": at.isoformat(),
                "files": stats["files"],
                "loc": stats["loc"],
                "commits": commits,
            }
        )
    current = cache.get(sha) or tree_stats(runner, root, sha)
    # Earliest root-commit committer time: labels where committed history begins.
    # A shallow clone's parentless commits are graft boundaries, not the first
    # commit, so the start of history is unknown there.
    roots = [] if shallow else git("rev-list", "--max-parents=0", sha).split()
    first = min(
        (stamp(git("show", "-s", "--format=%cI", r)) for r in roots),
        default=None,
    )
    dates = git(
        "log",
        "--format=%cI",
        "--since=" + (now - timedelta(days=days)).isoformat(),
        sha,
    ).splitlines()
    return {
        **current,
        "commits": int(git("rev-list", "--count", sha)),
        "history": history,
        "dates": dates,
        "first_commit": first.isoformat() if first else None,
        "entries": committed_files(root, sha, runner),
        "sha": sha,
        "source": f"{root} · {ref} @ {sha[:12]}",
        "notes": ["SHALLOW: only locally available history"] if shallow else [],
    }


def bucket_span(days):
    """Human-readable duration of one of the eight equal window buckets."""
    hours = days * 24 / 8
    if hours < 48:
        return f"{hours:g} h"
    return f"{hours / 24:g} d"


def buckets(dates, now, days):
    start = now - timedelta(days=days)
    values = [0] * 8
    for value in dates:
        at = stamp(value)
        if at is not None and start <= at <= now:
            values[min(7, int((at - start).total_seconds() / (days * 86400) * 8))] += 1
    return values


def demo(now, days=30):
    issues, prs, links = [], [], {}
    for i in range(1, 25):
        # Spread synthetic issues across 1.125 windows so a few fall outside it.
        created = now - timedelta(days=days * (28 - i) / 24)
        issue = {
            "id": f"DEMO_I_{i}",
            "number": i,
            "repo": "demo/nand2anything",
            "title": [
                "Build the shared foundation",
                "Verify the UART interface",
                "Document the platform contract",
            ][i % 3],
            "state": "open" if i > 18 else "closed",
            "created_at": created.isoformat(),
            "labels": ["project:" + ["linux", "mario", "tetris", "doom", "shared"][i % 5]]
            + (["docs"] if i % 3 == 2 else []),
        }
        issues.append(issue)
        if i <= 18:
            prs.append(
                {
                    "number": 100 + i,
                    "title": issue["title"],
                    "state": "merged",
                    "created_at": created.isoformat(),
                    "merged_at": (created + timedelta(hours=4 + i * 2)).isoformat(),
                }
            )
            links[100 + i] = [issue]
    prs.append(
        {
            "number": 125,
            "title": "Bring delivery metrics to the terminal",
            "state": "open",
            "draft": True,
            "created_at": now.isoformat(),
            "merged_at": None,
        }
    )
    history = [
        {
            "at": (now - timedelta(days=days * (7 - i) / 7)).isoformat(),
            "files": 72 + i * 19,
            "loc": 4200 + i * i * 530,
            "commits": 24 + i * 11,
        }
        for i in range(8)
    ]
    return {
        "telemetry": demo_telemetry(now),
        "github": {
            "issues": issues,
            "prs": prs,
            "samples": delivery_samples(prs, links),
            "notes": [],
            "source": "DEMO · synthetic GitHub",
            "coverage": "24 issues · 19 PRs · 18 closing-link queries",
        },
        "git": {
            "files": 205,
            "loc": 30170,
            "binary": 3,
            "commits": 101,
            "history": history,
            "dates": [p["created_at"] for p in prs],
            "first_commit": "2025-11-03T09:00:00+00:00",
            "entries": [
                {"path": "src/common/uart.sv", "oid": "demo"},
                {"path": "tools/build/build.py", "oid": "demo"},
            ],
            "source": "DEMO · synthetic committed history",
            "notes": [],
            "types": {
                ".py": {"files": 58, "loc": 12300, "binary": 0},
                ".sv": {"files": 91, "loc": 14100, "binary": 0},
                ".md": {"files": 53, "loc": 3770, "binary": 0},
                ".png": {"files": 3, "loc": 0, "binary": 3},
            },
        },
    }


def committed_files(root, sha, runner):
    records = runner.run(["git", "ls-tree", "-rz", sha], cwd=root).split(b"\0")
    result = []
    for record in records:
        if record:
            meta, path = record.split(b"\t", 1)
            mode, kind, oid = meta.split()
            if kind == b"blob" and mode != b"120000":
                result.append(
                    {
                        "path": path.decode("utf-8", errors="replace"),
                        "oid": oid.decode(),
                    }
                )
    return result


def read_blob(root, oid, runner):
    size = int(runner.run(["git", "cat-file", "-s", oid], cwd=root))
    if size > 128 * 1024:
        return None, f"Preview unavailable: {size:,} bytes exceeds 128 KiB limit"
    data = runner.run(["git", "cat-file", "blob", oid], cwd=root)
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        return None, "Binary/non-UTF-8 blob: preview unavailable"
    if "\0" in text:
        return None, "Binary blob: preview unavailable"
    lines = text.splitlines()
    return "\n".join(lines[:2000]), f"{size:,} bytes · {len(lines):,} lines" + (
        " · PARTIAL: first 2,000 lines" if len(lines) > 2000 else ""
    )


def histogram(samples):
    bounds = (0, 6, 24, 72, 168, float("inf"))
    return [
        (label, sum(lo <= value < hi for value in samples))
        for label, lo, hi in zip(
            ("<6 h", "6–24 h", "1–3 d", "3–7 d", "≥7 d"), bounds, bounds[1:]
        )
    ]


def demo_telemetry(now):
    usage = {
        "input": 32000,
        "cache_read": 96000,
        "cache_write": 8000,
        "output": 12000,
        "reasoning": 4000,
        "total": 148000,
    }
    return {
        "totals": {
            "sessions": 2,
            "by_source": {"codex": 1, "claude": 1},
            "usage": {k: v * 2 for k, v in usage.items()},
        },
        "coverage": {"complete": True, "reasons": []},
        "daily": [
            {
                "date": (now - timedelta(days=i)).date().isoformat(),
                "source": "all",
                "sessions": 2 if i == 1 else 0,
                "usage": {"total": 20000 + i * 3500},
            }
            for i in range(6, -1, -1)
        ],
        "sessions": [
            {
                "source": source,
                "started_at": (now - timedelta(days=1)).isoformat(),
                "ended_at": now.isoformat(),
                "attribution": "worktree",
                "model": "demo model",
                "usage": usage,
                "usage_method": "synthetic",
                "partial": False,
                "skills": {
                    "invoked": ["agent-flow"],
                    "read": ["build-maintainer"],
                    "mentioned": [],
                },
            }
            for source in ("codex", "claude")
        ],
        "skills": {
            "inventory": [
                {"name": "agent-flow"},
                {"name": "build-maintainer"},
                {"name": "rtl-coder"},
            ],
            "rows": [
                {
                    "name": "agent-flow",
                    "invoked": 1,
                    "read": 1,
                    "sessions_with_evidence": 2,
                    "sessions_mention_only": 0,
                }
            ],
        },
    }
