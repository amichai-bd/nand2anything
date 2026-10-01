"""Local Git fixtures and headless worktree interaction, without live sources."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from app import Dashboard, WorktreeDetails
from dashboard import parser
from data import CollectionError
from worktrees import LocalGit, collect_worktrees, parse_status, parse_worktrees
from textual.widgets import DataTable, Input, Static, TabbedContent


class Worktrees(unittest.TestCase):
    def setUp(self):
        Path("workdir/dashboard").mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir="workdir/dashboard")
        self.addCleanup(self.tmp.cleanup)
        self.parent = Path(self.tmp.name).resolve()
        self.root = self.parent / "main repo"
        self.root.mkdir()
        self.git("init", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        (self.root / "tracked file").write_text("base\n")
        (self.root / ".gitignore").write_text("ignored/\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def git(self, *args, root=None):
        return subprocess.check_output(
            ["git", "-C", str(root or self.root), *args], stderr=subprocess.DEVNULL
        )

    def collect(self, root=None, **kwargs):
        return collect_worktrees(root or self.root, **kwargs)

    def test_linked_spaces_counts_rename_ignored_and_read_only(self):
        linked = self.parent / "linked space"
        self.git("worktree", "add", "-b", "feature", str(linked))
        self.git("mv", "tracked file", "renamed file", root=linked)
        (linked / "renamed file").write_text("changed\n")
        (linked / "untracked space").write_text("new\n")
        (linked / "ignored").mkdir()
        (linked / "ignored/output").write_text("ignored")
        index = Path(
            self.git(
                "rev-parse",
                "--path-format=absolute",
                "--git-path",
                "index",
                root=linked,
            )
            .decode()
            .strip()
        )
        before = (index.read_bytes(), index.stat().st_mtime_ns)
        snapshot = self.collect(linked)
        self.assertEqual(len(snapshot["rows"]), 2)
        main, row = snapshot["rows"]
        self.assertEqual(main["status"], "clean")
        self.assertFalse(main["current"])
        self.assertTrue(row["current"])
        self.assertEqual(
            row["counts"], dict(staged=1, unstaged=1, untracked=1, conflicts=0)
        )
        self.assertEqual(row["files"][0]["from"], "tracked file")
        self.assertEqual((index.read_bytes(), index.stat().st_mtime_ns), before)
        self.assertFalse(Path(str(index) + ".lock").exists())
        self.assertFalse(snapshot["partial"])
        self.assertIsNone(row["upstream"])
        # Locations: main is "."; a sibling outside the main checkout keeps its absolute path.
        self.assertEqual(main["location"], ".")
        self.assertEqual(row["location"], str(linked))
        self.assertFalse(main["nested"] or row["nested"])

    def test_location_and_nested_snapshot_inside_issue_worktree(self):
        issue = self.root / "worktrees" / "12-issue work"
        self.git("worktree", "add", "-b", "issue", str(issue))
        snap = issue / "workdir" / "review-1" / "snapshot"
        self.git("worktree", "add", "--detach", str(snap))
        rows = {r["location"]: r for r in self.collect()["rows"]}
        self.assertEqual(
            sorted(rows), [".", "worktrees/12-issue work", "worktrees/12-issue work/workdir/review-1/snapshot"]
        )
        self.assertEqual([rows[k]["nested"] for k in sorted(rows)], [False, False, True])
        head = self.git("rev-parse", "HEAD").decode().strip()
        self.assertEqual(rows["worktrees/12-issue work/workdir/review-1/snapshot"]["branch"], "detached @ " + head[:12])
        self.assertEqual(rows["worktrees/12-issue work"]["branch"], "issue")

    def test_divergence_detached_and_absent_reference(self):
        self.git("config", "branch.main.remote", ".")
        self.git("config", "branch.main.merge", "refs/remotes/origin/main")
        linked = self.parent / "detached"
        self.git("worktree", "add", "--detach", str(linked))
        (self.root / "a").write_text("a")
        self.git("add", ".")
        self.git("commit", "-qm", "ahead")
        (linked / "b").write_text("b")
        self.git("add", ".", root=linked)
        self.git("commit", "-qm", "other", root=linked)
        self.git(
            "update-ref",
            "refs/remotes/origin/main",
            self.git("rev-parse", "HEAD", root=linked).decode().strip(),
        )
        rows = self.collect()["rows"]
        self.assertEqual(rows[0]["base_divergence"], dict(ahead=1, behind=1))
        self.assertEqual(rows[0]["upstream_divergence"], dict(ahead=1, behind=1))
        self.assertEqual(rows[1]["branch"], "detached @ " + rows[1]["head"][:12])
        self.assertEqual(rows[1]["base_divergence"], dict(ahead=0, behind=0))
        self.assertIsNone(self.collect(ref="missing-ref")["rows"][0]["base_divergence"])

    def test_conflict_is_not_staged_or_unstaged(self):
        self.git("checkout", "-qb", "other")
        (self.root / "tracked file").write_text("other\n")
        self.git("commit", "-qam", "other")
        self.git("checkout", "main")
        (self.root / "tracked file").write_text("main\n")
        self.git("commit", "-qam", "main")
        with self.assertRaises(subprocess.CalledProcessError):
            self.git("merge", "other")
        row = self.collect()["rows"][0]
        self.assertEqual(row["status"], "conflicted")
        self.assertEqual(
            row["counts"], dict(staged=0, unstaged=0, untracked=0, conflicts=1)
        )

    def test_missing_locked_prunable_and_replaced_identity(self):
        linked = self.parent / "linked"
        self.git("worktree", "add", "-b", "feature", str(linked))
        self.git("worktree", "lock", "--reason", "keep space\nreason", str(linked))
        row = self.collect()["rows"][1]
        self.assertEqual(row["locked"], "keep space\nreason")
        shutil.rmtree(linked)
        self.assertEqual(self.collect()["rows"][1]["status"], "missing")
        self.git("worktree", "unlock", str(linked))
        self.assertIsNotNone(self.collect()["rows"][1]["prunable"])
        linked.mkdir()
        for replace in (False, True):
            if replace:
                self.git("init", root=linked)
            row = self.collect()["rows"][1]
            self.assertEqual(row["status"], "unknown")
            self.assertIsNone(row["counts"])
            self.assertIn("identity:", row["errors"][0])

    def test_nested_missing_git_does_not_fall_back_to_main(self):
        linked = self.root / "worktrees" / "feature"
        self.git("worktree", "add", "-b", "feature", str(linked))
        (linked / ".git").unlink()
        row = self.collect()["rows"][1]
        self.assertIsNone(row["counts"])
        self.assertIn("no longer", row["errors"][0])

    def test_unborn_and_limits(self):
        empty = self.parent / "empty"
        empty.mkdir()
        self.git("init", "-b", "new", root=empty)
        row = self.collect(empty)["rows"][0]
        self.assertEqual(row["branch"], "new (unborn)")
        self.assertEqual(row["status"], "clean")
        self.assertIsNone(row["head"])
        self.assertIsNone(row["base_divergence"])
        for n in range(4):
            (self.root / str(n)).touch()
        row = self.collect(file_limit=2)["rows"][0]
        self.assertEqual(row["counts"]["untracked"], 4)
        self.assertEqual(len(row["files"]), 2)
        self.assertEqual(row["file_total"], 4)
        self.assertTrue(self.collect(max_worktrees=0)["partial"])
        with self.assertRaisesRegex(CollectionError, "output limit"):
            self.collect(runner=LocalGit(output_bytes=8))
        with self.assertRaisesRegex(CollectionError, "budget"):
            self.collect(runner=LocalGit(seconds=0))

    def test_status_failure_leaves_counts_unknown(self):
        real = LocalGit()
        original = real.run

        def run(root, *args, **kwargs):
            if args[0] == "status":
                raise CollectionError("Git output limit exceeded")
            return original(root, *args, **kwargs)

        with patch.object(real, "run", side_effect=run):
            row = self.collect(runner=real)["rows"][0]
        self.assertIsNone(row["counts"])
        self.assertEqual(row["status"], "unknown")
        self.assertEqual(row["base_divergence"], dict(ahead=0, behind=0))

    def test_real_process_timeout_and_lock_environment(self):
        executable = self.parent / "git"
        executable.write_text(
            "#!/usr/bin/env python3\nimport os,time\nassert os.environ['GIT_OPTIONAL_LOCKS'] == '0'\ntime.sleep(3)\n"
        )
        executable.chmod(0o755)
        start = time.monotonic()
        with patch.dict(
            os.environ, PATH=str(self.parent) + os.pathsep + os.environ["PATH"]
        ):
            with self.assertRaisesRegex(CollectionError, "timed out"):
                LocalGit(command_seconds=0.05).run(self.root, "status")
        self.assertLess(time.monotonic() - start, 1)

    def test_inaccessible_row_does_not_hide_other_worktrees(self):
        linked = self.parent / "linked"
        self.git("worktree", "add", "-b", "feature", str(linked))
        runner = LocalGit()
        original = runner.run

        def run(root, *args, **kwargs):
            if Path(root) == linked:
                raise CollectionError("Git or worktree inaccessible")
            return original(root, *args, **kwargs)

        with patch.object(runner, "run", side_effect=run):
            snapshot = self.collect(runner=runner)
        self.assertTrue(snapshot["partial"])
        self.assertEqual(snapshot["rows"][0]["status"], "clean")
        self.assertEqual(snapshot["rows"][1]["status"], "unknown")
        self.assertIsNone(snapshot["rows"][1]["counts"])

    def test_output_boundary_and_per_row_deadline(self):
        executable = self.parent / "git"
        executable.write_text(
            "#!/usr/bin/env python3\nimport os\nassert os.environ['GIT_OPTIONAL_LOCKS'] == '0'\nassert os.environ['GIT_NO_LAZY_FETCH'] == '1'\nprint('1234567')\n"
        )
        executable.chmod(0o755)
        with patch.dict(
            os.environ, PATH=str(self.parent) + os.pathsep + os.environ["PATH"]
        ):
            self.assertEqual(
                LocalGit(output_bytes=8).run(self.root, "status"), b"1234567\n"
            )
            with self.assertRaisesRegex(CollectionError, "output limit"):
                LocalGit(output_bytes=7).run(self.root, "status")
            with self.assertRaisesRegex(CollectionError, "budget"):
                LocalGit().run(self.root, "status", deadline=time.monotonic() - 1)

    def test_nul_parser_preserves_newlines_and_rename_order(self):
        raw = b"R  new name\nnext\0old name\0?? [markup]\0"
        counts, files, total = parse_status(raw)
        self.assertEqual(counts["staged"], 1)
        self.assertEqual(total, 2)
        self.assertEqual(files[0]["path"], "new name\nnext")
        self.assertEqual(files[0]["from"], "old name")
        self.assertEqual(
            parse_worktrees(b"worktree /a b\nq\0locked why\nnot\0\0")[0]["locked"],
            "why\nnot",
        )
        with self.assertRaises(CollectionError):
            parse_status(b"R  incomplete\0")


class WorktreeUI(unittest.IsolatedAsyncioTestCase):
    async def test_navigation_filter_details_refresh_stale_and_empty(self):
        app = Dashboard(parser().parse_args(["--demo", "--refresh", "0"]))
        async with app.run_test(size=(120, 40)) as pilot:
            await app.workers.wait_for_complete()
            await pilot.press("6")
            self.assertEqual(app.query_one("#tabs", TabbedContent).active, "worktrees")
            table = app.query_one("#table-worktrees", DataTable)
            await pilot.press("down", "enter")
            self.assertIsInstance(app.screen, WorktreeDetails)
            await pilot.press("escape", "slash")
            # "feature" matches the feature worktree and the snapshot nested in it.
            await pilot.press(*"feature")
            self.assertEqual(table.row_count, 2)
            self.assertEqual(
                [str(table.get_row_at(i)[3]) for i in range(2)],
                ["worktrees/feature work", "worktrees/feature work/workdir/review-b0b/snapshot"],
            )
            self.assertEqual(str(table.get_row_at(1)[0]), "detached @ " + "b" * 12)
            self.assertIn("nested", str(table.get_row_at(1)[6]))
            table.move_cursor(row=1)
            selected = table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value
            app.action_refresh()
            await app.workers.wait_for_complete()
            self.assertEqual(table.coordinate_to_cell_key(table.cursor_coordinate).row_key.value, selected)
            self.assertEqual(table.row_count, 2)
            self.assertEqual(app.query_one("#filter-worktrees", Input).value, "feature")
            app.query_one("#filter-worktrees", Input).value = "nested"
            await pilot.pause()
            self.assertEqual(table.row_count, 1)
            app.query_one("#filter-worktrees", Input).value = "feature"
            await pilot.pause()
            await pilot.resize_terminal(80, 24)
            await pilot.press("tab", "enter")
            self.assertIsInstance(app.screen, WorktreeDetails)
            await pilot.press("escape")
            before = app.sources["worktrees"]
            app.options.demo = False
            with (
                patch("app.collect_worktrees", side_effect=CollectionError("offline")),
                patch("app.collect_catalog", return_value=app.sources["gates"]),
                patch("app.collect_git", return_value=app.sources["git"]),
                patch("app.collect_github", side_effect=CollectionError("offline")),
                patch(
                    "app.collect_local_telemetry",
                    side_effect=CollectionError("offline"),
                ),
            ):
                app.action_refresh()
                await app.workers.wait_for_complete()
            self.assertIs(app.sources["worktrees"], before)
            self.assertIn(
                "STALE", str(app.query_one("#worktree-status", Static).render())
            )
            del app.tabs['worktrees'].sources["worktrees"]
            app.fill_worktrees()
            self.assertIn(
                "UNAVAILABLE", str(app.query_one("#worktree-status", Static).render())
            )
            self.assertEqual(table.row_count, 0)
            app.tabs['worktrees'].sources["worktrees"] = dict(before, rows=[])
            app.tabs['worktrees'].errors.pop("worktrees")
            app.fill_worktrees()
            self.assertIn(
                "no registered", str(app.query_one("#worktree-status", Static).render())
            )
