"""Metric, transport, committed-content and headless interaction contracts."""

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from app import Dashboard, Details, FileDetails
from dashboard import parser
from data import (
    CollectionError,
    GitHub,
    Runner,
    bucket_span,
    buckets,
    collect_git,
    collect_github,
    delivery_samples,
    histogram,
    read_blob,
    stamp,
)
from textual.widgets import DataTable, Input, Select, Static, TabbedContent, Tree


def setUpModule():
    Path("workdir/dashboard").mkdir(parents=True, exist_ok=True)


NOW = datetime(2026, 9, 18, 12, tzinfo=timezone.utc)


class Metrics(unittest.TestCase):
    def test_timing_deduplicates_and_rejects_invalid(self):
        issue = {"id": "I_9", "number": 2, "created_at": "2026-09-01T00:00:00Z"}
        prs = [
            {"number": n, "state": state, "merged_at": merged}
            for n, state, merged in [
                (1, "merged", "2026-09-02T00:00:00Z"),
                (2, "merged", "2026-09-03T00:00:00Z"),
                (3, "open", "2026-09-02T00:00:00Z"),
                (4, "merged", "2026-08-01T00:00:00Z"),
            ]
        ]
        result = delivery_samples(prs, {n: [issue] for n in range(1, 5)})
        self.assertEqual([(x["pr"], x["hours"]) for x in result], [(1, 24)])
        self.assertEqual(delivery_samples([], {}), [])

    def test_window_and_histogram_boundaries(self):
        self.assertEqual(
            sum(buckets(["invalid", NOW.isoformat(), "2020-01-01T00:00:00Z"], NOW, 7)),
            1,
        )
        self.assertEqual([n for _, n in histogram([0, 6, 24, 72, 168])], [1] * 5)
        self.assertEqual(
            [bucket_span(d) for d in (7, 30, 90)], ["21 h", "3.75 d", "11.25 d"]
        )

    def test_default_window_is_seven_days(self):
        self.assertEqual(parser().parse_args([]).days, 7)
        self.assertEqual(parser().parse_args(["--days", "90"]).days, 90)
        self.assertIn("default: 7", parser().format_help())

    def test_pagination_and_partial(self):
        api = GitHub("https://example.com/a/b", Runner(), pages=2)
        with patch.object(api, "get", side_effect=[[{}] * 100, [{"number": 3}]]) as get:
            self.assertEqual(len(api.listing("/issues")), 101)
            self.assertIn("page=2", get.call_args.args[0])
            self.assertFalse(api.notes)
        with patch.object(api, "get", return_value=[{}] * 100):
            self.assertEqual(len(api.listing("/issues")), 200)
            self.assertIn("PARTIAL", api.notes[0])
        with patch.object(api, "get", return_value=[]):
            self.assertEqual(api.listing("/issues"), [])
        with patch.object(api, "get", return_value={"message": "denied"}):
            self.assertRaises(CollectionError, api.listing, "/issues")

    def test_repository_url_is_https_owner_repo_without_credentials(self):
        api = GitHub("https://github.example/own/repo.git", Runner())
        self.assertEqual((api.host, api.base), ("github.example", "repos/own/repo"))
        for project in (
            "http://github.com/a/b",
            "https://github.com/a",
            "https://github.com/a/b/c",
            "https://token@github.com/a/b",
            "https://github.com/a/b?x=1",
            "https://github.com/a/b#x",
        ):
            with self.subTest(project=project):
                self.assertRaises(CollectionError, GitHub, project, Runner())

    def test_collect_github_normalizes_records_and_bounds_links(self):
        issue = {
            "node_id": "I_1", "number": 1, "title": "Issue", "state": "closed",
            "created_at": "2026-09-01T00:00:00Z", "html_url": "https://h/o/r/issues/1",
            "body": "text", "labels": [{"name": "docs"}, {"bad": 1}],
        }
        pr_row = {"pull_request": {}, "number": 2, "state": "open"}
        pulls = [
            {"node_id": "PR_2", "number": 2, "title": "Merged", "state": "closed",
             "created_at": "2026-09-01T00:00:00Z", "merged_at": "2026-09-01T06:00:00Z",
             "draft": False, "labels": []},
            {"node_id": "PR_3", "number": 3, "title": "Closed", "state": "closed",
             "merged_at": None, "labels": []},
            {"node_id": "PR_4", "number": 4, "title": "Older merge", "state": "closed",
             "merged_at": "2026-08-01T00:00:00Z", "labels": []},
        ]
        closing = {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {
            "totalCount": 1,
            "nodes": [{"id": "I_1", "number": 1, "createdAt": "2026-09-01T00:00:00Z",
                       "repository": {"nameWithOwner": "o/r"}}]}}}}}
        calls = []

        class Fake:
            def run(self, args, cwd=None, payload=None):
                calls.append(args)
                endpoint = args[-1]
                if "graphql" in args:
                    return json.dumps(closing).encode()
                if "/issues?" in endpoint:
                    return json.dumps([issue, pr_row]).encode()
                return json.dumps(pulls).encode()

        result = collect_github("https://github.com/o/r", Fake(), 3, 1)
        self.assertEqual([x["number"] for x in result["issues"]], [1])
        row = result["issues"][0]
        self.assertEqual(
            (row["id"], row["state"], row["url"], row["body"], row["labels"]),
            ("I_1", "closed", "https://h/o/r/issues/1", "text", ["docs"]),
        )
        self.assertEqual([x["state"] for x in result["prs"]], ["merged", "closed", "merged"])
        self.assertEqual([(x["pr"], x["hours"]) for x in result["samples"]], [(2, 6)])
        self.assertIn("PARTIAL: closing links checked for 1/2 merged PRs", result["notes"])
        self.assertIn("1 issues · 3 PRs · 1 closing-link queries", result["coverage"])
        graphql = [args for args in calls if "graphql" in args]
        self.assertEqual(len(graphql), 1)
        self.assertEqual(graphql[0][:4], ["gh", "api", "--hostname", "github.com"])
        self.assertIn("number=2", graphql[0])
        for args in calls:
            if "graphql" not in args:
                self.assertEqual(args[4:6], ["--method", "GET"])

    def test_closing_issue_response_is_validated(self):
        api = GitHub("https://github.com/o/r", Runner())
        many = {"data": {"repository": {"pullRequest": {"closingIssuesReferences": {
            "totalCount": 101, "nodes": [{"id": "I_1", "number": 1}]}}}}}
        with patch.object(api, "call", return_value=many):
            self.assertEqual(len(api.closing_issues(5)), 1)
            self.assertIn("PARTIAL", api.notes[0])
        for bad in ({}, {"data": {"repository": None}}, {"data": {"repository": {
                "pullRequest": {"closingIssuesReferences": {"nodes": {}}}}}}):
            with self.subTest(bad=bad), patch.object(api, "call", return_value=bad):
                self.assertRaises(CollectionError, api.closing_issues, 5)

    def test_errors_do_not_echo_secret_stderr(self):
        response = subprocess.CompletedProcess([], 1, b"", b"token=private")
        with patch("data.subprocess.run", return_value=response):
            with self.assertRaises(CollectionError) as error:
                Runner().run(["gh"])
            self.assertNotIn("private", str(error.exception))
        with patch(
            "data.subprocess.run", side_effect=subprocess.TimeoutExpired("gh", 1)
        ):
            self.assertRaises(CollectionError, Runner().run, ["gh"])
        response = subprocess.CompletedProcess([], 0, b"not json", b"")
        with patch("data.subprocess.run", return_value=response):
            self.assertRaises(CollectionError, GitHub("https://github.com/o/r", Runner()).get, "/issues")

    def test_committed_history_binary_unicode_and_early_buckets(self):
        with tempfile.TemporaryDirectory(dir="workdir/dashboard") as tmp:
            root = Path(tmp)

            def git(*args):
                return (
                    subprocess.check_output(
                        ["git", "-C", tmp, *args], stderr=subprocess.DEVNULL
                    )
                    .decode()
                    .strip()
                )

            git("init")
            git("config", "user.name", "Fixture")
            git("config", "user.email", "fixture@example.invalid")
            (root / "sample.py").write_text("one\ntwo\n")
            (root / "raw.bin").write_bytes(b"\0abc")
            (root / "noext").write_text("last")
            git("add", ".")
            import os

            with patch.dict(
                os.environ,
                {
                    "GIT_AUTHOR_DATE": "2026-09-16T12:00:00Z",
                    "GIT_COMMITTER_DATE": "2026-09-16T12:00:00Z",
                },
            ):
                git("commit", "-m", "fixture")
            (root / "sample.py").write_text("uncommitted\n" * 99)
            data = collect_git(root, "HEAD", NOW, 30, Runner())
            self.assertEqual((data["files"], data["loc"], data["binary"]), (3, 3, 1))
            self.assertEqual(stamp(data["first_commit"]), stamp("2026-09-16T12:00:00Z"))
            self.assertEqual(data["history"][0]["commits"], 0)
            self.assertEqual(data["history"][-1]["loc"], 3)
            oid = next(x["oid"] for x in data["entries"] if x["path"] == "raw.bin")
            self.assertIsNone(read_blob(root, oid, Runner())[0])
            runner = Runner()
            original = runner.run

            def shallow(args, **kwargs):
                if "--is-shallow-repository" in args:
                    return b"true\n"
                return original(args, **kwargs)

            with patch.object(runner, "run", side_effect=shallow):
                partial = collect_git(root, "HEAD", NOW, 30, runner)
            self.assertIsNone(partial["history"][0]["files"])
            self.assertIsNone(partial["history"][0]["commits"])
            self.assertEqual(partial["history"][-1]["loc"], 3)
            # Shallow: the grafted root is not the first commit, so history start is unknown.
            self.assertIsNone(partial["first_commit"])
            self.assertIn("SHALLOW: only locally available history", partial["notes"])


class UI(unittest.IsolatedAsyncioTestCase):
    async def test_navigation_filters_details_resize_refresh(self):
        app = Dashboard(parser().parse_args(["--demo", "--refresh", "0"]))
        async with app.run_test(size=(140, 52)) as pilot:
            await pilot.pause()
            self.assertEqual(app.generation, 7)
            await pilot.press("2")
            self.assertEqual(app.query_one("#tabs", TabbedContent).active, "issues")
            table = app.query_one("#table-issues", DataTable)
            app.query_one("#state-issues", Select).value = "open"
            await pilot.pause()
            self.assertEqual(table.row_count, 6)
            app.query_one("#filter-issues", Input).value = "24"
            await pilot.pause()
            self.assertEqual(table.row_count, 1)
            table.focus()
            await pilot.press("enter")
            self.assertIsInstance(app.screen, Details)
            await pilot.press("escape", "1")
            await pilot.resize_terminal(65, 30)
            self.assertTrue(app.has_class("narrow"))
            self.assertEqual(app.days, 7)
            await pilot.press("w")
            await pilot.pause()
            self.assertEqual(app.days, 30)
            self.assertEqual(app.generation, 8)
            await pilot.resize_terminal(140, 52)
            await pilot.pause()
            Path("workdir/dashboard/demo.svg").write_text(app.export_screenshot())
            await pilot.press("q")

    async def test_overview_ranges_bucket_span_and_history_start(self):
        app = Dashboard(parser().parse_args(["--demo", "--refresh", "0"]))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            window = str(app.query_one("#window", Static).renderable)
            self.assertIn("21 h per chart bucket", window)
            # Demo first commit predates the window: no history-begins note.
            self.assertNotIn("history begins", window)
            self.assertIn("issues / 21 h bucket", str(app.query_one("#range-activity", Static).renderable))
            files_range = str(app.query_one("#range-files", Static).renderable)
            self.assertRegex(files_range, r"^\d[\d,]* — \d[\d,]* files / snapshot\nn=8$")
            self.assertNotIn(".0", files_range)
            self.assertRegex(str(app.query_one("#range-delivery", Static).renderable), r"^\d+\.\d — \d+\.\d hours")
            # A first commit inside the window labels the window and pre-history snapshots.
            git = dict(app.sources["git"])
            history = [dict(x) for x in git["history"]]
            first = stamp(history[3]["at"]) + timedelta(seconds=1)
            for x in history[:4]:
                x.update(files=0, loc=0, commits=0)
            git.update(history=history, first_commit=first.isoformat())
            app.options.demo = False

            class Frozen(datetime):
                # Live collection stamps the window from now(); pin it to the demo clock.
                @classmethod
                def now(cls, tz=None):
                    return NOW

            with (
                patch("app.datetime", Frozen),
                patch("app.collect_git", return_value=git),
                patch("app.collect_github", return_value=app.sources["github"]),
                patch("app.collect_worktrees", return_value=app.sources["worktrees"]),
                patch("app.collect_local_telemetry", return_value=app.sources["telemetry"]),
                patch("app.collect_catalog", return_value=app.sources["gates"]),
            ):
                app.action_refresh()
                await pilot.pause()
                await app.workers.wait_for_complete()
                await pilot.pause()
            window = str(app.query_one("#window", Static).renderable)
            self.assertIn(f"Committed history begins {first:%Y-%m-%d %H:%M} UTC", window)
            self.assertIn("4 before first commit", str(app.query_one("#range-loc", Static).renderable))
            self.assertIn("0 — 30,170 loc / snapshot", str(app.query_one("#range-loc", Static).renderable))
            # A shallow collector result (first_commit None, SHALLOW note) drops both notes.
            shallow = dict(git, first_commit=None, notes=["SHALLOW: only locally available history"])
            with (
                patch("app.datetime", Frozen),
                patch("app.collect_git", return_value=shallow),
                patch("app.collect_github", return_value=app.sources["github"]),
                patch("app.collect_worktrees", return_value=app.sources["worktrees"]),
                patch("app.collect_local_telemetry", return_value=app.sources["telemetry"]),
                patch("app.collect_catalog", return_value=app.sources["gates"]),
            ):
                app.action_refresh()
                await pilot.pause()
                await app.workers.wait_for_complete()
                await pilot.pause()
            self.assertNotIn("history begins", str(app.query_one("#window", Static).renderable))
            self.assertNotIn("before first commit", str(app.query_one("#range-loc", Static).renderable))
            self.assertIn("SHALLOW", str(app.query_one("#provenance", Static).renderable))

    async def test_issue_label_selector_and_open_default(self):
        app = Dashboard(parser().parse_args(["--demo", "--refresh", "0"]))
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.action_tab("issues")
            table = app.query_one("#table-issues", DataTable)
            state = app.query_one("#state-issues", Select)
            label = app.query_one("#label-issues", Select)
            # Open by default: 6 of the 24 demo issues are open.
            self.assertEqual(state.value, "open")
            self.assertEqual(table.row_count, 6)
            self.assertEqual(
                [value for _, value in label._options],
                ["all", "docs", "project:doom", "project:linux", "project:mario", "project:shared", "project:tetris"],
            )
            # First open demo issue is i=19 -> project:shared, plus docs when i % 3 == 2.
            self.assertEqual(str(table.get_row_at(0)[3]), "project:shared")
            label.value = "project:linux"
            await pilot.pause()
            self.assertEqual(table.row_count, 1)
            state.value = "all"
            await pilot.pause()
            self.assertEqual(table.row_count, 4)
            app.query_one("#filter-issues", Input).value = "docs"
            await pilot.pause()
            self.assertEqual(table.row_count, 2)
            app.query_one("#filter-issues", Input).value = ""
            app.query_one("#date-issues", Select).value = "window"
            await pilot.pause()
            self.assertEqual(table.row_count, 4)
            table.focus()
            await pilot.press("enter")
            self.assertIsInstance(app.screen, Details)
            self.assertTrue(any("LABELS · project:linux" in str(w.renderable) for w in app.screen.query(Static)))
            await pilot.press("escape")
            # Live refresh stamps the window from the real clock: drop the date filter first.
            app.query_one("#date-issues", Select).value = "all"
            await pilot.pause()
            # Refresh keeps an observed label; a vanished label falls back to All labels.
            github = app.sources["github"]
            app.options.demo = False
            sources = {
                "app.collect_git": app.sources["git"],
                "app.collect_worktrees": app.sources["worktrees"],
                "app.collect_local_telemetry": app.sources["telemetry"],
                "app.collect_catalog": app.sources["gates"],
            }
            from contextlib import ExitStack

            async def refresh_with(github_value):
                with ExitStack() as stack:
                    stack.enter_context(patch("app.collect_github", return_value=github_value))
                    for key, value in sources.items():
                        stack.enter_context(patch(key, return_value=value))
                    app.action_refresh()
                    await app.workers.wait_for_complete()
                    await pilot.pause()

            await refresh_with(github)
            self.assertEqual(label.value, "project:linux")
            self.assertEqual(table.row_count, 4)
            without = dict(github, issues=[dict(x, labels=[l for l in x["labels"] if l != "project:linux"]) for x in github["issues"]])
            await refresh_with(without)
            self.assertEqual(label.value, "all")
            self.assertNotIn("project:linux", [value for _, value in label._options])
            self.assertEqual(table.row_count, 24)
            # PR table keeps its four columns and All states default.
            self.assertEqual(app.query_one("#state-prs", Select).value, "all")
            self.assertEqual(len(app.query_one("#table-prs", DataTable).columns), 4)

    async def test_80x24_layout_tabs_selector_row_and_hint(self):
        from textual.widgets import Tab, Tabs

        app = Dashboard(parser().parse_args(["--demo", "--refresh", "0"]))
        async with app.run_test(size=(80, 24)) as pilot:
            await pilot.pause()
            tabs = app.query_one(Tabs)
            labels = [str(tab.label) for tab in app.query(Tab)]
            self.assertEqual(labels, ["Overview", "Issues", "PRs", "Repository", "Agents", "Worktrees", "Gates", "HW"])
            # Every tab title is rendered inside the 80-column bar without scrolling.
            self.assertTrue(all(0 <= tab.region.x and tab.region.right <= 80 for tab in app.query(Tab)))
            self.assertEqual(tabs.region.width, 80)
            await pilot.press("2")
            await pilot.pause()
            table = app.query_one("#table-issues", DataTable)
            self.assertEqual(app.query_one("#controls-issues").region.height, 3)
            self.assertGreaterEqual(table.size.height - 1, 6)
            self.assertGreaterEqual(table.row_count, 6)
            await pilot.press("3")
            await pilot.pause()
            self.assertEqual(app.query_one("#controls-prs").region.height, 3)
            self.assertGreaterEqual(app.query_one("#table-prs", DataTable).size.height - 1, 6)
            self.assertEqual(
                app.query_one("#filter-worktrees", Input).placeholder,
                "Filter worktrees by branch, location, status or flags…",
            )
            # Gates selector labels render on one line at 80 columns (no wrap into the border).
            await pilot.press("7")
            await pilot.pause()
            self.assertEqual(app.query_one("#gate-stage").region.height, 0)
            await pilot.click("#gate-filters")
            await pilot.pause()
            from textual.widgets._select import SelectCurrent

            for select_id, label in (("#gate-stage", "No compile"), ("#gate-medium", "All media")):
                current = app.query_one(select_id).query_one(SelectCurrent)
                self.assertEqual(str(current.query_one("#label").renderable), label)
                self.assertEqual(current.query_one("#label").region.height, 1)


    async def test_repository_agents_and_date_filter(self):
        app = Dashboard(
            parser().parse_args(["--demo", "--days", "7", "--refresh", "0"])
        )
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.action_tab("issues")
            # The Issues tab opens on Open; widen to all states to test the date filter alone.
            app.query_one("#state-issues", Select).value = "all"
            app.query_one("#date-issues", Select).value = "window"
            await pilot.pause()
            self.assertEqual(app.query_one("#table-issues", DataTable).row_count, 21)
            app.action_tab("files")
            tree = app.query_one("#file-tree", Tree)
            node = tree.root.children[0].children[0].children[0]
            tree.select_node(node)
            tree.focus()
            await pilot.press("enter")
            await pilot.pause()
            self.assertIsInstance(app.screen, FileDetails)
            await pilot.press("escape")
            app.action_tab("agents")
            table = app.query_one("#table-sessions", DataTable)
            self.assertEqual(table.row_count, 2)
            self.assertEqual(
                sum(d["sessions"] for d in app.sources["telemetry"]["daily"]), 2
            )
            self.assertEqual(app.query_one("#table-skills", DataTable).row_count, 3)
            table.focus()
            await pilot.press("enter")
            from app import SessionDetails

            self.assertIsInstance(app.screen, SessionDetails)
            await pilot.press("escape")
            Path("workdir/dashboard/agents-demo.svg").write_text(
                app.export_screenshot()
            )


    async def test_timer_refresh_keeps_all_detail_types_open(self):
        from copy import deepcopy
        from app import SessionDetails, WorktreeDetails

        options = parser().parse_args(["--demo", "--refresh", "0"])
        # Exercise the real on_mount interval without continuously rebuilding all tabs.
        options.refresh = 0.5
        app = Dashboard(options)
        async with app.run_test(size=(80, 24)) as pilot:
            await app.workers.wait_for_complete()
            for kind in (WorktreeDetails, Details, SessionDetails, FileDetails):
                with self.subTest(detail=kind.__name__):
                    from worktrees import demo_worktrees
                    original = demo_worktrees()
                    app.tabs['worktrees'].sources['worktrees'] = original
                    if kind is WorktreeDetails:
                        modal = kind(original["rows"][0], original["collected_at"])
                    elif kind is Details:
                        modal = kind(app.sources["github"]["issues"][0])
                    elif kind is SessionDetails:
                        modal = kind(app.sources["telemetry"]["sessions"][0])
                    else:
                        modal = kind("sample.py", "original contents", "snapshot")
                    await app.push_screen(modal)
                    before = [str(widget.render()) for widget in modal.query(Static)]
                    generation = app.generation
                    refreshed = deepcopy(original)
                    refreshed["rows"][0]["status"] = "dirty"
                    refreshed["rows"][0]["counts"]["staged"] = 1
                    with patch("app.demo_worktrees", return_value=refreshed):
                        await pilot.pause(0.55)
                        await app.workers.wait_for_complete()
                        self.assertGreater(app.generation, generation)
                        self.assertIs(app.screen, modal)
                        self.assertEqual(
                            [str(widget.render()) for widget in modal.query(Static)],
                            before,
                        )
                        table = app.dashboard_screen.query_one(
                            "#table-worktrees", DataTable
                        )
                        self.assertEqual(
                            table.get_row(original["rows"][0]["path"])[1], "dirty"
                        )
                        if kind is WorktreeDetails:
                            self.assertEqual(modal.row["status"], "clean")
                        await pilot.press("escape")
                        self.assertIs(app.screen, app.dashboard_screen)

    async def test_sources_finish_after_detail_opens(self):
        import asyncio
        from copy import deepcopy
        import threading
        from app import WorktreeDetails

        worktree_gate, others_gate = threading.Event(), threading.Event()
        started = threading.Event()
        app = Dashboard(parser().parse_args(["--demo", "--refresh", "0"]))
        async with app.run_test(size=(120, 40)) as pilot:
            await app.workers.wait_for_complete()
            original = app.sources["worktrees"]
            refreshed = deepcopy(original)
            refreshed["rows"][0]["status"] = "dirty"
            refreshed["rows"][0]["counts"]["unstaged"] = 1
            refreshed["collected_at"] = "2026-09-19T12:00:00+00:00"
            generation = app.generation
            app.options.demo = False

            def worktrees(*args):
                started.set()
                if not worktree_gate.wait(5):
                    raise AssertionError("worktree release timed out")
                return refreshed

            def other(value, fail=False):
                def collect(*args):
                    if not others_gate.wait(5):
                        raise AssertionError("source release timed out")
                    if fail:
                        raise CollectionError("offline")
                    return value

                return collect

            with (
                patch("app.collect_worktrees", side_effect=worktrees),
                patch("app.collect_catalog", return_value=app.sources["gates"]),
                patch("app.collect_git", side_effect=other(app.sources["git"])),
                patch("app.collect_github", side_effect=other(None, fail=True)),
                patch(
                    "app.collect_local_telemetry",
                    side_effect=other(app.sources["telemetry"]),
                ),
            ):
                try:
                    app.action_refresh_all()
                    self.assertTrue(await asyncio.to_thread(started.wait, 2))
                    await pilot.press("6", "enter")
                    modal = app.screen
                    self.assertIsInstance(modal, WorktreeDetails)
                    self.assertIs(modal.row, original["rows"][0])
                    worktree_gate.set()
                    for _ in range(100):
                        if app.sources["worktrees"] == refreshed:
                            break
                        await asyncio.sleep(0.01)
                    self.assertEqual(app.sources["worktrees"], refreshed)
                    self.assertTrue(
                        app.busy
                    )  # Per-source rendering, before final completion.
                    table = app.dashboard_screen.query_one(
                        "#table-worktrees", DataTable
                    )
                    self.assertEqual(
                        table.get_row(original["rows"][0]["path"])[1], "dirty"
                    )
                    others_gate.set()
                    await app.workers.wait_for_complete()
                    self.assertEqual(app.generation, generation + 7)
                    self.assertFalse(app.busy)
                    self.assertIn("github", app.errors)
                    self.assertIs(app.screen, modal)
                    self.assertEqual(modal.row["status"], "clean")
                    self.assertEqual(modal.collected_at, original["collected_at"])
                    self.assertEqual(
                        table.get_row(original["rows"][0]["path"])[1], "dirty"
                    )
                    await pilot.press("escape")
                    self.assertIs(app.screen, app.dashboard_screen)
                finally:
                    worktree_gate.set()
                    others_gate.set()

    async def test_unknown_token_totals_are_not_zero(self):
        app = Dashboard(parser().parse_args(["--demo", "--refresh", "0"]))
        async with app.run_test() as pilot:
            await pilot.pause()
            for session in app.sources["telemetry"]["sessions"]:
                session["usage_method"] = "none"
            app.render_data('agents')
            rendered = str(app.query_one("#telemetry", Static).render())
            self.assertIn("total: N/A", rendered)
            self.assertIn("Usage observed in 0/2 sessions", rendered)

    async def test_unknown_daily_usage_is_omitted_from_chart(self):
        from textual.widgets import Sparkline

        app = Dashboard(parser().parse_args(["--demo", "--refresh", "0"]))
        async with app.run_test() as pilot:
            await pilot.pause()
            data = app.sources["telemetry"]
            data["daily"] = [
                {
                    "date": "2026-09-16",
                    "source": "all",
                    "sessions": 1,
                    "usage": {"total": 120},
                },
                {
                    "date": "2026-09-17",
                    "source": "all",
                    "sessions": 1,
                    "usage": {"total": None},
                },
                {
                    "date": "2026-09-18",
                    "source": "all",
                    "sessions": 1,
                    "usage": {"total": 0},
                },
            ]
            app.render_data('agents')
            self.assertEqual(app.query_one("#token-spark", Sparkline).data, [120, 0])
