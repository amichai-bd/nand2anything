"""Registered DV20 USB only; one bounded ffmpeg reader shared by viewers.

The board-camera helper shares the advisory device lock. No discovery or
fallback camera is allowed. A one-element queue per viewer replaces old JPEGs.
"""
import asyncio
import fcntl
import os
from pathlib import Path

from presence import ProcScan

MAX_JPEG = 1024 * 1024
STDERR_LIMIT = 4096
STARTUP_LIMIT = 64 * 1024


def jpeg_end(data):
    """Locate a structurally complete JPEG, skipping length-delimited metadata.

    Validate markers and geometry; entropy decoding belongs to the image viewer.
    None means more bytes are needed, not permission to discard a broken frame.
    """
    if len(data) < 2:
        return None
    if data[:2] != b'\xff\xd8':
        raise ValueError('camera returned malformed JPEG start')
    pos, scan, frame, scanned = 2, False, False, False
    while True:
        if scan:
            pos = data.find(b'\xff', pos)
            if pos < 0:
                return None
        if pos >= len(data):
            return None
        if data[pos] != 255:
            raise ValueError('camera returned malformed JPEG marker')
        while pos < len(data) and data[pos] == 255:
            pos += 1
        if pos == len(data):
            return None
        marker = data[pos]
        pos += 1
        if scan and (marker == 0 or 0xd0 <= marker <= 0xd7):
            continue  # entropy byte stuffing or restart marker
        scan = False
        if marker == 0xd9:
            if not frame or not scanned:
                raise ValueError('camera returned JPEG without frame/scan')
            return pos
        if marker in (0, 0xd8) or 0xd0 <= marker <= 0xd7:
            raise ValueError('camera returned unexpected JPEG marker')
        if marker == 1:
            continue  # standalone TEM marker
        if pos + 2 > len(data):
            return None
        length = int.from_bytes(data[pos:pos + 2], 'big')
        if length < 2:
            raise ValueError('camera returned invalid JPEG segment length')
        if pos + length > len(data):
            return None
        if marker in (0xc0, 0xc1, 0xc2):
            if frame or length < 8:
                raise ValueError('camera returned invalid JPEG frame header')
            height = int.from_bytes(data[pos + 3:pos + 5], 'big')
            width = int.from_bytes(data[pos + 5:pos + 7], 'big')
            components = data[pos + 7]
            if (data[pos + 2] != 8 or not 1 <= width <= 640 or not 1 <= height <= 480
                    or not 1 <= components <= 4 or length != 8 + 3 * components):
                raise ValueError('camera returned invalid JPEG geometry')
            frame = True
        if marker == 0xda:
            if not frame or length < 6 or not 1 <= data[pos + 2] <= 4 or length != 6 + 2 * data[pos + 2]:
                raise ValueError('camera returned invalid JPEG scan header')
            scan = scanned = True
        pos += length


async def joined(task):
    """Drain an owned task through repeated caller cancellation, without cancelling it."""
    cancelled = False
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            cancelled = True
    return task.result(), cancelled


def device_lock(device):
    """Same lock convention as board-webcam/board_cam.py; never unlink it."""
    number = os.stat(device).st_rdev
    path = f'/tmp/n2a-board-camera-{os.getuid()}-{number}.lock'
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BaseException:
        os.close(fd)
        raise
    return fd


def registered_camera(board, sysfs=Path('/sys/class/video4linux')):
    if board.id != 'de2-115' or not board.has_camera or not board.camera:
        raise ValueError('no registered DE2-115 board camera')
    path = Path(board.camera)
    if path.parent != Path('/dev/v4l/by-id'):
        raise ValueError('camera must be registered by identity')
    device = path.resolve(strict=True)
    node = sysfs / device.name
    if 'DV20 USB' not in (node / 'name').read_text() or (node / 'index').read_text().strip() != '0':
        raise ValueError('registered device is not the DV20 USB capture node')
    return str(device)


class Capture:
    """Only the process started here is terminated, and always reaped."""
    def __init__(self):
        self.process = None
        self.lock = None
        self.buffer = bytearray()
        self.stderr_tail = bytearray()
        self._stderr_task = None
        self._closing = None
        self.started = False
        self.startup_discarded = 0

    async def open(self, board):
        device = registered_camera(board)
        self.lock = device_lock(device)
        try:
            if ProcScan().holders(device):
                raise RuntimeError('board camera is busy')
            spawning = asyncio.create_task(asyncio.create_subprocess_exec(
                'ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error',
                '-f', 'v4l2', '-input_format', 'mjpeg', '-video_size', '640x480',
                '-framerate', '30', '-i', device, '-an', '-c:v', 'copy',
                '-f', 'image2pipe', 'pipe:1', stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, limit=MAX_JPEG))
            self.process, cancelled = await joined(spawning)
            self._stderr_task = asyncio.create_task(self.drain(self.process.stderr, diagnostic=True))
            if cancelled:
                raise asyncio.CancelledError
        except BaseException:
            await self.close()
            raise

    async def read(self):
        async with asyncio.timeout(2):
            while True:
                if not self.started:
                    start = self.buffer.find(b'\xff\xd8')
                    # Retain a final FF so SOI may straddle two reads. Discard
                    # only at startup, never conceal corruption between frames.
                    discard = start if start >= 0 else len(self.buffer) - int(self.buffer.endswith(b'\xff'))
                    self.startup_discarded += discard
                    if self.startup_discarded > STARTUP_LIMIT:
                        raise ValueError('camera JPEG startup exceeds discard bound')
                    del self.buffer[:discard]
                    self.started = start >= 0
                if self.started:
                    end = jpeg_end(self.buffer)
                    if end is not None:
                        if end > MAX_JPEG:
                            raise ValueError('camera frame exceeds bound')
                        frame = bytes(self.buffer[:end])
                        del self.buffer[:end]
                        return frame
                if len(self.buffer) > MAX_JPEG:
                    raise ValueError('camera frame exceeds bound')
                chunk = await self.process.stdout.read(16384)
                if not chunk:
                    if self.started and self.buffer:
                        raise ValueError('camera returned truncated JPEG')
                    if not self.started:
                        raise ValueError('camera ended before JPEG start')
                    raise RuntimeError('camera capture ended')
                self.buffer.extend(chunk)

    async def drain(self, stream, diagnostic=False):
        while chunk := await stream.read(4096):
            if diagnostic:
                self.stderr_tail.extend(chunk)
                del self.stderr_tail[:-STDERR_LIMIT]

    async def close(self):
        if self._closing is None:
            self._closing = asyncio.create_task(self._close())
        _, cancelled = await joined(self._closing)
        if cancelled:
            raise asyncio.CancelledError

    async def _close(self):
        if self.process is not None:
            process = self.process
            if process.returncode is None:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass   # still wait/reap this exact owned process
            # Drain stdout too: a paused pipe reader can otherwise prevent wait()
            # from completing even after the child exits.
            stdout = asyncio.create_task(self.drain(process.stdout))
            await process.wait()
            await asyncio.gather(stdout, *([self._stderr_task] if self._stderr_task else []),
                                 return_exceptions=True)
            self.process = None
        if self.lock is not None:
            os.close(self.lock)
            self.lock = None
        self.buffer.clear()


class Camera:
    def __init__(self, bench, factory=Capture):
        self.bench, self.factory = bench, factory
        self.viewers = set()
        self.task = None
        self.unregister = None
        self.latest = None
        self.lock = asyncio.Lock()

    async def join(self, board_id):
        if board_id != 'de2-115':
            raise ValueError('this board has no camera')
        async with self.lock:
            if self.task is None or self.task.done():
                if self.unregister:
                    self.unregister()
                    self.unregister = None
                await self.bench.ownership._ready(board_id)
                self.unregister = self.bench.ownership.add_session(board_id, self.close)
                self.latest = None
                self.task = asyncio.create_task(self.run(board_id))
            queue = asyncio.Queue(maxsize=1)
            self.viewers.add(queue)
            return queue

    def publish(self, value):
        for queue in self.viewers:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(value)

    async def run(self, board_id):
        capture = self.factory()
        pid = None
        error = None
        try:
            await capture.open(self.bench.registry.board(board_id))
            process = getattr(capture, 'process', None)
            if process is not None:
                pid = process.pid
                self.bench.presence.own_pids.add(pid)
            while self.viewers:
                frame = await capture.read()
                if len(frame) > MAX_JPEG or not frame.startswith(b'\xff\xd8') or not frame.endswith(b'\xff\xd9'):
                    raise ValueError('camera returned invalid JPEG')
                self.latest = frame
                self.publish(frame)
                await asyncio.sleep(1 / 15)
        except (OSError, ValueError, RuntimeError, TimeoutError) as exc:
            self.latest = None
            error = exc
        finally:
            try:
                await capture.close()
            finally:
                if pid is not None:
                    self.bench.presence.own_pids.discard(pid)
        if error is not None:
            # Deliver the refusal only after reap/unlock and stderr EOF. A handler
            # receiving it can now leave without interrupting capture cleanup.
            detail = bytes(getattr(capture, 'stderr_tail', b'')).decode(errors='replace').strip()
            reason = str(error) or type(error).__name__
            self.publish(RuntimeError(f'{reason}: {detail}' if detail else reason))

    async def leave(self, queue):
        async with self.lock:
            self.viewers.discard(queue)
            if not self.viewers:
                await self.stop()

    async def stop(self):
        task, self.task = self.task, None
        cancelled = False
        if task is not None:
            task.cancel()
            _, cancelled = await joined(asyncio.gather(task, return_exceptions=True))
        self.latest = None
        if self.unregister:
            self.unregister()
            self.unregister = None
        if cancelled:
            raise asyncio.CancelledError

    async def close(self):
        async with self.lock:
            self.publish(RuntimeError('camera detached'))
            self.viewers.clear()
            await self.stop()
