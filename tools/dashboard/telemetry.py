"""Bounded, read-only telemetry collector for local Codex and Claude Code sessions.

This module feeds the dashboard "Agents" view. It reads the local
session records that the Codex CLI and Claude Code keep on this machine,
attributes each session to this repository or one of its git worktrees, and
returns sanitized aggregates only. It never writes into the source homes,
never returns transcript bodies, and uses only the Python standard library.

Sources
-------

* Codex: ``<codex_home>/sessions/**/*.jsonl`` (default ``$CODEX_HOME`` or
  ``~/.codex``). One file per rollout. The first record is ``session_meta``
  whose payload carries ``cwd``, ``id``/``session_id``, ``timestamp`` and an
  optional ``git`` block (``branch``, ``commit_hash``, ``repository_url``).
  Token usage arrives as ``token_usage_record`` records (one per model
  response, keyed by ``payload.response_id``) and as cumulative
  ``event_msg``/``token_count`` snapshots (``payload.info.total_token_usage``).
* Claude Code: ``<claude_home>/projects/<encoded-cwd>/<session>.jsonl`` plus
  ``<session>/subagents/agent-*.jsonl`` (default ``$CLAUDE_CONFIG_DIR`` or
  ``~/.claude``). Records carry ``type``, ``cwd``, ``sessionId``,
  ``gitBranch`` and ``timestamp``. Assistant records repeat one
  ``message.id`` across streamed content blocks with identical ``usage``.

Attribution
-----------

``repo`` may be the main checkout or any linked worktree; the main checkout
reported by ``git worktree list`` becomes the attribution root. A session
belongs to the repository when its ``cwd`` equals that root or lies below it. A ``cwd`` under ``<repo>/worktrees/<name>`` or equal to
a path reported by ``git worktree list`` is attributed to that worktree; other
paths under the repository count as ``root``. Sibling repositories (for
example ``<repo>-other``) are excluded. Unattributed files are counted but
their bodies are never read.

Deduplication and usage categories
----------------------------------

* Codex: ``token_usage_record`` entries are deduplicated by ``response_id`` across collected files, including inherited fork responses. Continuations with the same session ID are combined.
  When a file has none, cumulative ``token_count`` snapshots are differenced
  with counter-reset detection (a snapshot lower than its predecessor starts a
  new baseline). Codex ``input_tokens`` includes ``cached_input_tokens`` and
  ``output_tokens`` includes ``reasoning_output_tokens``; the collector
  removes the overlap.
* Claude: usage is counted once per ``message.id``.
* Categories (all integers): ``input`` (uncached input), ``cache_read``,
  ``cache_write``, ``output``, ``reasoning`` (informational subset of
  ``output``) and ``total = input + cache_read + cache_write + output``.

Skill evidence
--------------

The skill inventory is ``<repo>/.agents/skills/*/SKILL.md``. Evidence per
session is split into three independent kinds:

* ``invoked``: a Claude ``Skill`` tool call naming the skill.
* ``read``: a Claude ``Read`` tool call on the skill's ``SKILL.md``, or a
  shell command (Claude ``Bash`` or Codex ``exec``) that pairs a read verb
  such as ``cat``/``sed``/``head`` with that path.
* ``mentioned``: the skill path appears in a prompt, agent message, or tool
  input without read or invoke evidence (catalogs, handoffs). Tool outputs,
  attachments, and system snapshots that merely echo file content are not
  scanned. Mentions are never usage.

Result schema (``schema_version`` 1)
------------------------------------

``collect_telemetry(repo, *, codex_home=None, claude_home=None, ...)``
returns a JSON-serializable dict::

    {
      "schema_version": 1,
      "generated_at": "<UTC ISO-8601>",
      "repo": {"path": str, "worktrees": [{"name", "path", "branch", "is_root"}]},
      "sources": {
        "codex" | "claude": {
          "home": str, "exists": bool, "files_seen": int, "files_attributed": int,
          "files_parsed": int, "files_truncated": int, "files_skipped": int,
          "bytes_read": int, "notes": [str]}},
      "coverage": {"complete": bool, "reasons": [str]},
      "errors": [{"source": str, "file": str | None, "message": str}],
      "usage_categories": {category: definition},
      "sessions": [{
          "source": "codex" | "claude", "session_id": str, "file": str,
          "cwd": str | None, "attribution": "root" | "worktree",
          "worktree": str | None, "branch": str | None, "model": str | None,
          "started_at": str | None, "ended_at": str | None, "date": str | None,
          "records": int, "malformed_records": int, "turns": int,
          "tool_calls": int, "subagent_files": int,
          "usage": {category: int},
          "usage_method": "codex_token_usage_record" |
                          "codex_token_count_cumulative" |
                          "claude_message_id" | "none",
          "usage_duplicates_dropped": int, "usage_counter_resets": int,
          "partial": bool, "notes": [str],
          "skills": {"invoked": [str], "read": [str], "mentioned": [str]}}],
      "totals": {
          "sessions": int, "by_source": {"codex": int, "claude": int},
          "by_attribution": {"root": int, "worktree": int},
          "by_worktree": {name: int}, "usage": {category: int},
          "usage_by_source": {"codex": {...}, "claude": {...}},
          "partial_sessions": int},
      "daily": [{"date": "YYYY-MM-DD", "source": "codex" | "claude" | "all",
                 "sessions": int, "usage": {category: int | None}, "usage_observed": bool}],
      "skills": {
          "inventory": [{"name": str, "path": str, "description": str | None}],
          "rows": [{"name": str, "in_inventory": bool, "invoked": int,
                    "read": int, "mentioned": int, "sessions_with_evidence": int,
                    "sessions_mention_only": int, "last_evidence_at": str | None,
                    "sources": {"codex": int, "claude": int}}],
          "evidence_definitions": {"invoked": str, "read": str, "mentioned": str}}
    }

Daily usage is bucketed by the UTC date of each usage record; daily session
counts use the session start date. ``sessions`` is sorted by ``started_at``.
File paths in ``sessions`` and ``errors`` are relative to the source home.

Bounds
------

Each file is read up to ``max_file_bytes``; the remainder is dropped and the
session is marked ``partial`` with ``files_truncated`` incremented. Reading
stops once ``max_total_bytes`` has been consumed; remaining attributed files
are counted in ``files_skipped``. Any bound, malformed record, or unreadable
file sets ``coverage.complete`` to ``False`` with a reason.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Iterator

SCHEMA_VERSION = 1
USAGE_KEYS = ("input", "cache_read", "cache_write", "output", "reasoning", "total")
DEFAULT_MAX_FILE_BYTES = 64 * 1024 * 1024
DEFAULT_MAX_TOTAL_BYTES = 1024 * 1024 * 1024
DEFAULT_MAX_FILES = 5000
HEADER_BYTES = 256 * 1024
SKILL_FRONTMATTER_BYTES = 8192

USAGE_CATEGORIES = {
    "input": "Uncached prompt tokens sent to the model (Codex input_tokens minus "
    "cached_input_tokens; Claude input_tokens).",
    "cache_read": "Prompt tokens served from the provider cache (Codex "
    "cached_input_tokens; Claude cache_read_input_tokens).",
    "cache_write": "Prompt tokens written to the provider cache (Codex "
    "cache_write_input_tokens; Claude cache_creation_input_tokens).",
    "output": "Completion tokens including any reasoning tokens.",
    "reasoning": "Reasoning tokens already included in output (Codex only); "
    "informational, not added to total.",
    "total": "input + cache_read + cache_write + output.",
}

EVIDENCE_DEFINITIONS = {
    "invoked": "A Claude Code Skill tool call named the skill.",
    "read": "A Claude Read tool call or a shell read command (cat, sed, head, ...) "
    "targeted .agents/skills/<name>/SKILL.md.",
    "mentioned": "The skill path appeared in a record without invoke or read "
    "evidence; inferred only and never counted as usage.",
}

_SKILL_PATH_RE = re.compile(r"\.agents/skills/([A-Za-z0-9_][A-Za-z0-9_-]*[A-Za-z0-9_])(?=[/\s\"'\\).,:;`]|$)")
_SKILL_FILE_RE = re.compile(r"\.agents/skills/([A-Za-z0-9_-]+)/SKILL\.md")
_CODEX_ECHO_TYPES = frozenset({"world_state", "compacted"})
_CODEX_ECHO_PAYLOADS = frozenset({"function_call_output", "custom_tool_call_output"})
_CLAUDE_ECHO_TYPES = frozenset({"attachment", "file-history-snapshot", "summary", "system"})
_READ_VERB_RE = re.compile(
    r"(?:^|[\s;&|(`\"'])(?:cat|sed|head|tail|less|more|bat|grep|rg|awk|nl|"
    r"type|Get-Content)\b"
)
_CODEX_TOOL_TYPES = frozenset({"function_call", "custom_tool_call"})


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def _zero_usage() -> dict[str, int]:
    return {key: 0 for key in USAGE_KEYS}


def _add_usage(target: dict[str, int], delta: dict[str, int]) -> None:
    for key in USAGE_KEYS:
        target[key] += int(delta.get(key, 0))


def _int(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    return 0


def _parse_ts(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _day(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.strftime("%Y-%m-%d")


def _norm(path: str) -> str:
    return os.path.normpath(path)


def _rel(path: Path, home: Path) -> str:
    try:
        return path.relative_to(home).as_posix()
    except ValueError:
        return path.name


def _iter_lines(
    path: Path, byte_limit: int
) -> Iterator[tuple[bytes, bool]]:
    """Yield ``(line, truncated)``; ``truncated`` is True once for the tail cut."""
    consumed = 0
    with path.open("rb") as handle:
        for line in handle:
            consumed += len(line)
            if consumed > byte_limit:
                yield b"", True
                return
            yield line, False


def _decode(line: bytes) -> str:
    return line.decode("utf-8", errors="replace")


# --------------------------------------------------------------------------
# Repository and worktrees
# --------------------------------------------------------------------------


def _git_worktrees(repo: Path, errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo), "worktree", "list", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        errors.append({"source": "repo", "file": None, "message": f"git worktree list failed: {type(exc).__name__}"})
        proc = None
    if proc is not None and proc.returncode == 0:
        current: dict[str, Any] = {}
        for raw in proc.stdout.splitlines() + [""]:
            if not raw.strip():
                if current.get("path"):
                    rows.append(current)
                current = {}
                continue
            key, _, value = raw.partition(" ")
            if key == "worktree":
                current["path"] = _norm(value)
            elif key == "branch":
                current["branch"] = value.removeprefix("refs/heads/")
    elif proc is not None:
        errors.append({"source": "repo", "file": None, "message": f"git worktree list exited {proc.returncode}"})
    # The first porcelain entry is the main checkout, even when ``repo`` is
    # itself a linked worktree; that main path is the attribution root.
    repo_norm = rows[0]["path"] if rows else _norm(str(repo))
    result = []
    for row in rows or [{"path": repo_norm, "branch": None}]:
        is_root = row["path"] == repo_norm
        result.append(
            {
                "name": "root" if is_root else Path(row["path"]).name,
                "path": row["path"],
                "branch": row.get("branch"),
                "is_root": is_root,
            }
        )
    return result


class _Attributor:
    def __init__(self, repo: Path, worktrees: list[dict[str, Any]]) -> None:
        self.repo = _norm(str(repo))
        self.worktree_dir = self.repo + os.sep + "worktrees" + os.sep
        self.known = {row["path"]: row["name"] for row in worktrees if not row["is_root"]}

    def attribute(self, cwd: Any) -> tuple[str, str | None] | None:
        if not isinstance(cwd, str) or not cwd:
            return None
        path = _norm(cwd)
        if path == self.repo:
            return ("root", None)
        for known, name in self.known.items():
            if path == known or path.startswith(known + os.sep):
                return ("worktree", name)
        if path.startswith(self.worktree_dir):
            remainder = path[len(self.worktree_dir):]
            name = remainder.split(os.sep, 1)[0]
            return ("worktree", name) if name else ("root", None)
        if path.startswith(self.repo + os.sep):
            return ("root", None)
        return None


# --------------------------------------------------------------------------
# Skill inventory and evidence
# --------------------------------------------------------------------------


def _skill_inventory(repo: Path) -> list[dict[str, Any]]:
    root = repo / ".agents" / "skills"
    rows: list[dict[str, Any]] = []
    if not root.is_dir():
        return rows
    for skill_dir in sorted(root.iterdir()):
        skill_file = skill_dir / "SKILL.md"
        if not skill_dir.is_dir() or not skill_file.is_file():
            continue
        name = skill_dir.name
        description = None
        try:
            with skill_file.open("rb") as handle:
                head = handle.read(SKILL_FRONTMATTER_BYTES).decode("utf-8", errors="replace")
        except OSError:
            head = ""
        if head.startswith("---"):
            for line in head.splitlines()[1:]:
                if line.strip() == "---":
                    break
                key, sep, value = line.partition(":")
                if sep and key.strip() == "name" and value.strip():
                    name = value.strip()
                elif sep and key.strip() == "description":
                    description = value.strip() or None
        rows.append(
            {"name": name, "path": skill_file.relative_to(repo).as_posix(), "description": description}
        )
    return rows


def _skill_name(raw: str) -> str:
    """Normalize ``plugin:skill`` and ``/skill`` spellings to the bare name."""
    return raw.strip().lstrip("/").rsplit(":", 1)[-1]


def _shell_reads(command: Any) -> set[str]:
    if not isinstance(command, str) or "SKILL.md" not in command:
        return set()
    if not _READ_VERB_RE.search(command):
        return set()
    return set(_SKILL_FILE_RE.findall(command))


class _SkillEvidence:
    def __init__(self) -> None:
        self.invoked: dict[str, int] = defaultdict(int)
        self.read: dict[str, int] = defaultdict(int)
        self.mentioned: dict[str, int] = defaultdict(int)
        self.last_evidence: dict[str, datetime] = {}

    def record(self, invoked: set[str], read: set[str], mentioned: set[str], when: datetime | None) -> None:
        for name in invoked:
            self.invoked[name] += 1
        for name in read:
            self.read[name] += 1
        for name in mentioned - invoked - read:
            self.mentioned[name] += 1
        if when is not None:
            for name in invoked | read:
                previous = self.last_evidence.get(name)
                if previous is None or when > previous:
                    self.last_evidence[name] = when

    def names(self) -> set[str]:
        return set(self.invoked) | set(self.read) | set(self.mentioned)

    def as_lists(self) -> dict[str, list[str]]:
        return {
            "invoked": sorted(self.invoked),
            "read": sorted(self.read),
            "mentioned": sorted(self.mentioned),
        }


# --------------------------------------------------------------------------
# Session accumulator
# --------------------------------------------------------------------------


class _Session:
    def __init__(self, source: str, session_id: str, file: str) -> None:
        self.source = source
        self.session_id = session_id
        self.file = file
        self.cwd: str | None = None
        self.attribution = "root"
        self.worktree: str | None = None
        self.branch: str | None = None
        self.model: str | None = None
        self.started: datetime | None = None
        self.ended: datetime | None = None
        self.records = 0
        self.malformed = 0
        self.turns = 0
        self.tool_calls = 0
        self.subagent_files = 0
        self.usage = _zero_usage()
        self.usage_method = "none"
        self.duplicates = 0
        self.resets = 0
        self.partial = False
        self.notes: list[str] = []
        self.skills = _SkillEvidence()
        self.daily: dict[str, dict[str, int]] = defaultdict(_zero_usage)
        self.codex_responses = []
        self.codex_cumulative = {}
        self.has_response_usage = False
        self.seen_records = set()

    def touch(self, when: datetime | None) -> None:
        if when is None:
            return
        if self.started is None or when < self.started:
            self.started = when
        if self.ended is None or when > self.ended:
            self.ended = when

    def add_usage(self, delta: dict[str, int], when: datetime | None) -> None:
        _add_usage(self.usage, delta)
        day = _day(when) or _day(self.started) or "unknown"
        _add_usage(self.daily[day], delta)

    def note(self, text: str) -> None:
        if text not in self.notes:
            self.notes.append(text)

    def to_row(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "session_id": self.session_id,
            "file": self.file,
            "cwd": self.cwd,
            "attribution": self.attribution,
            "worktree": self.worktree,
            "branch": self.branch,
            "model": self.model,
            "started_at": _iso(self.started),
            "ended_at": _iso(self.ended),
            "date": _day(self.started),
            "records": self.records,
            "malformed_records": self.malformed,
            "turns": self.turns,
            "tool_calls": self.tool_calls,
            "subagent_files": self.subagent_files,
            "usage": dict(self.usage),
            "usage_method": self.usage_method,
            "usage_duplicates_dropped": self.duplicates,
            "usage_counter_resets": self.resets,
            "partial": self.partial,
            "notes": list(self.notes),
            "skills": self.skills.as_lists(),
        }


class _Budget:
    def __init__(self, max_file_bytes: int, max_total_bytes: int) -> None:
        self.max_file_bytes = max_file_bytes
        self.remaining = max_total_bytes
        self.exhausted = False

    def file_limit(self) -> int:
        return max(0, min(self.max_file_bytes, self.remaining))

    def consume(self, amount: int) -> None:
        self.remaining -= amount
        if self.remaining <= 0:
            self.exhausted = True


def _new_source_stats(home: Path) -> dict[str, Any]:
    return {
        "home": str(home),
        "exists": home.exists(),
        "files_seen": 0,
        "files_attributed": 0,
        "files_parsed": 0,
        "files_truncated": 0,
        "files_skipped": 0,
        "bytes_read": 0,
        "notes": [],
    }


def _add_note(stats: dict[str, Any], text: str) -> None:
    if text not in stats["notes"]:
        stats["notes"].append(text)


# --------------------------------------------------------------------------
# Codex
# --------------------------------------------------------------------------


def _codex_usage_from(payload: dict[str, Any]) -> dict[str, int]:
    input_tokens = _int(payload.get("input_tokens"))
    cached = min(_int(payload.get("cached_input_tokens")), input_tokens)
    cache_write = _int(payload.get("cache_write_input_tokens"))
    output = _int(payload.get("output_tokens"))
    reasoning = min(_int(payload.get("reasoning_output_tokens")), output)
    uncached = input_tokens - cached
    return {
        "input": uncached,
        "cache_read": cached,
        "cache_write": cache_write,
        "output": output,
        "reasoning": reasoning,
        "total": uncached + cached + cache_write + output,
    }


def _codex_header(path: Path) -> dict[str, Any] | None:
    """Return the first ``session_meta`` payload found in the header bytes."""
    for line, truncated in _iter_lines(path, HEADER_BYTES):
        if truncated:
            return None
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and record.get("type") == "session_meta":
            payload = record.get("payload")
            if isinstance(payload, dict):
                payload = dict(payload)
                payload.setdefault("_timestamp", record.get("timestamp"))
                return payload
            return None
    return None


def _codex_tool_text(payload: dict[str, Any]) -> str | None:
    """Return the shell command text of a Codex tool call (raw or JSON-wrapped)."""
    for key in ("input", "arguments"):
        value = payload.get(key)
        if isinstance(value, str):
            if value.startswith("{"):
                try:
                    value = json.loads(value)
                except ValueError:
                    return value
            else:
                return value
        if isinstance(value, dict):
            command = value.get("command") or value.get("cmd")
            if isinstance(command, list):
                return " ".join(str(part) for part in command)
            if isinstance(command, str):
                return command
    return None


def _parse_codex_file(
    path: Path,
    home: Path,
    header: dict[str, Any],
    attribution: tuple[str, str | None],
    budget: _Budget,
    stats: dict[str, Any],
    session: _Session | None = None,
    seen_responses: set[str] | None = None,
) -> _Session:
    session_id = str(header.get("id") or header.get("session_id") or path.stem)
    session = session or _Session("codex", session_id, _rel(path, home))
    session.cwd = header.get("cwd") if isinstance(header.get("cwd"), str) else None
    session.attribution, session.worktree = attribution
    git = header.get("git")
    if isinstance(git, dict) and isinstance(git.get("branch"), str):
        session.branch = git["branch"]
    session.touch(_parse_ts(header.get("_timestamp")) or _parse_ts(header.get("timestamp")))

    seen_responses = seen_responses if seen_responses is not None else set()
    per_response = session.codex_responses
    cumulative = session.codex_cumulative
    meta_count = 0
    consumed = 0
    limit = budget.file_limit()
    for line, truncated in _iter_lines(path, limit):
        if truncated:
            session.partial = True
            session.note("file truncated at byte limit")
            stats["files_truncated"] += 1
            consumed = limit
            break
        consumed += len(line)
        if not line.strip():
            continue
        # Continuation files may replay a complete prefix of the same session.
        record_key = hashlib.sha256(line.strip()).digest()
        if record_key in session.seen_records:
            session.duplicates += 1
            continue
        session.seen_records.add(record_key)
        session.records += 1
        try:
            record = json.loads(line)
        except ValueError:
            session.malformed += 1
            continue
        if not isinstance(record, dict):
            session.malformed += 1
            continue
        when = _parse_ts(record.get("timestamp"))
        session.touch(when)
        rtype = record.get("type")
        payload = record.get("payload") if isinstance(record.get("payload"), dict) else {}
        ptype = payload.get("type")
        mentioned: set[str] = set()
        if rtype not in _CODEX_ECHO_TYPES and ptype not in _CODEX_ECHO_PAYLOADS:
            mentioned = set(_SKILL_PATH_RE.findall(_decode(line)))
        read: set[str] = set()

        if rtype == "session_meta":
            meta_count += 1
        elif rtype == "turn_context":
            if isinstance(payload.get("model"), str):
                session.model = payload["model"]
        elif rtype == "token_usage_record":
            usage = payload.get("usage")
            if isinstance(usage, dict):
                session.has_response_usage = True
                key = payload.get("response_id")
                key = str(key) if key else f"{session_id}:ordinal:{record.get('ordinal')}:at:{when}"
                if key in seen_responses:
                    session.duplicates += 1
                else:
                    seen_responses.add(key)
                    per_response.append((_codex_usage_from(usage), when))
            else:
                session.malformed += 1
        elif rtype == "event_msg":
            if ptype == "task_started":
                session.turns += 1
            elif ptype == "token_count":
                info = payload.get("info")
                total = info.get("total_token_usage") if isinstance(info, dict) else None
                if isinstance(total, dict):
                    snapshot = _codex_usage_from(total)
                    cumulative[(str(when), tuple(snapshot.values()))] = (snapshot, when)
        elif rtype == "response_item" and ptype in _CODEX_TOOL_TYPES:
            session.tool_calls += 1
            read = _shell_reads(_codex_tool_text(payload))
        session.skills.record(set(), read, mentioned, when)

    budget.consume(consumed)
    stats["bytes_read"] += consumed
    if meta_count > 1:
        session.note(f"resumed session: {meta_count} session_meta records")
    if session.malformed:
        session.partial = True
        session.note("malformed records skipped")
    if not per_response and not cumulative:
        session.note("no usage records found")

    session.usage = _zero_usage()
    session.daily.clear()
    session.resets = 0
    if session.has_response_usage:
        session.usage_method = "codex_token_usage_record"
        for usage, when in per_response:
            session.add_usage(usage, when)
    elif cumulative:
        session.usage_method = "codex_token_count_cumulative"
        previous = _zero_usage()
        for snapshot, when in sorted(cumulative.values(), key=lambda item: _iso(item[1]) or ""):
            if snapshot["total"] < previous["total"]:
                session.resets += 1
                previous = _zero_usage()
            delta = {key: snapshot[key] - previous[key] for key in USAGE_KEYS}
            if all(value == 0 for value in delta.values()):
                session.duplicates += 1
            elif any(value < 0 for value in delta.values()):
                session.resets += 1
                delta = dict(snapshot)
            session.add_usage(delta, when)
            previous = snapshot
    return session


def _collect_codex(
    home: Path,
    attributor: _Attributor,
    budget: _Budget,
    max_files: int,
    errors: list[dict[str, Any]],
) -> tuple[list[_Session], dict[str, Any]]:
    stats = _new_source_stats(home)
    sessions: dict[str, _Session] = {}
    seen_responses: set[str] = set()
    root = home / "sessions"
    if not root.is_dir():
        _add_note(stats, "sessions directory not found")
        return list(sessions.values()), stats
    files = sorted(path for path in root.rglob("*.jsonl") if path.is_file())
    stats["files_seen"] = len(files)
    if len(files) > max_files:
        _add_note(stats, f"file cap reached: inspected {max_files} of {len(files)} files")
        files = files[:max_files]
    for path in files:
        try:
            header = _codex_header(path)
        except OSError as exc:
            errors.append({"source": "codex", "file": _rel(path, home), "message": f"unreadable header: {type(exc).__name__}"})
            continue
        if header is None:
            _add_note(stats, "files without session_meta header were not attributed")
            continue
        attribution = attributor.attribute(header.get("cwd"))
        if attribution is None:
            continue
        stats["files_attributed"] += 1
        if budget.exhausted:
            stats["files_skipped"] += 1
            continue
        try:
            session_id = str(header.get("id") or header.get("session_id") or path.stem)
            session = _parse_codex_file(path, home, header, attribution, budget, stats, sessions.get(session_id), seen_responses)
        except OSError as exc:
            errors.append({"source": "codex", "file": _rel(path, home), "message": f"read failed: {type(exc).__name__}"})
            continue
        stats["files_parsed"] += 1
        sessions[session_id] = session
    return list(sessions.values()), stats


# --------------------------------------------------------------------------
# Claude Code
# --------------------------------------------------------------------------


def _claude_usage_from(usage: dict[str, Any]) -> dict[str, int]:
    uncached = _int(usage.get("input_tokens"))
    cache_read = _int(usage.get("cache_read_input_tokens"))
    cache_write = _int(usage.get("cache_creation_input_tokens"))
    output = _int(usage.get("output_tokens"))
    return {
        "input": uncached,
        "cache_read": cache_read,
        "cache_write": cache_write,
        "output": output,
        "reasoning": 0,
        "total": uncached + cache_read + cache_write + output,
    }


def _claude_header(path: Path) -> dict[str, Any] | None:
    """Return the first record that carries a ``cwd`` within the header bytes."""
    for line, truncated in _iter_lines(path, HEADER_BYTES):
        if truncated:
            return None
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and isinstance(record.get("cwd"), str):
            return record
    return None


def _encode_cwd(path: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]", "-", path)


def _claude_layout(path: Path, projects: Path) -> tuple[str, bool] | None:
    """Return ``(session_id, is_subagent)`` or None for unexpected layouts."""
    try:
        parts = path.relative_to(projects).parts
    except ValueError:
        return None
    if len(parts) == 2:
        return (path.stem, False)
    if len(parts) == 4 and parts[2] == "subagents":
        return (parts[1], True)
    return None


def _parse_claude_file(
    path: Path,
    home: Path,
    session: _Session,
    seen_messages: set[str],
    budget: _Budget,
    stats: dict[str, Any],
) -> None:
    consumed = 0
    limit = budget.file_limit()
    for line, truncated in _iter_lines(path, limit):
        if truncated:
            session.partial = True
            session.note("file truncated at byte limit")
            stats["files_truncated"] += 1
            consumed = limit
            break
        consumed += len(line)
        if not line.strip():
            continue
        session.records += 1
        try:
            record = json.loads(line)
        except ValueError:
            session.malformed += 1
            continue
        if not isinstance(record, dict):
            session.malformed += 1
            continue
        when = _parse_ts(record.get("timestamp"))
        session.touch(when)
        if session.cwd is None and isinstance(record.get("cwd"), str):
            session.cwd = record["cwd"]
        if isinstance(record.get("gitBranch"), str) and record["gitBranch"]:
            session.branch = record["gitBranch"]
        rtype = record.get("type")
        message = record.get("message") if isinstance(record.get("message"), dict) else {}
        mentioned: set[str] = set()
        if rtype not in _CLAUDE_ECHO_TYPES and "toolUseResult" not in record:
            mentioned = set(_SKILL_PATH_RE.findall(_decode(line)))
        invoked: set[str] = set()
        read: set[str] = set()

        if rtype == "user":
            if not record.get("isMeta") and "toolUseResult" not in record and isinstance(message.get("content"), str):
                session.turns += 1
            elif not record.get("isMeta") and "toolUseResult" not in record and isinstance(message.get("content"), list):
                if not any(isinstance(c, dict) and c.get("type") == "tool_result" for c in message["content"]):
                    session.turns += 1
        elif rtype == "assistant":
            if isinstance(message.get("model"), str):
                session.model = message["model"]
            usage = message.get("usage")
            key = message.get("id") or record.get("uuid")
            if isinstance(usage, dict) and key:
                key = str(key)
                if key in seen_messages:
                    session.duplicates += 1
                else:
                    seen_messages.add(key)
                    session.usage_method = "claude_message_id"
                    session.add_usage(_claude_usage_from(usage), when)
            content = message.get("content")
            if isinstance(content, list):
                for block in content:
                    if not isinstance(block, dict) or block.get("type") != "tool_use":
                        continue
                    session.tool_calls += 1
                    name = block.get("name")
                    inputs = block.get("input") if isinstance(block.get("input"), dict) else {}
                    if name == "Skill" and isinstance(inputs.get("skill"), str):
                        invoked.add(_skill_name(inputs["skill"]))
                    elif name == "Read" and isinstance(inputs.get("file_path"), str):
                        read |= set(_SKILL_FILE_RE.findall(inputs["file_path"]))
                    elif name == "Bash":
                        read |= _shell_reads(inputs.get("command"))
        session.skills.record(invoked, read, mentioned, when)

    budget.consume(consumed)
    stats["bytes_read"] += consumed
    if session.malformed:
        session.partial = True
        session.note("malformed records skipped")


def _collect_claude(
    home: Path,
    attributor: _Attributor,
    budget: _Budget,
    max_files: int,
    errors: list[dict[str, Any]],
) -> tuple[list[_Session], dict[str, Any]]:
    stats = _new_source_stats(home)
    projects = home / "projects"
    if not projects.is_dir():
        _add_note(stats, "projects directory not found")
        return [], stats
    prefixes = {_encode_cwd(attributor.repo)} | {_encode_cwd(path) for path in attributor.known}
    files = sorted(path for path in projects.rglob("*.jsonl") if path.is_file())
    stats["files_seen"] = len(files)
    candidates = [
        path
        for path in files
        if any(path.relative_to(projects).parts[0].startswith(prefix) for prefix in prefixes)
    ]
    if len(candidates) > max_files:
        _add_note(stats, f"file cap reached: inspected {max_files} of {len(candidates)} candidate files")
        candidates = candidates[:max_files]
    # Parse main session files before their subagent files so attribution and
    # session identity come from the parent record stream.
    candidates.sort(key=lambda path: (len(path.relative_to(projects).parts), path.as_posix()))

    sessions: dict[str, _Session] = {}
    seen_messages: dict[str, set[str]] = defaultdict(set)
    for path in candidates:
        layout = _claude_layout(path, projects)
        if layout is None:
            _add_note(stats, "files with an unexpected layout were ignored")
            continue
        session_id, is_subagent = layout
        try:
            header = _claude_header(path)
        except OSError as exc:
            errors.append({"source": "claude", "file": _rel(path, home), "message": f"unreadable header: {type(exc).__name__}"})
            continue
        if header is None:
            _add_note(stats, "files without a cwd record in the header were not attributed")
            continue
        attribution = attributor.attribute(header.get("cwd"))
        if attribution is None:
            continue
        stats["files_attributed"] += 1
        if budget.exhausted:
            stats["files_skipped"] += 1
            existing = sessions.get(session_id)
            if existing is not None:
                existing.partial = True
                existing.note("subagent file skipped at total byte limit")
            continue
        session = sessions.get(session_id)
        if session is None:
            session = _Session("claude", session_id, _rel(path, home))
            session.attribution, session.worktree = attribution
            sessions[session_id] = session
            if is_subagent:
                session.note("parent session file missing; built from subagent files")
        if is_subagent:
            session.subagent_files += 1
        try:
            _parse_claude_file(path, home, session, seen_messages[session_id], budget, stats)
        except OSError as exc:
            errors.append({"source": "claude", "file": _rel(path, home), "message": f"read failed: {type(exc).__name__}"})
            session.partial = True
            session.note("a session file failed to read")
            continue
        stats["files_parsed"] += 1
    return list(sessions.values()), stats


# --------------------------------------------------------------------------
# Aggregation
# --------------------------------------------------------------------------


def _sort_key(session: _Session) -> tuple[int, str, str]:
    return (0 if session.started else 1, _iso(session.started) or "", session.session_id)


def _aggregate(
    sessions: list[_Session], inventory: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    totals: dict[str, Any] = {
        "sessions": len(sessions),
        "by_source": {"codex": 0, "claude": 0},
        "by_attribution": {"root": 0, "worktree": 0},
        "by_worktree": defaultdict(int),
        "usage": _zero_usage(),
        "usage_by_source": {"codex": _zero_usage(), "claude": _zero_usage()},
        "partial_sessions": 0,
    }
    daily_usage: dict[tuple[str, str], dict[str, int]] = defaultdict(_zero_usage)
    daily_sessions: dict[tuple[str, str], int] = defaultdict(int)
    skill_rows: dict[str, dict[str, Any]] = {}
    inventory_names = {row["name"] for row in inventory}

    def skill_row(name: str) -> dict[str, Any]:
        row = skill_rows.get(name)
        if row is None:
            row = {
                "name": name,
                "in_inventory": name in inventory_names,
                "invoked": 0,
                "read": 0,
                "mentioned": 0,
                "sessions_with_evidence": 0,
                "sessions_mention_only": 0,
                "last_evidence_at": None,
                "sources": {"codex": 0, "claude": 0},
            }
            skill_rows[name] = row
        return row

    for name in sorted(inventory_names):
        skill_row(name)

    for session in sessions:
        totals["by_source"][session.source] += 1
        totals["by_attribution"][session.attribution] += 1
        if session.worktree:
            totals["by_worktree"][session.worktree] += 1
        _add_usage(totals["usage"], session.usage)
        _add_usage(totals["usage_by_source"][session.source], session.usage)
        if session.partial:
            totals["partial_sessions"] += 1
        start_day = _day(session.started)
        if start_day:
            daily_sessions[(start_day, session.source)] += 1
            daily_sessions[(start_day, "all")] += 1
        for day, usage in session.daily.items():
            if day == "unknown":
                continue
            _add_usage(daily_usage[(day, session.source)], usage)
            _add_usage(daily_usage[(day, "all")], usage)
        evidence = session.skills
        for name in evidence.names():
            row = skill_row(name)
            row["invoked"] += evidence.invoked.get(name, 0)
            row["read"] += evidence.read.get(name, 0)
            row["mentioned"] += evidence.mentioned.get(name, 0)
            has_evidence = name in evidence.invoked or name in evidence.read
            if has_evidence:
                row["sessions_with_evidence"] += 1
                row["sources"][session.source] += 1
                when = evidence.last_evidence.get(name)
                if when is not None and (row["last_evidence_at"] is None or _iso(when) > row["last_evidence_at"]):
                    row["last_evidence_at"] = _iso(when)
            else:
                row["sessions_mention_only"] += 1

    totals["by_worktree"] = dict(sorted(totals["by_worktree"].items()))
    days = sorted(set(daily_usage) | set(daily_sessions))
    daily = [
        {
            "date": day,
            "source": source,
            "sessions": daily_sessions.get((day, source), 0),
            "usage": dict(daily_usage[(day, source)]) if (day, source) in daily_usage else {key: None for key in USAGE_KEYS},
            "usage_observed": (day, source) in daily_usage,
        }
        for day, source in days
    ]
    rows = sorted(skill_rows.values(), key=lambda row: (not row["in_inventory"], row["name"]))
    return totals, daily, rows


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------


def default_codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def default_claude_home() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def collect_telemetry(
    repo: Path,
    *,
    codex_home: Path | None = None,
    claude_home: Path | None = None,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    max_total_bytes: int = DEFAULT_MAX_TOTAL_BYTES,
    max_files: int = DEFAULT_MAX_FILES,
) -> dict[str, Any]:
    """Collect repository-scoped local agent telemetry; see the module docstring."""
    repo = Path(repo).resolve()
    codex_home = Path(codex_home) if codex_home is not None else default_codex_home()
    claude_home = Path(claude_home) if claude_home is not None else default_claude_home()
    errors: list[dict[str, Any]] = []
    worktrees = _git_worktrees(repo, errors)
    repo = Path(worktrees[0]["path"])
    attributor = _Attributor(repo, worktrees)
    budget = _Budget(max_file_bytes, max_total_bytes)

    codex_sessions, codex_stats = _collect_codex(codex_home, attributor, budget, max_files, errors)
    claude_sessions, claude_stats = _collect_claude(claude_home, attributor, budget, max_files, errors)
    sessions = sorted(codex_sessions + claude_sessions, key=_sort_key)
    inventory = _skill_inventory(repo)
    totals, daily, skill_rows = _aggregate(sessions, inventory)

    reasons: list[str] = []
    for label, stats in (("codex", codex_stats), ("claude", claude_stats)):
        if not stats["exists"]:
            reasons.append(f"{label}: home not found")
        if stats["files_truncated"]:
            reasons.append(f"{label}: {stats['files_truncated']} file(s) truncated at {max_file_bytes} bytes")
        if stats["files_skipped"]:
            reasons.append(f"{label}: {stats['files_skipped']} attributed file(s) skipped at total byte limit")
        for note in stats["notes"]:
            if note:
                reasons.append(f"{label}: {note}")
    if totals["partial_sessions"]:
        reasons.append(f"{totals['partial_sessions']} session(s) partial (truncated or malformed records)")
    if errors:
        reasons.append(f"{len(errors)} error(s) recorded")

    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _iso(datetime.now(timezone.utc)),
        "repo": {"path": str(repo), "worktrees": worktrees},
        "sources": {"codex": codex_stats, "claude": claude_stats},
        "coverage": {"complete": not reasons, "reasons": reasons},
        "errors": errors,
        "usage_categories": dict(USAGE_CATEGORIES),
        "sessions": [session.to_row() for session in sessions],
        "totals": totals,
        "daily": daily,
        "skills": {
            "inventory": inventory,
            "rows": skill_rows,
            "evidence_definitions": dict(EVIDENCE_DEFINITIONS),
        },
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print repository-scoped local agent telemetry as JSON.")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--codex-home", type=Path, default=None)
    parser.add_argument("--claude-home", type=Path, default=None)
    parser.add_argument("--max-file-bytes", type=int, default=DEFAULT_MAX_FILE_BYTES)
    parser.add_argument("--max-total-bytes", type=int, default=DEFAULT_MAX_TOTAL_BYTES)
    parser.add_argument("--summary", action="store_true", help="print totals and coverage only")
    args = parser.parse_args(argv)
    result = collect_telemetry(
        args.repo,
        codex_home=args.codex_home,
        claude_home=args.claude_home,
        max_file_bytes=args.max_file_bytes,
        max_total_bytes=args.max_total_bytes,
    )
    if args.summary:
        result = {key: result[key] for key in ("schema_version", "generated_at", "sources", "coverage", "totals")}
    json.dump(result, sys.stdout, indent=2, sort_keys=False)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
