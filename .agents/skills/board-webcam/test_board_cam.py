"""Unit tests for board_cam.py; run with
python3 -m unittest discover -s .agents/skills/board-webcam
"""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import board_cam  # noqa: E402

ROOM = "USB Camera: USB Camera"
BOARD = "USB Composite Device: DV20 USB "


def make_sysfs(root: Path, nodes: dict[str, tuple[str, str]]) -> Path:
    sysfs = root / "video4linux"
    for node, (name, index) in nodes.items():
        (sysfs / node).mkdir(parents=True)
        (sysfs / node / "name").write_text(name + "\n")
        (sysfs / node / "index").write_text(index + "\n")
    return sysfs


def make_proc(root: Path, holders: dict[int, list[str]]) -> Path:
    proc = root / "proc"
    proc.mkdir()
    (proc / "self").mkdir()  # non-numeric entries are ignored
    for pid, targets in holders.items():
        fd_dir = proc / str(pid) / "fd"
        fd_dir.mkdir(parents=True)
        for i, target in enumerate(targets):
            os.symlink(target, fd_dir / str(i))
    return proc


def temp_dir(test: unittest.TestCase) -> Path:
    path = Path(tempfile.mkdtemp(prefix="board_cam_test_"))
    test.addCleanup(shutil.rmtree, path)
    return path


JPEG = b"\xff\xd8new-frame\xff\xd9"
STALE = b"\xff\xd8old-frame\xff\xd9"


class FakeRun:
    """Stand-in for subprocess.run that writes up to `written` frames."""

    def __init__(self, returncode=0, stderr="", written=None, data=JPEG, raise_timeout=False):
        self.returncode, self.stderr, self.written, self.data = returncode, stderr, written, data
        self.raise_timeout = raise_timeout
        self.calls = []

    def __call__(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))
        if self.raise_timeout:
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
        target = cmd[-1]
        frames = int(cmd[cmd.index("-frames:v") + 1])
        count = frames if self.written is None else self.written
        for i in range(1, count + 1):
            Path(target.replace("%03d", f"{i:03d}")).write_bytes(self.data)
        return subprocess.CompletedProcess(cmd, self.returncode, "", self.stderr)


class FindCameraTest(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir(self)

    def test_selects_board_capture_node_not_room_or_metadata(self):
        sysfs = make_sysfs(self.tmp, {
            "video0": (ROOM, "0"), "video1": (ROOM, "1"),
            "video2": (BOARD, "0"), "video3": (BOARD, "1"),
        })
        self.assertEqual(board_cam.find_camera("DV20 USB", sysfs), "/dev/video2")

    def test_node_number_is_not_assumed(self):
        sysfs = make_sysfs(self.tmp, {"video0": (BOARD, "0"), "video5": (ROOM, "0")})
        self.assertEqual(board_cam.find_camera("DV20 USB", sysfs), "/dev/video0")

    def test_absent_camera_exits_2(self):
        sysfs = make_sysfs(self.tmp, {"video0": (ROOM, "0")})
        with self.assertRaises(board_cam.CameraError) as ctx:
            board_cam.find_camera("DV20 USB", sysfs)
        self.assertEqual(ctx.exception.status, board_cam.EXIT_ABSENT)

    def test_missing_sysfs_is_absent(self):
        with self.assertRaises(board_cam.CameraError) as ctx:
            board_cam.find_camera("DV20 USB", self.tmp / "none")
        self.assertEqual(ctx.exception.status, board_cam.EXIT_ABSENT)

    def test_two_matching_cameras_exit_3(self):
        sysfs = make_sysfs(self.tmp, {"video2": (BOARD, "0"), "video4": (BOARD, "0")})
        with self.assertRaises(board_cam.CameraError) as ctx:
            board_cam.find_camera("DV20 USB", sysfs)
        self.assertEqual(ctx.exception.status, board_cam.EXIT_AMBIGUOUS)


class HoldersTest(unittest.TestCase):
    def test_lists_only_processes_holding_device(self):
        tmp = temp_dir(self)
        proc = make_proc(tmp, {
            10: ["/dev/null", "/dev/video2"], 11: ["/dev/video0"], 12: [],
        })
        self.assertEqual(board_cam.holders("/dev/video2", proc), [10])
        self.assertEqual(board_cam.holders("/dev/video3", proc), [])


class CommandTest(unittest.TestCase):
    def test_single_still_is_bounded_and_skips_warmup(self):
        cmd = board_cam.ffmpeg_command("/dev/video2", Path("w/a.jpg"), 10, 1, "1280x720", 20)
        self.assertEqual(cmd[:4], ["timeout", "--kill-after=2", "20", "ffmpeg"])
        self.assertIn("select=gte(n\\,10)", cmd)
        self.assertEqual(cmd[cmd.index("-i") + 1], "/dev/video2")
        self.assertEqual(cmd[cmd.index("-frames:v") + 1], "1")
        self.assertEqual(cmd[-1], "w/a.jpg")

    def test_burst_uses_numbered_outputs(self):
        cmd = board_cam.ffmpeg_command("/dev/video2", Path("w/a.jpg"), 0, 3, "640x480", 5)
        self.assertEqual(cmd[-1], "w/a_%03d.jpg")
        self.assertEqual(
            board_cam.expected_outputs(Path("w/a.jpg"), 3),
            [Path("w/a_001.jpg"), Path("w/a_002.jpg"), Path("w/a_003.jpg")],
        )


class MainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = temp_dir(self)
        self.sysfs = make_sysfs(self.tmp, {"video0": (ROOM, "0"), "video2": (BOARD, "0")})
        self.proc = make_proc(self.tmp, {})
        self.base = ["--sysfs", str(self.sysfs), "--proc", str(self.proc)]

    def main(self, args, run=None):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = board_cam.main(self.base + args, run=run or FakeRun())
        return status, out.getvalue(), err.getvalue()

    def test_find_prints_device(self):
        self.assertEqual(self.main(["find"])[:2], (0, "/dev/video2\n"))

    def test_absent_camera_fails_without_running_ffmpeg(self):
        run = FakeRun()
        status, _, err = self.main(["--name", "missing", "still"], run)
        self.assertEqual(status, board_cam.EXIT_ABSENT)
        self.assertIn("not found", err)
        self.assertEqual(run.calls, [])

    def test_still_reports_sha_and_release(self):
        out_path = self.tmp / "w" / "s.jpg"
        status, out, _ = self.main(["still", "--out", str(out_path)])
        self.assertEqual(status, 0)
        self.assertIn("sha256=", out)
        self.assertIn("released=yes", out)
        self.assertTrue(out_path.is_file())

    def test_burst_writes_each_frame(self):
        status, out, _ = self.main(["still", "--frames", "3", "--out", str(self.tmp / "b.jpg")])
        self.assertEqual(status, 0)
        self.assertEqual(out.count("sha256="), 3)

    def test_dry_run_does_not_capture(self):
        run = FakeRun()
        status, out, _ = self.main(["still", "--dry-run", "--out", "x.jpg"], run)
        self.assertEqual(status, 0)
        self.assertTrue(out.startswith("timeout "))
        self.assertEqual(run.calls, [])

    def test_busy_device_is_reported_not_killed(self):
        os.makedirs(self.proc / "4242" / "fd")
        os.symlink("/dev/video2", self.proc / "4242" / "fd" / "3")
        run = FakeRun()
        status, _, err = self.main(["still", "--out", str(self.tmp / "s.jpg")], run)
        self.assertEqual(status, board_cam.EXIT_BUSY)
        self.assertIn("4242", err)
        self.assertEqual(run.calls, [])
        self.assertEqual(self.main(["holders"])[0], board_cam.EXIT_BUSY)

    def test_device_held_after_capture_is_nonzero(self):
        proc = self.proc

        class LingeringRun(FakeRun):
            def __call__(self, cmd, **kwargs):
                os.makedirs(proc / "77" / "fd")
                os.symlink("/dev/video2", proc / "77" / "fd" / "3")
                return super().__call__(cmd, **kwargs)

        status, _, err = self.main(["still", "--out", str(self.tmp / "s.jpg")], LingeringRun())
        self.assertEqual(status, board_cam.EXIT_CAPTURE)
        self.assertIn("not released", err)

    def test_holders_released(self):
        self.assertEqual(self.main(["holders"])[:2], (0, "/dev/video2 released\n"))

    def test_ffmpeg_failure_is_nonzero(self):
        run = FakeRun(returncode=1, stderr="Device or resource busy", written=0)
        status, _, err = self.main(["still", "--out", str(self.tmp / "s.jpg")], run)
        self.assertEqual(status, board_cam.EXIT_CAPTURE)
        self.assertIn("device busy", err)

    def test_timeout_is_nonzero(self):
        for run in (FakeRun(returncode=124, written=0), FakeRun(raise_timeout=True)):
            status, _, err = self.main(["still", "--out", str(self.tmp / "s.jpg")], run)
            self.assertEqual(status, board_cam.EXIT_CAPTURE)
            self.assertIn("timed out", err)

    def test_empty_output_is_nonzero(self):
        status, _, err = self.main(["still", "--out", str(self.tmp / "s.jpg")], FakeRun(written=0))
        self.assertEqual(status, board_cam.EXIT_CAPTURE)
        self.assertIn("no complete new image", err)

    def test_stale_still_is_not_reported_as_new(self):
        out_path = self.tmp / "s.jpg"
        out_path.write_bytes(STALE)
        status, out, err = self.main(["still", "--out", str(out_path)], FakeRun(written=0))
        self.assertEqual(status, board_cam.EXIT_CAPTURE)
        self.assertEqual(out, "")
        self.assertIn("no complete new image", err)
        self.assertFalse(out_path.exists())

    def test_partially_refreshed_burst_fails(self):
        stale = [self.tmp / f"b_{i:03d}.jpg" for i in range(1, 4)]
        for path in stale:
            path.write_bytes(STALE)
        status, out, err = self.main(["still", "--frames", "3", "--out", str(self.tmp / "b.jpg")],
                                     FakeRun(written=2))
        self.assertEqual(status, board_cam.EXIT_CAPTURE)
        self.assertEqual(out, "")
        self.assertIn("b_003.jpg", err)
        self.assertFalse(any(path.exists() for path in stale))

    def test_successful_capture_replaces_stale_file(self):
        out_path = self.tmp / "s.jpg"
        out_path.write_bytes(STALE)
        status, out, _ = self.main(["still", "--out", str(out_path)])
        self.assertEqual(status, 0)
        self.assertEqual(out_path.read_bytes(), JPEG)
        self.assertIn(board_cam.sha256(out_path), out)

    def test_capture_writes_to_fresh_staging_and_cleans_it(self):
        run = FakeRun()
        out_path = self.tmp / "s.jpg"
        self.assertEqual(self.main(["still", "--out", str(out_path)], run)[0], 0)
        target = Path(run.calls[0][0][-1])
        self.assertNotEqual(target, out_path)
        self.assertTrue(target.parent.name.startswith(".board_cam-"))
        self.assertFalse(target.parent.exists())

    def test_truncated_jpeg_is_rejected(self):
        status, _, err = self.main(["still", "--out", str(self.tmp / "s.jpg")],
                                   FakeRun(data=b"\xff\xd8truncated"))
        self.assertEqual(status, board_cam.EXIT_CAPTURE)
        self.assertIn("no complete new image", err)

    def test_invalid_timeout_rejected(self):
        for value in ("0", "-1", "nan", "inf"):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
                board_cam.main(self.base + ["still", "--timeout", value], run=FakeRun())
            self.assertEqual(ctx.exception.code, 2)

    def test_invalid_frames_rejected(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as ctx:
            board_cam.main(self.base + ["still", "--frames", "0"], run=FakeRun())
        self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
