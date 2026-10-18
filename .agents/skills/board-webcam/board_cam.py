#!/usr/bin/env python3
"""Find the FPGA board webcam by name and capture stills of the board.

The board camera is resolved from V4L2 sysfs by its device name (default
``DV20 USB``), never by a hard-coded ``/dev/videoN``; other cameras (for
example the room camera) are never selected. Captures are written below
``workdir/board-webcam/`` unless ``--out`` names another path.

Every capture runs under ``timeout`` and is checked afterwards: the device
must be released (no process holds it). A device already held by another
process is reported, never killed.

Frames are captured into a fresh staging directory and renamed over the
requested outputs only after ffmpeg succeeds and every frame is a complete
new JPEG, so an older file at the output path can never pass as a new image.

Exit status: 0 success, 1 capture failed (ffmpeg error, timeout, missing or
incomplete new frame, or device still held after capture), 2 board camera absent, 3 more
than one camera matches, 4 device busy before capture.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import os
import shutil
import math
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DEFAULT_NAME = "DV20 USB"
DEFAULT_SYSFS = Path("/sys/class/video4linux")
DEFAULT_PROC = Path("/proc")
DEFAULT_OUT_DIR = Path("workdir/board-webcam")

EXIT_CAPTURE = 1
EXIT_ABSENT = 2
EXIT_AMBIGUOUS = 3
EXIT_BUSY = 4


class CameraError(Exception):
    """A camera lookup or capture failure carrying its exit status."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


def find_camera(name: str = DEFAULT_NAME, sysfs: Path = DEFAULT_SYSFS) -> str:
    """Return the capture node (/dev/videoN, index 0) whose name contains name."""
    matches = []
    for node in sorted(sysfs.glob("video*")) if sysfs.is_dir() else []:
        try:
            dev_name = (node / "name").read_text().strip()
            index = (node / "index").read_text().strip()
        except OSError:
            continue
        # Each UVC camera exposes a capture node (index 0) and a metadata node.
        if name in dev_name and index == "0":
            matches.append(f"/dev/{node.name}")
    if not matches:
        raise CameraError(
            f"board camera '{name}' not found under {sysfs}; check USB and "
            "`v4l2-ctl --list-devices`",
            EXIT_ABSENT,
        )
    if len(matches) > 1:
        raise CameraError(
            f"more than one camera matches '{name}': {', '.join(matches)}",
            EXIT_AMBIGUOUS,
        )
    return matches[0]


def holders(device: str, proc: Path = DEFAULT_PROC) -> list[int]:
    """Return PIDs with an open descriptor on device (like `fuser device`)."""
    pids = []
    for entry in proc.iterdir() if proc.is_dir() else []:
        if not entry.name.isdigit():
            continue
        try:
            fds = list((entry / "fd").iterdir())
        except OSError:
            continue  # exited, or another user's process
        for fd in fds:
            try:
                if os.readlink(fd) == device:
                    pids.append(int(entry.name))
                    break
            except OSError:
                continue
    return sorted(pids)


def ffmpeg_command(device: str, out: Path, warmup: int, frames: int, size: str, timeout: float) -> list[str]:
    """Build the bounded ffmpeg command: skip warm-up frames, keep `frames` stills."""
    target = out if frames == 1 else out.with_name(f"{out.stem}_%03d{out.suffix}")
    return [
        # timeout(1) ends a hung capture so the camera is always released.
        "timeout", "--kill-after=2", f"{timeout:g}",
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "v4l2", "-input_format", "mjpeg", "-video_size", size,
        "-i", device,
        # Discard the first frames while auto-exposure and white balance settle.
        "-vf", f"select=gte(n\\,{warmup})", "-fps_mode", "passthrough",
        "-frames:v", str(frames), "-q:v", "2",
        str(target),
    ]


def expected_outputs(out: Path, frames: int) -> list[Path]:
    if frames == 1:
        return [out]
    return [out.with_name(f"{out.stem}_{i:03d}{out.suffix}") for i in range(1, frames + 1)]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_jpeg(path: Path) -> bool:
    """True when path is a complete JPEG (SOI marker at start, EOI at end)."""
    try:
        data = path.read_bytes()
    except OSError:
        return False
    return len(data) > 4 and data[:2] == b"\xff\xd8" and data.rstrip(b"\x00")[-2:] == b"\xff\xd9"


def capture(device: str, out: Path, warmup: int, frames: int, size: str, timeout: float,
            run=subprocess.run, proc: Path = DEFAULT_PROC) -> list[Path]:
    """Share the bench's per-device lock; fake runners never access real devices."""
    if run is not subprocess.run:
        return _capture_locked(device, out, warmup, frames, size, timeout, run, proc)
    number = os.stat(device).st_rdev
    path = f'/tmp/n2a-board-camera-{os.getuid()}-{number}.lock'
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise CameraError('board camera owned by bench or another capture; use bench snapshot', EXIT_BUSY) from exc
        return _capture_locked(device, out, warmup, frames, size, timeout, run, proc)
    finally:
        os.close(fd)


def _capture_locked(device: str, out: Path, warmup: int, frames: int, size: str, timeout: float,
            run=subprocess.run, proc: Path = DEFAULT_PROC) -> list[Path]:
    """Capture into a fresh staging directory and publish only complete new frames.

    ffmpeg can exit 0 without writing a frame, so validating the final path
    directly could accept an older image. Frames are written to a new empty
    directory, checked, and only then renamed over the requested outputs.
    """
    for tool in ("timeout", "ffmpeg"):
        if run is subprocess.run and shutil.which(tool) is None:
            raise CameraError(f"{tool} not found on PATH", EXIT_CAPTURE)
    busy = holders(device, proc)
    if busy:
        raise CameraError(
            f"{device} is busy, held by PID(s) {', '.join(map(str, busy))}; "
            "not killing another process's capture",
            EXIT_BUSY,
        )
    outputs = expected_outputs(out, frames)
    out.parent.mkdir(parents=True, exist_ok=True)
    # Remove previous outputs so a failed capture never leaves an old image
    # at the requested path looking current.
    for path in outputs:
        path.unlink(missing_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".board_cam-", dir=out.parent))
    try:
        staged_out = staging / out.name
        cmd = ffmpeg_command(device, staged_out, warmup, frames, size, timeout)
        try:
            # Backstop beyond timeout(1); run() kills and reaps the child on expiry.
            result = run(cmd, capture_output=True, text=True, timeout=timeout + 5)
        except subprocess.TimeoutExpired:
            result = None
        still_held = holders(device, proc)
        if still_held:
            raise CameraError(
                f"{device} not released after capture, held by PID(s) "
                f"{', '.join(map(str, still_held))}",
                EXIT_CAPTURE,
            )
        if result is None or result.returncode == 124:
            raise CameraError(f"capture timed out after {timeout:g} s", EXIT_CAPTURE)
        if result.returncode != 0:
            detail = (result.stderr or "").strip() or f"ffmpeg exit {result.returncode}"
            hint = " (device busy: another process holds the camera)" if "busy" in detail.lower() else ""
            raise CameraError(f"capture failed{hint}: {detail}", EXIT_CAPTURE)
        staged = expected_outputs(staged_out, frames)
        bad = [p.name for p in staged if not is_jpeg(p)]
        if bad:
            raise CameraError(f"capture produced no complete new image: {', '.join(bad)}", EXIT_CAPTURE)
        for src, dst in zip(staged, outputs):
            os.replace(src, dst)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return outputs


def default_out() -> Path:
    return DEFAULT_OUT_DIR / time.strftime("board-%Y%m%dT%H%M%SZ.jpg", time.gmtime())


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", default=DEFAULT_NAME, help="camera name substring (default: %(default)s)")
    parser.add_argument("--sysfs", type=Path, default=DEFAULT_SYSFS, help=argparse.SUPPRESS)
    parser.add_argument("--proc", type=Path, default=DEFAULT_PROC, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("find", help="print the board camera capture node")
    sub.add_parser("holders", help="print PIDs holding the camera; exit 4 when busy")
    still = sub.add_parser("still", help="capture one still, or a burst with --frames")
    still.add_argument("--out", type=Path, help="output .jpg (default: workdir/board-webcam/board-<UTC>.jpg)")
    still.add_argument("--warmup", type=int, default=10, help="frames discarded first (default: %(default)s)")
    still.add_argument("--frames", type=int, default=1, help="consecutive stills to keep (default: %(default)s)")
    still.add_argument("--size", default="1280x720", choices=["1280x720", "640x480"], help="MJPG size")
    still.add_argument("--timeout", type=float, default=20.0, help="seconds before giving up (default: %(default)s)")
    still.add_argument("--dry-run", action="store_true", help="print the ffmpeg command without capturing")
    args = parser.parse_args(argv)
    if args.action == "still":
        if args.warmup < 0 or not 1 <= args.frames <= 300:
            parser.error("--warmup must be >= 0 and --frames in 1..300")
        if not math.isfinite(args.timeout) or not 0 < args.timeout <= 600:
            parser.error("--timeout must be in (0, 600] seconds")
    return args


def main(argv: list[str] | None = None, run=subprocess.run) -> int:
    args = parse_args(argv)
    try:
        device = find_camera(args.name, args.sysfs)
        if args.action == "find":
            print(device)
            return 0
        if args.action == "holders":
            busy = holders(device, args.proc)
            print(f"{device} " + (" ".join(map(str, busy)) if busy else "released"))
            return EXIT_BUSY if busy else 0
        out = args.out or default_out()
        if args.dry_run:
            # The real capture writes to a fresh staging directory first.
            staged = out.parent / ".board_cam-XXXX" / out.name
            print(" ".join(ffmpeg_command(device, staged, args.warmup, args.frames, args.size, args.timeout)))
            return 0
        outputs = capture(device, out, args.warmup, args.frames, args.size, args.timeout, run, args.proc)
    except CameraError as exc:
        print(f"board_cam: error: {exc}", file=sys.stderr)
        return exc.status
    stamp = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for path in outputs:
        print(f"{path}  sha256={sha256(path)}  device={device}  utc={stamp}  released=yes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
