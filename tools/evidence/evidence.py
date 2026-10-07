#!/usr/bin/env python3
"""Check retained evidence against the 50 KB budget and the n2a-evidence/1
schema, and print a cross-PR history table from the evidence.json files.

Read-only: it never deletes, moves or writes evidence.

Contract: wiki/tools/evidence/SPEC.md. Schema: wiki/bkm/evidence-schema.md.
Budget rule: wiki/bkm/bkm_devops.md#retained-evidence-budget.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "n2a-evidence/1"
BUDGET_BYTES = 50 * 1024
MAX_EXTRA_FILES = 1  # beside evidence.json: at most one small summary
EVIDENCE_FILE = "evidence.json"
PROJECTS = ("n2a", "n2t", "n2m", "n2d", "n2l")
RESULTS = ("PASS", "FAIL", "SKIP", "INFO")
TIERS = ("fast", "standard")
SHA = re.compile(r"^[0-9a-f]{7,40}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TOP_KEYS = {"schema", "project", "issue", "pr", "title", "date", "commits",
            "checks", "metrics", "links", "limitations"}
CHECK_KEYS = {"name", "command", "seed", "result", "duration_s", "tools"}
COMMIT_KEYS = {"head", "base", "squash"}
LINK_KEYS = {"verdict", "comments", "perf_history", "related"}
QUARTUS_KEYS = {"slack_ns", "le", "regs", "m9k", "new_warnings"}
BOARD_KEYS = {"boot_s", "donut_fps", "donut_ipc"}
DEFAULT_COLUMNS = ("perf.fast.base_ipc", "perf.fast.head_ipc")


def _number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _str(value) -> bool:
    return isinstance(value, str) and value.strip() != ""


def _keys(errors: list[str], where: str, obj, allowed: set[str], required=()) -> bool:
    if not isinstance(obj, dict):
        errors.append(f"{where}: must be an object")
        return False
    for key in sorted(set(obj) - allowed):
        errors.append(f"{where}.{key}: unknown key")
    for key in required:
        if key not in obj:
            errors.append(f"{where}.{key}: missing")
    return True


def _optional(errors: list[str], where: str, value, test, what: str) -> None:
    if value is not None and not test(value):
        errors.append(f"{where}: must be {what} or null")


def validate(doc) -> list[str]:
    """Return every schema violation of one evidence.json document."""
    errors: list[str] = []
    if not _keys(errors, "$", doc, TOP_KEYS, sorted(TOP_KEYS)):
        return errors
    if doc.get("schema") != SCHEMA:
        errors.append(f"$.schema: must be {SCHEMA!r}")
    if doc.get("project") not in PROJECTS:
        errors.append(f"$.project: must be one of {', '.join(PROJECTS)}")
    for key in ("issue", "pr"):
        _optional(errors, f"$.{key}", doc.get(key), lambda v: _int(v) and v > 0, "a positive integer")
    if not _str(doc.get("title")):
        errors.append("$.title: must be a non-empty string")
    if not (isinstance(doc.get("date"), str) and DATE.match(doc["date"])):
        errors.append("$.date: must be YYYY-MM-DD")

    commits = doc.get("commits")
    if _keys(errors, "$.commits", commits, COMMIT_KEYS, sorted(COMMIT_KEYS)):
        for key in COMMIT_KEYS & set(commits):
            _optional(errors, f"$.commits.{key}", commits[key],
                      lambda v: isinstance(v, str) and bool(SHA.match(v)), "a lowercase hex SHA")

    checks = doc.get("checks")
    if not isinstance(checks, list):
        errors.append("$.checks: must be a list")
    else:
        for index, check in enumerate(checks):
            where = f"$.checks[{index}]"
            if not _keys(errors, where, check, CHECK_KEYS, ("name", "command", "result")):
                continue
            for key in ("name", "command"):
                if key in check and not _str(check[key]):
                    errors.append(f"{where}.{key}: must be a non-empty string")
            if "result" in check and check["result"] not in RESULTS:
                errors.append(f"{where}.result: must be one of {', '.join(RESULTS)}")
            _optional(errors, f"{where}.seed", check.get("seed"),
                      lambda v: _int(v) or _str(v), "an integer or string")
            _optional(errors, f"{where}.duration_s", check.get("duration_s"),
                      lambda v: _number(v) and v >= 0, "a non-negative number")
            tools = check.get("tools")
            if tools is not None and not (isinstance(tools, dict)
                                          and all(_str(k) and _str(v) for k, v in tools.items())):
                errors.append(f"{where}.tools: must map tool names to version strings")

    _validate_metrics(errors, doc.get("metrics"))

    links = doc.get("links")
    if _keys(errors, "$.links", links, LINK_KEYS):
        for key in ("verdict", "perf_history"):
            _optional(errors, f"$.links.{key}", links.get(key), _str, "a string")
        perf = links.get("perf_history")
        if _str(perf) and not perf.startswith("wiki/perf-history/"):
            errors.append("$.links.perf_history: must be a repository path below wiki/perf-history/")
        if not isinstance(links.get("comments", []), list) or not all(
                _str(v) for v in links.get("comments", [])):
            errors.append("$.links.comments: must be a list of URLs")
        if not isinstance(links.get("related", []), list) or not all(
                _int(v) and v > 0 for v in links.get("related", [])):
            errors.append("$.links.related: must be a list of issue or PR numbers")

    if isinstance(doc.get("metrics"), dict) and isinstance(links, dict) \
            and links.get("perf_history") is not None:
        for key in sorted(k for k, v in doc["metrics"].items() if v is not None):
            errors.append(f"$.metrics.{key}: must be omitted when links.perf_history names the record")

    limitations = doc.get("limitations")
    if not (isinstance(limitations, list) and all(_str(v) for v in limitations)):
        errors.append("$.limitations: must be a list of strings")
    return errors


def _validate_metrics(errors: list[str], metrics) -> None:
    if not _keys(errors, "$.metrics", metrics, {"perf", "quartus", "board"}):
        return
    perf = metrics.get("perf")
    if perf is not None and _keys(errors, "$.metrics.perf", perf, set(TIERS)):
        for tier, values in perf.items():
            where = f"$.metrics.perf.{tier}"
            if _keys(errors, where, values, {"base_ipc", "head_ipc"}, ("head_ipc",)):
                for key, value in values.items():
                    _optional(errors, f"{where}.{key}", value, lambda v: _number(v) and v > 0,
                              "a positive number")
    quartus = metrics.get("quartus")
    if quartus is not None and isinstance(quartus, dict):
        for board, values in quartus.items():
            where = f"$.metrics.quartus.{board}"
            if not _keys(errors, where, values, QUARTUS_KEYS):
                continue
            slack = values.get("slack_ns", {})
            if not (isinstance(slack, dict) and all(_number(v) for v in slack.values())):
                errors.append(f"{where}.slack_ns: must map corner names to numbers")
            for key in ("le", "regs", "m9k", "new_warnings"):
                _optional(errors, f"{where}.{key}", values.get(key), lambda v: _int(v) and v >= 0,
                          "a non-negative integer")
    elif quartus is not None:
        errors.append("$.metrics.quartus: must be an object")
    board = metrics.get("board")
    if board is not None and _keys(errors, "$.metrics.board", board, BOARD_KEYS):
        for key, value in board.items():
            _optional(errors, f"$.metrics.board.{key}", value, lambda v: _number(v) and v >= 0,
                      "a non-negative number")


def tree_bytes(path: Path) -> int:
    """Apparent size in bytes of every regular file below path (symlinks not followed)."""
    total = 0
    for base, _dirs, files in os.walk(path):
        for name in files:
            file = Path(base, name)
            if not file.is_symlink():
                total += file.stat().st_size
    return total


def evidence_dirs(dirs: list[Path], root: Path | None) -> list[Path]:
    """The explicit evidence directories, else every child directory of root."""
    if dirs:
        return list(dirs)
    return sorted(p for p in root.iterdir() if p.is_dir()) if root else []


def with_groups(dirs: list[Path]) -> list[Path]:
    """Add every sibling directory that shares a named directory's budget group.

    Evidence directories live side by side in one store, so a group split over
    several directories (an issue directory and its PR directory) is checked
    whole even when only one of them is named.
    """
    wanted = {}
    for path in dirs:
        wanted.setdefault(path.resolve().parent, set()).add(group_key(path, load(path)[0]))
    found = list(dirs)
    seen = {path.resolve() for path in dirs}
    for store, keys in wanted.items():
        for sibling in sorted(p for p in store.iterdir() if p.is_dir() and p.resolve() not in seen):
            if group_key(sibling, load(sibling)[0]) in keys:
                found.append(sibling)
    return found


def group_key(path: Path, doc) -> str:
    """Budget group: the PR, else the issue, else the directory alone."""
    if isinstance(doc, dict) and _int(doc.get("pr")):
        return f"pr {doc['pr']}"
    if isinstance(doc, dict) and _int(doc.get("issue")):
        return f"issue {doc['issue']}"
    return f"dir {path.name}"


def load(path: Path):
    file = path / EVIDENCE_FILE
    if not file.is_file():
        return None, [f"{EVIDENCE_FILE}: missing"]
    try:
        doc = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        return None, [f"{EVIDENCE_FILE}: unreadable: {error}"]
    return doc, validate(doc)


def check(paths: list[Path], budget: int = BUDGET_BYTES) -> tuple[list[str], list[str]]:
    """Return (report lines, failures) for the budget and schema of each directory."""
    failures: list[str] = []
    rows: list[tuple[Path, int, str, bool]] = []
    for path in paths:
        doc, errors = load(path)
        extra = sorted(str(p.relative_to(path)) for p in path.rglob("*")
                       if (p.is_file() or p.is_symlink()) and p.name != EVIDENCE_FILE)
        if len(extra) > MAX_EXTRA_FILES:
            errors = [*errors, f"{len(extra)} files beside {EVIDENCE_FILE} (at most {MAX_EXTRA_FILES}): "
                      + ", ".join(extra[:5]) + (", ..." if len(extra) > 5 else "")]
        rows.append((path, tree_bytes(path), group_key(path, doc), bool(errors)))
        failures.extend(f"{path.name}: {error}" for error in errors)
    totals: dict[str, int] = {}
    for _path, size, key, _bad in rows:
        totals[key] = totals.get(key, 0) + size
    for key in sorted(k for k, total in totals.items() if total > budget):
        names = ", ".join(path.name for path, _size, k, _bad in rows if k == key)
        failures.append(f"{key}: {totals[key] / 1024:.1f} KiB exceeds the "
                        f"{budget / 1024:.0f} KiB budget ({names})")
    lines = [f"{'FAIL' if bad or totals[key] > budget else 'PASS'} {path.name}: "
             f"{size / 1024:.1f} KiB" for path, size, key, bad in rows]
    return lines, failures


def _dotted(obj, path: str):
    for part in path.split("."):
        if not isinstance(obj, dict) or part not in obj:
            return None
        obj = obj[part]
    return obj


def metrics_from_record(record) -> dict:
    """The metrics sections of one wiki/perf-history record: Fast/Standard base
    and head weighted IPC, and the version-2 quartus and board sections."""
    metrics: dict = {"perf": {}}
    for tier in record.get("tiers", []):
        head = _dotted(tier, "head.metrics.weighted.ipc")
        base = _dotted(tier, "base.metrics.weighted.ipc")
        if head is not None:
            metrics["perf"][tier.get("tier")] = {"base_ipc": base, "head_ipc": head}
    quartus = record.get("quartus")
    if isinstance(quartus, dict):
        metrics["quartus"] = {quartus.get("board"): {k: quartus.get(k) for k in QUARTUS_KEYS}}
    board = record.get("board")
    if isinstance(board, dict):
        milli = board.get("donut_ipc_milli")
        metrics["board"] = {"boot_s": board.get("boot_s"), "donut_fps": board.get("donut_fps"),
                            "donut_ipc": None if milli is None else milli / 1000}
    return metrics


def history_rows(paths: list[Path], columns: list[str], project: str | None = None,
                 root: Path = ROOT) -> list[dict]:
    """One row per valid evidence.json, oldest first; perf comes from the linked record."""
    rows = []
    for path in paths:
        doc, errors = load(path)
        if doc is None or errors or (project and doc["project"] != project):
            continue
        metrics = dict(doc["metrics"])
        record = doc["links"].get("perf_history")
        if record and (root / record).is_file():
            metrics.update(metrics_from_record(json.loads((root / record).read_text(encoding="utf-8"))))
        row = {"date": doc["date"], "project": doc["project"], "pr": doc["pr"],
               "issue": doc["issue"], "title": doc["title"], "dir": path.name}
        row.update({column: _dotted(metrics, column) for column in columns})
        rows.append(row)
    return sorted(rows, key=lambda r: (r["date"], r["pr"] or 0, r["issue"] or 0, r["dir"]))


def _cell(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        return f"{value:.4g}"
    return str(value).replace("|", "/")


def render(rows: list[dict], columns: list[str], fmt: str, out) -> None:
    header = ["date", "project", "pr", "issue", "title", *columns]
    if fmt == "csv":
        writer = csv.writer(out)
        writer.writerow(header)
        for row in rows:
            writer.writerow(["" if row[h] is None else row[h] for h in header])
        return
    out.write("| " + " | ".join(header) + " |\n")
    out.write("|" + "---|" * len(header) + "\n")
    for row in rows:
        cells = [_cell(row[h]) for h in header]
        cells[4] = cells[4][:60]
        out.write("| " + " | ".join(cells) + " |\n")


def default_root() -> Path:
    """The main checkout's workdir/evidence, shared by every linked worktree."""
    common = ROOT / ".git"
    if common.is_file():  # linked worktree: .git names <main>/.git/worktrees/<name>
        gitdir = Path(common.read_text().split(":", 1)[1].strip())
        return gitdir.parents[1].parent / "workdir/evidence"
    return ROOT / "workdir/evidence"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in (("check", "check the budget and schema; nonzero on any violation"),
                       ("history", "print one row per evidence.json, oldest first")):
        cmd = sub.add_parser(name, help=text)
        cmd.add_argument("dirs", nargs="*", type=Path,
                         help="evidence directories (default: every directory below --root)")
        cmd.add_argument("--root", type=Path,
                         help="evidence root (default: the main checkout's workdir/evidence)")
    sub.choices["check"].add_argument("--budget-kib", type=int, default=BUDGET_BYTES // 1024,
                                      help="per PR/issue budget in KiB (default 50)")
    hist = sub.choices["history"]
    hist.add_argument("--column", action="append", dest="columns",
                      help=f"dotted metrics path, repeatable (default: {', '.join(DEFAULT_COLUMNS)})")
    hist.add_argument("--project", choices=PROJECTS)
    hist.add_argument("--format", choices=("markdown", "csv"), default="markdown")
    args = parser.parse_args(argv)

    root = None if args.dirs else (args.root or default_root())
    for path in [*args.dirs, *([root] if root else [])]:
        if not path.is_dir():
            parser.error(f"not a directory: {path}")
    paths = evidence_dirs(args.dirs, root)
    if args.command == "check":
        if args.dirs:
            paths = with_groups(paths)
        lines, failures = check(paths, args.budget_kib * 1024)
        print("\n".join(lines))
        for failure in failures:
            print(f"ERROR {failure}", file=sys.stderr)
        print(f"{'FAIL' if failures else 'PASS'}: {len(lines)} directories, {len(failures)} violations")
        return 1 if failures else 0
    columns = args.columns or list(DEFAULT_COLUMNS)
    render(history_rows(paths, columns, args.project), columns, args.format, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
