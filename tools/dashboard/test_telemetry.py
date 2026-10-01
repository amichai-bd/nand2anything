"""Synthetic-fixture tests for the local agent telemetry collector.

Fixtures are generated under ``workdir/unit-tests`` and never touch the real
``~/.codex`` or ``~/.claude`` homes.
"""

from __future__ import annotations

from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "tools" / "dashboard"))

import telemetry  # noqa: E402


def _jsonl(path: Path, records: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(record if isinstance(record, str) else json.dumps(record))
            handle.write("\n")


def _codex_meta(cwd: str, session_id: str, ts: str, branch: str | None = "main") -> dict:
    payload = {"id": session_id, "session_id": session_id, "timestamp": ts, "cwd": cwd}
    if branch:
        payload["git"] = {"branch": branch, "commit_hash": "0" * 40, "repository_url": "git@example:repo.git"}
    return {"timestamp": ts, "ordinal": 0, "type": "session_meta", "payload": payload}


def _codex_usage(response_id: str, ts: str, inp: int, cached: int, out: int, reasoning: int = 0) -> dict:
    usage = {
        "input_tokens": inp,
        "cached_input_tokens": cached,
        "cache_write_input_tokens": 0,
        "output_tokens": out,
        "reasoning_output_tokens": reasoning,
        "total_tokens": inp + out,
    }
    return {
        "timestamp": ts,
        "type": "token_usage_record",
        "payload": {"response_id": response_id, "turn_id": "t1", "usage": usage},
    }


def _codex_token_count(ts: str, inp: int, cached: int, out: int) -> dict:
    total = {
        "input_tokens": inp,
        "cached_input_tokens": cached,
        "cache_write_input_tokens": 0,
        "output_tokens": out,
        "reasoning_output_tokens": 0,
        "total_tokens": inp + out,
    }
    return {
        "timestamp": ts,
        "type": "event_msg",
        "payload": {"type": "token_count", "info": {"total_token_usage": total, "last_token_usage": total}},
    }


def _codex_exec(ts: str, command: str, call_id: str = "c1") -> dict:
    return {
        "timestamp": ts,
        "type": "response_item",
        "payload": {"type": "custom_tool_call", "name": "exec", "call_id": call_id, "input": json.dumps({"cmd": command})},
    }


def _codex_exec_output(ts: str, text: str) -> dict:
    return {
        "timestamp": ts,
        "type": "response_item",
        "payload": {"type": "custom_tool_call_output", "call_id": "c1", "output": text},
    }


def _codex_message(ts: str, text: str) -> dict:
    return {
        "timestamp": ts,
        "type": "response_item",
        "payload": {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": text}]},
    }


def _claude_assistant(cwd: str, session: str, ts: str, message_id: str, usage: dict, content: list, uuid: str) -> dict:
    return {
        "type": "assistant",
        "cwd": cwd,
        "sessionId": session,
        "gitBranch": "72-work",
        "timestamp": ts,
        "uuid": uuid,
        "message": {"id": message_id, "model": "claude-fable-5-1", "role": "assistant", "usage": usage, "content": content},
    }


def _claude_user(cwd: str, session: str, ts: str, text: str, uuid: str) -> dict:
    return {
        "type": "user",
        "cwd": cwd,
        "sessionId": session,
        "gitBranch": "72-work",
        "timestamp": ts,
        "uuid": uuid,
        "message": {"role": "user", "content": text},
    }


class TelemetryFixture:
    """A fake repository with one linked worktree plus Codex and Claude homes."""

    def __init__(self, base: Path) -> None:
        self.base = base
        self.repo = base / "repo"
        self.repo.mkdir()
        self._git("init", "-q", "-b", "main")
        self._git("config", "user.email", "fixture@example.invalid")
        self._git("config", "user.name", "Fixture")
        skills = self.repo / ".agents" / "skills"
        for name in ("agent-flow", "rtl-coder", "dv-python"):
            skill = skills / name / "SKILL.md"
            skill.parent.mkdir(parents=True)
            skill.write_text(f"---\nname: {name}\ndescription: Procedure for {name}.\n---\n\n# {name}\n")
        (self.repo / "README.md").write_text("fixture\n")
        self._git("add", ".")
        self._git("commit", "-q", "-m", "fixture")
        self.worktree = self.repo / "worktrees" / "7-feature"
        self._git("worktree", "add", "-q", "-b", "7-feature", str(self.worktree))
        self.sibling = base / "repo-other"
        self.sibling.mkdir()
        self.codex_home = base / "codex"
        self.claude_home = base / "claude"
        (self.codex_home / "sessions").mkdir(parents=True)
        (self.claude_home / "projects").mkdir(parents=True)

    def _git(self, *args: str) -> None:
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True, timeout=30)

    def codex_file(self, name: str) -> Path:
        return self.codex_home / "sessions" / "2026" / "09" / "10" / name

    def claude_dir(self, cwd: Path) -> Path:
        return self.claude_home / "projects" / telemetry._encode_cwd(str(cwd))

    def write_default(self) -> None:
        root = str(self.repo)
        wt = str(self.worktree)
        skill = ".agents/skills/agent-flow/SKILL.md"
        # Root Codex session: per-response usage with a duplicate response id,
        # a shell read of a skill, a mention-only skill, and an echoed output.
        _jsonl(
            self.codex_file("rollout-root.jsonl"),
            [
                _codex_meta(root, "codex-root", "2026-09-10T08:00:00.000Z"),
                {"timestamp": "2026-09-10T08:00:01.000Z", "type": "turn_context", "payload": {"model": "gpt-test", "cwd": root}},
                {"timestamp": "2026-09-10T08:00:01.000Z", "type": "event_msg", "payload": {"type": "task_started"}},
                _codex_exec("2026-09-10T08:00:02.000Z", f"sed -n 1,80p {skill}"),
                _codex_exec_output("2026-09-10T08:00:03.000Z", "echo mentions .agents/skills/dv-python/SKILL.md only"),
                _codex_usage("resp-1", "2026-09-10T08:00:04.000Z", inp=1000, cached=600, out=100, reasoning=40),
                _codex_usage("resp-1", "2026-09-10T08:00:04.000Z", inp=1000, cached=600, out=100, reasoning=40),
                _codex_message("2026-09-10T08:00:05.000Z", "See .agents/skills/rtl-coder before RTL work."),
                _codex_usage("resp-2", "2026-09-11T00:30:00.000Z", inp=500, cached=0, out=50),
                {"timestamp": "2026-09-11T00:30:01.000Z", "type": "event_msg", "payload": {"type": "task_started"}},
            ],
        )
        # Worktree Codex session: cumulative counters only, with a repeated
        # snapshot and a counter reset.
        _jsonl(
            self.codex_file("rollout-worktree.jsonl"),
            [
                _codex_meta(wt, "codex-wt", "2026-09-10T09:00:00.000Z", branch="7-feature"),
                _codex_token_count("2026-09-10T09:00:01.000Z", inp=100, cached=20, out=10),
                _codex_token_count("2026-09-10T09:00:02.000Z", inp=100, cached=20, out=10),
                _codex_token_count("2026-09-10T09:00:03.000Z", inp=300, cached=120, out=30),
                _codex_token_count("2026-09-10T09:00:04.000Z", inp=50, cached=0, out=5),
            ],
        )
        # Sibling repository: same prefix, must be excluded.
        _jsonl(
            self.codex_file("rollout-sibling.jsonl"),
            [
                _codex_meta(str(self.sibling), "codex-sibling", "2026-09-10T10:00:00.000Z"),
                _codex_usage("resp-9", "2026-09-10T10:00:01.000Z", inp=999999, cached=0, out=1),
            ],
        )
        # Malformed and partial records.
        _jsonl(
            self.codex_file("rollout-broken.jsonl"),
            [
                _codex_meta(root, "codex-broken", "2026-09-12T08:00:00.000Z", branch=None),
                "{not json",
                {"timestamp": "2026-09-12T08:00:01.000Z", "type": "token_usage_record", "payload": {"usage": "oops"}},
                _codex_usage("resp-3", "2026-09-12T08:00:02.000Z", inp=10, cached=0, out=1),
            ],
        )
        # No header: never attributed.
        _jsonl(self.codex_file("rollout-noheader.jsonl"), [{"type": "event_msg", "payload": {"type": "task_started"}}])

        # Claude root session with repeated message id, Skill invoke, Read and
        # Bash read evidence, plus a subagent file and a sibling project.
        usage = {"input_tokens": 10, "cache_creation_input_tokens": 200, "cache_read_input_tokens": 3000, "output_tokens": 40}
        session_dir = self.claude_dir(self.repo)
        _jsonl(
            session_dir / "claude-root.jsonl",
            [
                _claude_user(root, "claude-root", "2026-09-10T11:00:00.000Z", "Follow .agents/skills/rtl-coder later.", "u1"),
                _claude_assistant(
                    root, "claude-root", "2026-09-10T11:00:01.000Z", "msg-1", usage,
                    [{"type": "tool_use", "name": "Skill", "input": {"skill": "anthropic:agent-flow"}}], "a1",
                ),
                _claude_assistant(
                    root, "claude-root", "2026-09-10T11:00:02.000Z", "msg-1", usage,
                    [{"type": "tool_use", "name": "Read", "input": {"file_path": f"{root}/{skill}"}}], "a2",
                ),
                {
                    "type": "user", "cwd": root, "sessionId": "claude-root", "timestamp": "2026-09-10T11:00:03.000Z",
                    "uuid": "u2", "toolUseResult": {"file": {"filePath": f"{root}/.agents/skills/dv-python/SKILL.md"}},
                    "message": {"role": "user", "content": [{"type": "tool_result", "content": "x .agents/skills/dv-python x"}]},
                },
                {"type": "attachment", "cwd": root, "sessionId": "claude-root", "timestamp": "2026-09-10T11:00:03.500Z", "uuid": "at1", "attachment": {"text": ".agents/skills/dv-python"}},
                _claude_assistant(
                    root, "claude-root", "2026-09-10T11:00:04.000Z", "msg-2",
                    {"input_tokens": 5, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 100, "output_tokens": 7},
                    [{"type": "tool_use", "name": "Bash", "input": {"command": f"cat {skill} | head"}}], "a3",
                ),
            ],
        )
        _jsonl(
            session_dir / "claude-root" / "subagents" / "agent-abc.jsonl",
            [
                _claude_assistant(
                    root, "claude-root", "2026-09-10T11:05:00.000Z", "msg-sub",
                    {"input_tokens": 1, "cache_creation_input_tokens": 2, "cache_read_input_tokens": 3, "output_tokens": 4},
                    [{"type": "text", "text": "done"}], "s1",
                ),
            ],
        )
        _jsonl(
            self.claude_dir(self.sibling) / "claude-sibling.jsonl",
            [_claude_assistant(str(self.sibling), "claude-sibling", "2026-09-10T12:00:00.000Z", "msg-x", usage, [], "x1")],
        )

    def snapshot(self) -> dict:
        result = {}
        for home in (self.codex_home, self.claude_home):
            for path in sorted(home.rglob("*")):
                stat = path.stat()
                result[str(path)] = (stat.st_size, stat.st_mtime_ns)
        return result


class TelemetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        parent = REPO_ROOT / "workdir" / "unit-tests"
        parent.mkdir(parents=True, exist_ok=True)
        cls.tempdir = tempfile.TemporaryDirectory(dir=parent, prefix="telemetry-")
        cls.fixture = TelemetryFixture(Path(cls.tempdir.name))
        cls.fixture.write_default()
        cls.before = cls.fixture.snapshot()
        cls.result = telemetry.collect_telemetry(
            cls.fixture.repo, codex_home=cls.fixture.codex_home, claude_home=cls.fixture.claude_home
        )

    @classmethod
    def tearDownClass(cls) -> None:
        cls.tempdir.cleanup()

    def session(self, session_id: str) -> dict:
        matches = [row for row in self.result["sessions"] if row["session_id"] == session_id]
        self.assertEqual(len(matches), 1, session_id)
        return matches[0]

    def test_result_is_json_serializable_and_versioned(self) -> None:
        text = json.dumps(self.result)
        self.assertEqual(json.loads(text)["schema_version"], telemetry.SCHEMA_VERSION)
        for key in ("repo", "sources", "coverage", "errors", "usage_categories", "sessions", "totals", "daily", "skills"):
            self.assertIn(key, self.result)

    def test_source_homes_are_not_modified(self) -> None:
        self.assertEqual(self.fixture.snapshot(), self.before)

    def test_attribution_includes_worktrees_and_excludes_siblings(self) -> None:
        ids = {row["session_id"] for row in self.result["sessions"]}
        self.assertEqual(ids, {"codex-root", "codex-wt", "codex-broken", "claude-root"})
        self.assertEqual(self.session("codex-root")["attribution"], "root")
        wt = self.session("codex-wt")
        self.assertEqual((wt["attribution"], wt["worktree"], wt["branch"]), ("worktree", "7-feature", "7-feature"))
        self.assertEqual(self.result["totals"]["by_worktree"], {"7-feature": 1})
        self.assertEqual(self.result["totals"]["by_attribution"], {"root": 3, "worktree": 1})
        names = {row["name"] for row in self.result["repo"]["worktrees"]}
        self.assertEqual(names, {"root", "7-feature"})
        codex = self.result["sources"]["codex"]
        self.assertEqual((codex["files_seen"], codex["files_attributed"], codex["files_parsed"]), (5, 3, 3))
        claude = self.result["sources"]["claude"]
        self.assertEqual((claude["files_seen"], claude["files_attributed"], claude["files_parsed"]), (3, 2, 2))

    def test_repo_argument_may_be_a_linked_worktree(self) -> None:
        result = telemetry.collect_telemetry(
            self.fixture.worktree, codex_home=self.fixture.codex_home, claude_home=self.fixture.claude_home
        )
        self.assertEqual(result["repo"]["path"], str(self.fixture.repo))
        self.assertEqual(result["totals"]["by_attribution"], self.result["totals"]["by_attribution"])

    def test_codex_per_response_usage_deduplicates_and_splits_cache(self) -> None:
        row = self.session("codex-root")
        self.assertEqual(row["usage_method"], "codex_token_usage_record")
        self.assertEqual(row["usage_duplicates_dropped"], 1)
        self.assertEqual(
            row["usage"],
            {"input": 900, "cache_read": 600, "cache_write": 0, "output": 150, "reasoning": 40, "total": 1650},
        )
        self.assertEqual(row["turns"], 2)
        self.assertEqual(row["tool_calls"], 1)
        self.assertEqual(row["model"], "gpt-test")
        self.assertEqual((row["started_at"], row["ended_at"]), ("2026-09-10T08:00:00Z", "2026-09-11T00:30:01Z"))

    def test_codex_cumulative_counters_handle_duplicates_and_resets(self) -> None:
        row = self.session("codex-wt")
        self.assertEqual(row["usage_method"], "codex_token_count_cumulative")
        self.assertEqual(row["usage_duplicates_dropped"], 1)
        self.assertEqual(row["usage_counter_resets"], 1)
        self.assertEqual(
            row["usage"],
            {"input": 230, "cache_read": 120, "cache_write": 0, "output": 35, "reasoning": 0, "total": 385},
        )

    def test_claude_usage_counts_each_message_once_and_includes_subagents(self) -> None:
        row = self.session("claude-root")
        self.assertEqual(row["usage_method"], "claude_message_id")
        self.assertEqual(row["usage_duplicates_dropped"], 1)
        self.assertEqual(row["subagent_files"], 1)
        self.assertEqual(
            row["usage"],
            {"input": 16, "cache_read": 3103, "cache_write": 202, "output": 51, "reasoning": 0, "total": 3372},
        )
        self.assertEqual(row["turns"], 1)
        self.assertEqual(row["tool_calls"], 3)
        self.assertEqual(row["branch"], "72-work")
        self.assertEqual(row["model"], "claude-fable-5-1")

    def test_malformed_records_mark_partial_and_coverage(self) -> None:
        row = self.session("codex-broken")
        self.assertTrue(row["partial"])
        self.assertEqual(row["malformed_records"], 2)
        self.assertEqual(row["usage"]["total"], 11)
        self.assertFalse(self.result["coverage"]["complete"])
        self.assertTrue(any("partial" in reason for reason in self.result["coverage"]["reasons"]))
        self.assertEqual(self.result["totals"]["partial_sessions"], 1)
        self.assertIn("files without session_meta header were not attributed", self.result["sources"]["codex"]["notes"])

    def test_skill_evidence_separates_invoked_read_and_mentions(self) -> None:
        inventory = [row["name"] for row in self.result["skills"]["inventory"]]
        self.assertEqual(inventory, ["agent-flow", "dv-python", "rtl-coder"])
        self.assertEqual(self.result["skills"]["inventory"][0]["description"], "Procedure for agent-flow.")
        codex = self.session("codex-root")["skills"]
        self.assertEqual(codex, {"invoked": [], "read": ["agent-flow"], "mentioned": ["rtl-coder"]})
        claude = self.session("claude-root")["skills"]
        self.assertEqual(claude, {"invoked": ["agent-flow"], "read": ["agent-flow"], "mentioned": ["rtl-coder"]})
        rows = {row["name"]: row for row in self.result["skills"]["rows"]}
        self.assertEqual(set(rows), {"agent-flow", "dv-python", "rtl-coder"})
        agent_flow = rows["agent-flow"]
        self.assertEqual((agent_flow["invoked"], agent_flow["read"], agent_flow["mentioned"]), (1, 3, 0))
        self.assertEqual(agent_flow["sessions_with_evidence"], 2)
        self.assertEqual(agent_flow["sources"], {"codex": 1, "claude": 1})
        self.assertEqual(agent_flow["last_evidence_at"], "2026-09-10T11:00:04Z")
        rtl = rows["rtl-coder"]
        self.assertEqual((rtl["invoked"], rtl["read"], rtl["mentioned"], rtl["sessions_with_evidence"], rtl["sessions_mention_only"]), (0, 0, 2, 0, 2))
        dv = rows["dv-python"]
        self.assertEqual((dv["invoked"], dv["read"], dv["mentioned"], dv["sessions_mention_only"]), (0, 0, 0, 0))
        self.assertTrue(all(row["in_inventory"] for row in rows.values()))

    def test_daily_rows_bucket_usage_by_record_date(self) -> None:
        daily = {(row["date"], row["source"]): row for row in self.result["daily"]}
        self.assertEqual(daily[("2026-09-10", "codex")]["sessions"], 2)
        self.assertEqual(daily[("2026-09-10", "codex")]["usage"]["total"], 1100 + 385)
        self.assertEqual(daily[("2026-09-11", "codex")]["sessions"], 0)
        self.assertEqual(daily[("2026-09-11", "codex")]["usage"]["total"], 550)
        self.assertEqual(daily[("2026-09-10", "all")]["sessions"], 3)
        self.assertEqual(daily[("2026-09-12", "all")]["usage"]["total"], 11)
        dates = [row["date"] for row in self.result["daily"]]
        self.assertEqual(dates, sorted(dates))

    def test_totals_match_session_sum(self) -> None:
        expected = {key: 0 for key in telemetry.USAGE_KEYS}
        for row in self.result["sessions"]:
            for key in telemetry.USAGE_KEYS:
                expected[key] += row["usage"][key]
        self.assertEqual(self.result["totals"]["usage"], expected)
        self.assertEqual(self.result["totals"]["by_source"], {"codex": 3, "claude": 1})

    def test_file_byte_bound_truncates_and_reports(self) -> None:
        result = telemetry.collect_telemetry(
            self.fixture.repo, codex_home=self.fixture.codex_home, claude_home=self.fixture.claude_home, max_file_bytes=700
        )
        self.assertGreater(result["sources"]["codex"]["files_truncated"], 0)
        truncated = [row for row in result["sessions"] if "file truncated at byte limit" in row["notes"]]
        self.assertTrue(truncated and all(row["partial"] for row in truncated))
        self.assertFalse(result["coverage"]["complete"])
        self.assertTrue(any("truncated" in reason for reason in result["coverage"]["reasons"]))

    def test_total_byte_bound_skips_remaining_files(self) -> None:
        result = telemetry.collect_telemetry(
            self.fixture.repo, codex_home=self.fixture.codex_home, claude_home=self.fixture.claude_home, max_total_bytes=1
        )
        skipped = result["sources"]["codex"]["files_skipped"] + result["sources"]["claude"]["files_skipped"]
        self.assertEqual(skipped, 4)
        self.assertTrue(any("skipped" in reason for reason in result["coverage"]["reasons"]))

    def test_missing_homes_report_unavailable(self) -> None:
        missing = Path(self.tempdir.name) / "missing"
        result = telemetry.collect_telemetry(self.fixture.repo, codex_home=missing / "codex", claude_home=missing / "claude")
        self.assertFalse(result["sources"]["codex"]["exists"])
        self.assertEqual(result["sessions"], [])
        self.assertFalse(result["coverage"]["complete"])
        self.assertEqual(len(result["skills"]["inventory"]), 3)
        self.assertEqual([row["name"] for row in result["skills"]["rows"]], ["agent-flow", "dv-python", "rtl-coder"])

    def test_no_transcript_bodies_in_output(self) -> None:
        text = json.dumps(self.result)
        self.assertNotIn("Follow .agents/skills/rtl-coder later.", text)
        self.assertNotIn("See .agents/skills/rtl-coder before RTL work.", text)
        self.assertNotIn("echo mentions", text)

    def test_cli_summary(self) -> None:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            status = telemetry.main(
                ["--repo", str(self.fixture.repo), "--codex-home", str(self.fixture.codex_home),
                 "--claude-home", str(self.fixture.claude_home), "--summary"]
            )
        self.assertEqual(status, 0)
        summary = json.loads(buffer.getvalue())
        self.assertEqual(set(summary), {"schema_version", "generated_at", "sources", "coverage", "totals"})


if __name__ == "__main__":
    unittest.main()


class TelemetryBoundaryTests(unittest.TestCase):
    def setUp(self):
        parent = Path('workdir/unit-tests')
        parent.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.fixture = TelemetryFixture(Path(self.temp.name).resolve())

    def collect(self):
        f = self.fixture
        return telemetry.collect_telemetry(f.repo, codex_home=f.codex_home, claude_home=f.claude_home)

    def test_continuations_and_inherited_fork_responses(self):
        f = self.fixture
        at = '2026-09-10T08:00:00Z'
        meta = _codex_meta(str(f.repo), 'same-session', at)
        usage = _codex_usage('same-response', at, 100, 0, 10)
        _jsonl(f.codex_file('a.jsonl'), [meta, usage])
        _jsonl(f.codex_file('continuation.jsonl'), [meta, usage, _codex_usage('new-response', at, 50, 0, 5)])
        result = self.collect()
        self.assertEqual(result['totals']['sessions'], 1)
        self.assertEqual(result['totals']['usage']['total'], 165)
        _jsonl(f.codex_file('fork.jsonl'), [_codex_meta(str(f.repo), 'fork', at), usage, _codex_usage('fork-response', at, 10, 0, 1)])
        result = self.collect()
        self.assertEqual(result['totals']['sessions'], 2)
        self.assertEqual(result['totals']['usage']['total'], 176)

    def test_cumulative_continuation_replays_are_not_resets(self):
        f = self.fixture
        meta = _codex_meta(str(f.repo), 'same', '2026-09-10T08:00:00Z')
        first = _codex_token_count('2026-09-10T08:01:00Z', 100, 0, 10)
        second = _codex_token_count('2026-09-10T08:02:00Z', 150, 0, 15)
        _jsonl(f.codex_file('a.jsonl'), [meta, first, second])
        _jsonl(f.codex_file('b.jsonl'), [meta, first, second, _codex_token_count('2026-09-10T08:03:00Z', 200, 0, 20)])
        result = self.collect()
        self.assertEqual(result['totals']['usage']['total'], 220)
        self.assertEqual(result['sessions'][0]['usage_counter_resets'], 0)

    def test_unattributed_header_and_missing_directory_are_partial(self):
        f = self.fixture
        _jsonl(f.codex_file('no-header.jsonl'), [{'type': 'event_msg'}])
        self.assertFalse(self.collect()['coverage']['complete'])
        f.codex_file('no-header.jsonl').unlink()
        (f.codex_home/'sessions').rename(f.codex_home/'saved-sessions')
        result = self.collect()
        self.assertFalse(result['coverage']['complete'])
        self.assertTrue(any('sessions directory' in reason for reason in result['coverage']['reasons']))

    def test_unknown_day_differs_from_measured_zero(self):
        f = self.fixture
        for name, date, records in [
            ('known', '2026-09-10', [_codex_usage('known', '2026-09-10T08:01:00Z', 100, 0, 10)]),
            ('unknown', '2026-09-11', []),
            ('zero', '2026-09-12', [_codex_usage('zero', '2026-09-12T08:01:00Z', 0, 0, 0)]),
        ]:
            _jsonl(f.codex_file(name+'.jsonl'), [_codex_meta(str(f.repo), name, date+'T08:00:00Z'), *records])
        days = {d['date']: d for d in self.collect()['daily'] if d['source'] == 'all'}
        self.assertEqual(days['2026-09-10']['usage']['total'], 110)
        self.assertIsNone(days['2026-09-11']['usage']['total'])
        self.assertFalse(days['2026-09-11']['usage_observed'])
        self.assertEqual(days['2026-09-12']['usage']['total'], 0)
        self.assertTrue(days['2026-09-12']['usage_observed'])
