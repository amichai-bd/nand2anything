"""Record real VGA text-memory readouts and console UART bytes of a Linux board session; render GIFs.

    python3 -m src.nand2linux.tools.n2l_vga_record session --firmware FW --kernel IMAGE --dtb DTB \\
        [--boot-record vga|uart] [--program ELF --arguments '150 33' | --script FILE [--seed N]] \\
        [--port DEV] [--interval 0.1] [--yes]
    python3 -m src.nand2linux.tools.n2l_vga_record render RUN/boot.jsonl --out boot.gif [--speed 4]
    python3 -m src.nand2linux.tools.n2l_vga_record render-uart RUN/uart.jsonl --out uart.gif
    python3 -m src.nand2linux.tools.n2l_vga_record transcript A.raw B.raw

`session` drives the console's own DMA load (as `n2l_headless boot`). With `--boot-record vga` it
then claims the UART host bridge while the Session is still boot-pending -- the recorder's explicit
early admission; the console never claims before a checked prompt -- and streams paced FRAME
readouts until the boot prompt is followed by quiet. With `--boot-record uart` it claims nothing and
passively keeps every console byte from CPU release to the prompt with its host arrival time. It
then runs the ordinary post-DMA sync, checks the board's font RAM and color register against the
reference, and either stages `--program` through checked shell lines, starts it as an approved
foreground Run and records it until its prompt returns, or records the VGA console while a thread
types `--script` through the JTAG keyboard at human speed. Every frame is kept with its host
timestamps in a JSONL file; console bytes the splitter separated are kept raw. Without `--yes`
nothing is opened.

`render` decodes recorded grids with the n2l_capture_media glyph and palette logic, the reference
VGA8x16 font and the driver's color, merges unchanged frames and writes a GIF whose delays are the
real capture intervals divided by `--speed`. `render-uart` replays the UART chunks through an 80x30
terminal and renders its screens the same way in a distinct color. `transcript` compares two boot
transcripts with printk timestamps removed. Owner: wiki/tools/n2l-capture/SPEC.md "Live readout
recording".
"""
from __future__ import annotations

import argparse
import base64
import datetime
import hashlib
import json
from pathlib import Path
import re
import secrets
import shlex
import sys
import time

from src.nand2linux.tools import n2l_bridge_session as bridge
from src.nand2linux.tools import n2l_bridge_stream as stream
from src.nand2linux.tools import n2l_capture_media as media
from src.nand2linux.tools import n2l_hostbridge_client as hb

ROOT = Path(__file__).resolve().parents[3]
FONT_SOURCE = ROOT / 'wiki/showcase/nand2linux/linux-font-8x16.c'
VGA_BASE, FONT_OFFSET = 0x3000_0000, 0x2000
DRIVER_COLOR = 0x70          # n2l_vga_con.c N2L_VGA_COLOR_DEFAULT: light grey on black
DRIVER_CTRL = 0x1            # N2L_VGA_CTRL_ENABLE
RECORD_BAUD = 2000000
QUIET_SECONDS = 2.0          # prompt then this much console silence ends a phase (BOOT_QUIET_SECONDS)
MAX_FRAMES = 20000
UPLOAD_CHUNK = 576           # raw bytes per checked base64 line: 768 characters, inside BusyBox's
                             # 1024-byte line-edit buffer with the command and status wrapper
GIF_MIN_DELAY_MS = 20        # browsers stretch shorter GIF delays


def reference_font(path=FONT_SOURCE):
    """The board's font RAM image of the kernel VGA8x16 font (rows bit-reversed, bit 0 leftmost)."""
    from src.nand2linux.tools.linux_software import font_reference
    return font_reference(Path(path))


class Recorder(bridge.Exchange):
    """An Exchange whose console text is kept raw (with arrival times) instead of published as lines."""

    def __init__(self, session, splitter):
        super().__init__(session, splitter, lambda kind, value: None)
        self.console = bytearray()
        self.console_at = self.prompt_at = None

    def pump_text(self):
        if self.splitter.text:
            seen = max(0, len(self.console) - len(self.s.prompt))
            self.console += self.splitter.text
            self.splitter.text.clear()
            self.console_at = time.monotonic()
            if self.prompt_at is None and self.console.find(b'\n' + self.s.prompt, seen) >= 0:
                self.prompt_at = self.console_at


def record(session, sink, *, phase, interval_s=0.1, max_seconds=180.0, quiet_s=QUIET_SECONDS,
           on_claim=None, finished=None):
    """Claim the bridge, stream FRAMEs at most one per `interval_s` until the console has shown the
    prompt and then stayed quiet for `quiet_s`, then release. For 'boot' the prompt is a line-start
    prompt anywhere (the post-DMA sync's rule: kernel messages may follow it); for 'run' the console
    must end with it, so program output can never end the phase. 'script' is 'run' whose input comes
    from outside the UART (the JTAG keyboard): `on_claim(prompted)` is called once the bridge is
    claimed, with a callable telling whether the shell is at its prompt (no console text since the
    claim, or text ending with the prompt), and the
    phase can end only once `finished()` is true. `sink(grid, timing)` receives each
    complete frame. Returns a summary; the console bytes are in summary['console'].

    phase 'boot' is the only early admission: the Session must be boot-pending after its own DMA
    load at 2 Mbaud. Its console bytes extend the Session's boot transcript, so the ordinary
    post-DMA sync proves the prompt afterwards. phase 'run' needs the console's normal admission
    (checked Linux, or an approved foreground Run with verified bridge presence); 'script' needs
    checked Linux."""
    if phase not in ('boot', 'run', 'script'):
        raise ValueError('phase must be boot, run or script')
    if (phase == 'script') != (on_claim is not None and finished is not None):
        raise ValueError('on_claim and finished are required for, and only for, the script phase')
    if not 0 < interval_s <= 1 or not 0 < max_seconds <= 600 or not 0 < quiet_s <= 60:
        raise ValueError('interval (0, 1] s, max_seconds (0, 600] s and quiet (0, 60] s required')
    token = secrets.randbits(32) or 1

    def admission():
        if session.t.baudrate != RECORD_BAUD or session.status.baud != RECORD_BAUD:
            raise ValueError('recording requires the 2 Mbaud DMA/Linux console')
        if phase == 'boot' and session.status.mode != 'boot-pending':
            raise ValueError('boot recording requires a boot-pending Session directly after DMA load')
        if phase == 'run' and not session.can_bridge():
            raise ValueError('run recording requires checked Linux or an approved foreground Run')
        if phase == 'script' and not (session.status.mode == 'linux' and session.can_bridge()):
            raise ValueError('script recording requires checked Linux')

    def operation():
        prior_mode = session.status.mode
        exchange = Recorder(session, hb.Splitter(escaped=True))
        session.event('record-entry', phase=phase, token=f'{token:08x}')
        claim = exchange.transact(hb.ping(exchange.next_seq(), token))
        if not claim.ok or not claim.data & 0x10000 or not claim.data & hb.FRAME_CAPABILITY:
            if claim.ok and claim.data & 0x10000:
                _release(session, exchange, token)      # best effort; the fault below is sticky anyway
            session.fault(f'bridge claim refused or no FRAME streaming: {claim.status_name}')
        session.status.mode = 'bridge'
        exchange.splitter.strict = True
        controls = _Controls()
        started = time.monotonic()
        identity = secrets.randbits(32)
        frames = dropped = consecutive = 0
        stop_reason = None
        primary = None
        try:
            if on_claim is not None:
                # No console text yet means the shell is still at the prompt the admission proved.
                on_claim(lambda: not exchange.console or exchange.console.endswith(session.prompt))
            while True:
                now = time.monotonic()
                if now - started >= max_seconds:
                    stop_reason = 'max-seconds'
                    break
                if frames >= MAX_FRAMES:
                    stop_reason = 'max-frames'
                    break
                prompted = (exchange.prompt_at is not None if phase == 'boot' else
                            exchange.console.endswith(session.prompt) and (finished is None or finished()))
                if prompted and frames and now - exchange.console_at >= quiet_s:
                    stop_reason = 'prompt'
                    break
                identity = (identity + 1) & 0xffffffff or 1
                grid, timing = stream.receive(exchange, controls, identity)
                if 'dropped' in timing:
                    dropped += 1
                    consecutive += 1
                    session.event('record-frame-dropped', reason=timing['dropped'],
                                  resync_bytes=timing['resync_bytes'])
                    if consecutive >= bridge.MAX_CONSECUTIVE_DROPS:
                        session.fault(f'{consecutive} consecutive readouts lost; link unusable')
                    continue
                consecutive = 0
                if grid is not None:
                    frames += 1
                    sink(grid, timing)
                _pump_until(exchange, timing['request_started_at'] + interval_s)
        except BaseException as exc:
            primary = exc
            raise
        finally:
            released = _release(session, exchange, token)
            exchange.pump_text()
            if phase == 'boot':
                session._boot_transcript += exchange.console
            session.status.mode = prior_mode if released and phase == 'boot' else 'unknown'
            session.event('record-exit', phase=phase, frames=frames, dropped=dropped, released=released,
                          stop=stop_reason, console_bytes=len(exchange.console),
                          resync_bytes=exchange.splitter.discarded)
            if not released and primary is None:
                session.fault('bridge release unproven; token state uncertain')
        return {'phase': phase, 'frames': frames, 'dropped': dropped, 'stop': stop_reason,
                'seconds': round(time.monotonic() - started, 3), 'console': bytes(exchange.console),
                'resync_bytes': exchange.splitter.discarded, 'token': f'{token:08x}',
                'claimed_at': started, 'prompt_at': exchange.prompt_at}
    return session._operation(operation, admission=admission, preserve_foreground=True)


class _Controls:
    """stream.receive's stop flag; a recording ends between frames, never mid-readout."""
    def __init__(self):
        import threading
        self.exit = threading.Event()


def _pump_until(exchange, until):
    """Keep draining console text (it must not back up behind the paced readout) until `until`."""
    while True:
        now = time.monotonic()
        if now >= until:
            return
        data = exchange.s.t.read_binary(stream.READ_CHUNK, deadline=until)
        if data:
            exchange.s._retain(data)
            exchange.splitter.feed(data)
            exchange.pump_text()       # a late probe reply stays queued for the next readout
        else:
            exchange.s.sleep(min(0.002, max(0.0, until - now)))


def _release(session, exchange, token):
    try:
        if getattr(session.t, 'closed', False) or getattr(session.t, 'wire_fault', False):
            raise RuntimeError('native adapter closed or wire-faulted')
        if exchange.frame_terminal_proven:
            exchange.splitter.strict = False
        response = exchange.transact(hb.release(exchange.next_seq(), token), retries=0)
    except Exception as exc:
        session.event('record-release-failure', error=f'{type(exc).__name__}: {exc}')
        return False
    return bool(response.ok and response.address == token and not response.data & 0x30000
                and exchange.frame_terminal_proven)


class FrameLog:
    """frames JSONL: one object per complete readout, the grid as hex, host monotonic and UTC times."""

    def __init__(self, path):
        self.path = Path(path)
        self.file = self.path.open('x')
        self.count = 0

    def __call__(self, grid, timing):
        self.file.write(json.dumps({
            'i': self.count, 'request': timing['request_started_at'], 'received': timing['received_at'],
            'utc': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds'),
            'grid': grid.hex()}) + '\n')
        self.file.flush()
        self.count += 1

    def close(self):
        self.file.close()


def load_frames(path):
    """[(received seconds, 2400-byte grid)] in capture order; malformed lines are refused."""
    frames = []
    for number, line in enumerate(Path(path).read_text().splitlines(), 1):
        item = json.loads(line)
        grid = bytes.fromhex(item['grid'])
        if len(grid) != hb.FRAME_BYTES or item['i'] != len(frames):
            raise ValueError(f'{path}:{number}: frame index or size')
        if frames and item['received'] < frames[-1][0]:
            raise ValueError(f'{path}:{number}: time reversal')
        frames.append((float(item['received']), grid))
    if not frames:
        raise ValueError(f'{path}: no frames')
    return frames


# ---- console UART boot capture ---------------------------------------------------------------
UART_POLL_SECONDS = 0.05
UART_COLOR = 0xA0            # bright green on black: the UART terminal render is never mistaken for VGA


def uart_boot(session, sink, *, max_seconds=120.0, quiet_s=QUIET_SECONDS):
    """Passively read the console UART from CPU release until a line-start prompt has appeared and
    the console has then stayed quiet for `quiet_s`; sends nothing and claims nothing. Every chunk
    goes to `sink(data, received_at)` (host monotonic arrival time) and extends the Session's boot
    transcript, so the ordinary post-DMA sync proves the prompt afterwards. The capture opens with
    one empty chunk at its start, the CPU-release side of the first byte."""
    if not 0 < max_seconds <= 600 or not 0 < quiet_s <= 60:
        raise ValueError('max_seconds (0, 600] s and quiet (0, 60] s required')

    def admission():
        if session.t.baudrate != RECORD_BAUD or session.status.baud != RECORD_BAUD:
            raise ValueError('UART boot capture requires the 2 Mbaud DMA/Linux console')
        if session.status.mode != 'boot-pending':
            raise ValueError('UART boot capture requires a boot-pending Session directly after DMA load')

    def operation():
        boot = session._boot_transcript
        started = time.monotonic()
        pending, session._pending = bytes(getattr(session, '_pending', b'')), b''
        sink(pending, started)                      # bytes already read at release, if any
        boot += pending
        chunks, last_at, prompt_at, stop = 0, started, None, None
        if boot.startswith(session.prompt) or boot.find(b'\n' + session.prompt) >= 0:
            prompt_at = started
        while True:
            now = time.monotonic()
            if prompt_at is not None and now - last_at >= quiet_s:
                stop = 'prompt'
                break
            if now - started >= max_seconds:
                stop = 'max-seconds'
                break
            data = session.t.read_binary(stream.READ_CHUNK, deadline=now + UART_POLL_SECONDS)
            if not data:
                session.sleep(0.001)
                continue
            at = time.monotonic()
            session._retain(data)
            seen = max(0, len(boot) - len(session.prompt))
            boot += data
            if len(boot) > MAX_UART_BYTES:
                session.fault('UART boot capture exceeds its byte cap')
            sink(data, at)
            chunks, last_at = chunks + 1, at
            if prompt_at is None and boot.find(b'\n' + session.prompt, seen) >= 0:
                prompt_at = at
        session.event('uart-boot-exit', chunks=chunks, bytes=len(boot), stop=stop)
        return {'phase': 'uart-boot', 'chunks': chunks, 'bytes': len(boot), 'stop': stop,
                'seconds': round(time.monotonic() - started, 3), 'started_at': started, 'prompt_at': prompt_at}
    return session._operation(operation, passive=True, admission=admission)


MAX_UART_BYTES = 1 << 20     # n2l_console BOOT_TRANSCRIPT_BYTES


class ChunkLog:
    """UART JSONL: one object per received chunk, host monotonic and UTC arrival times, data as hex."""

    def __init__(self, path):
        self.path = Path(path)
        self.file = self.path.open('x')
        self.count = 0

    def __call__(self, data, received_at):
        self.file.write(json.dumps({
            'i': self.count, 'received': received_at,
            'utc': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds'),
            'data': bytes(data).hex()}) + '\n')
        self.file.flush()
        self.count += 1

    def close(self):
        self.file.close()


def load_chunks(path):
    """[(received seconds, bytes)] in arrival order; malformed lines are refused."""
    chunks = []
    for number, line in enumerate(Path(path).read_text().splitlines(), 1):
        item = json.loads(line)
        if item['i'] != len(chunks):
            raise ValueError(f'{path}:{number}: chunk index')
        if chunks and item['received'] < chunks[-1][0]:
            raise ValueError(f'{path}:{number}: time reversal')
        chunks.append((float(item['received']), bytes.fromhex(item['data'])))
    if not chunks:
        raise ValueError(f'{path}: no chunks')
    return chunks


class Terminal:
    """A minimal 80x30 serial terminal for the console byte stream: printable bytes (CP437 glyphs
    above 0x7f) with deferred autowrap, CR, LF with scrolling, BS and TAB. CSI sequences handle
    cursor position (H/f), erase in display (J) and erase in line (K); other escapes (with their
    intermediate bytes, e.g. ESC ( B) are consumed."""

    COLUMNS, ROWS = 80, 30

    def __init__(self):
        self.cells = bytearray(b' ' * (self.COLUMNS * self.ROWS))
        self.row = self.column = 0
        self.wrap = False
        self.escape = None

    def screen(self):
        return bytes(self.cells)

    def feed(self, data):
        for byte in data:
            if self.escape is not None:
                self._escape(byte)
            elif byte == 0x1b:
                self.escape = bytearray()
            elif byte == 0x0d:
                self.column, self.wrap = 0, False
            elif byte == 0x0a:
                self._line_feed()
            elif byte == 0x08:
                self.column, self.wrap = max(0, self.column - 1), False
            elif byte == 0x09:
                self.column = min(self.COLUMNS - 1, (self.column // 8 + 1) * 8)
            elif byte >= 0x20 and byte != 0x7f:
                if self.wrap:
                    self.column, self.wrap = 0, False
                    self._line_feed()
                self.cells[self.row * self.COLUMNS + self.column] = byte
                if self.column == self.COLUMNS - 1:
                    self.wrap = True
                else:
                    self.column += 1

    def _line_feed(self):
        self.wrap = False
        if self.row == self.ROWS - 1:
            del self.cells[:self.COLUMNS]
            self.cells += b' ' * self.COLUMNS
        else:
            self.row += 1

    def _escape(self, byte):
        sequence = self.escape
        sequence.append(byte)
        if sequence[0] not in (ord('['), 0):
            if not 0x20 <= byte <= 0x2f or len(sequence) > 32:
                self.escape = None              # ESC, intermediates (e.g. '(' of ESC ( B), final: consumed
            return
        if len(sequence) == 1:                  # CSI introducer
            return
        if not 0x40 <= byte <= 0x7e:
            if len(sequence) > 32:
                del sequence[1:-1]              # overlong: consumed to its final byte, never executed
                sequence[0] = 0
            return
        self.escape = None
        if sequence[0] != ord('['):
            return
        parameters = [int(p) if p.isdigit() else 0 for p in sequence[1:-1].decode('latin-1').split(';')]
        first = parameters[0] if parameters else 0
        if byte in b'Hf':
            row = (parameters[0] if parameters and parameters[0] else 1) - 1
            column = (parameters[1] if len(parameters) > 1 and parameters[1] else 1) - 1
            self.row, self.column = min(row, self.ROWS - 1), min(column, self.COLUMNS - 1)
            self.wrap = False
        elif byte == ord('J'):
            at = self.row * self.COLUMNS + self.column
            begin, end = {0: (at, len(self.cells)), 1: (0, at + 1)}.get(first, (0, len(self.cells)))
            self.cells[begin:end] = b' ' * (end - begin)
        elif byte == ord('K'):
            line = self.row * self.COLUMNS
            begin, end = {0: (line + self.column, line + self.COLUMNS),
                          1: (line, line + self.column + 1)}.get(first, (line, line + self.COLUMNS))
            self.cells[begin:end] = b' ' * (end - begin)


def pause_points(chunks, pauses):
    """[(chunk index, ms)] for each (text, ms) editorial pause: the chunk whose arrival first
    completes `text` in the stream. A text that never appears is refused."""
    points, stream = [], b''
    ends = []
    for _, data in chunks:
        stream += data
        ends.append(len(stream))
    for text, ms in pauses:
        at = stream.find(text.encode('latin-1'))
        if at < 0:
            raise ValueError(f'pause text not in the capture: {text!r}')
        done = at + len(text.encode('latin-1'))
        points.append((next(i for i, end in enumerate(ends) if end >= done), ms))
    return points


def terminal_frames(chunks):
    """[(received, 80x30 screen)] after each chunk, as a real terminal would show the stream."""
    terminal, frames = Terminal(), []
    for at, data in chunks:
        terminal.feed(data)
        frames.append((at, terminal.screen()))
    return frames


def segments(frames, *, start=0, end=None, hold_ms=3000):
    """Distinct consecutive grids with their real display time in ms: each grid lasts until the next
    differing grid was received; the last one is held `hold_ms`."""
    frames = frames[start:end]
    result = []
    for at, grid in frames:
        if result and result[-1][0] == grid:
            continue
        result.append([grid, at])
    timed = []
    for index, (grid, at) in enumerate(result):
        following = result[index + 1][1] if index + 1 < len(result) else None
        timed.append((grid, hold_ms if following is None else (following - at) * 1000))
    return timed


def schedule(timed, *, speed=1.0, min_delay_ms=GIF_MIN_DELAY_MS, hold_ms=3000):
    """GIF frames as (grid, delay ms in 10 ms units). Delays are real intervals / speed; a frame whose
    scaled time is under `min_delay_ms` is dropped and its time goes to the previous frame, so total
    time is preserved within 10 ms per frame. The final frame keeps `hold_ms` unscaled."""
    if not speed > 0:
        raise ValueError('speed must be positive')
    out, carry = [], 0.0
    for index, (grid, ms) in enumerate(timed):
        last = index == len(timed) - 1
        scaled = hold_ms if last else ms / speed
        if out and not last and scaled < min_delay_ms:
            carry += scaled
            continue
        if out:
            previous, delay = out[-1]
            out[-1] = (previous, delay + carry)
        carry = 0.0
        out.append((grid, scaled))
    return [(grid, max(min_delay_ms, int(round(delay / 10.0)) * 10)) for grid, delay in out]


def capture(grid, font, color=DRIVER_COLOR, ctrl=DRIVER_CTRL):
    return media.Capture((0, 0, 0, 0), ctrl, color, bytes(grid), bytes(font), (0, 0, 0, 0))


def encode_gif(frames, font, *, color=DRIVER_COLOR):
    """Exact 16-entry IRGB palette, no quantization or smoothing; returns GIF bytes after decoding
    every frame back and comparing pixels and delays."""
    from io import BytesIO
    from PIL import Image
    if not frames:
        raise ValueError('no frames')
    images = []
    for grid, _ in frames:
        image = Image.frombytes('P', (640, 480), media.indices(capture(grid, font, color)))
        image.putpalette(media.palette() + bytes(256 * 3 - 48))
        images.append(image)
    out = BytesIO()
    images[0].save(out, format='GIF', save_all=True, append_images=images[1:],
                   duration=[delay for _, delay in frames], loop=0, optimize=False, disposal=1)
    data = out.getvalue()
    verify_gif(data, frames, font, color=color)
    return data


def verify_gif(data, frames, font, *, color=DRIVER_COLOR):
    from io import BytesIO
    from PIL import Image
    with Image.open(BytesIO(data)) as movie:
        if movie.format != 'GIF' or movie.n_frames != len(frames) or movie.info.get('loop') != 0:
            raise ValueError('GIF framing differs')
        for n, (grid, delay) in enumerate(frames):
            movie.seek(n)
            if (movie.size != (640, 480) or movie.info.get('duration') != delay or
                    movie.convert('RGB').tobytes() != media.rgb(capture(grid, font, color))):
                raise ValueError(f'GIF frame {n} pixels or delay differ')


PRINTK_TIME = re.compile(rb'^\[ *[0-9]+\.[0-9]+\] ', re.M)


def transcript_lines(raw, *, begin=b'Linux version', prompt=b'# '):
    """Kernel/userspace console lines from the first `begin` up to the first line-start prompt, with
    printk timestamps and CRs removed; for comparing a recorded boot with an unrecorded one."""
    start = raw.find(begin)
    if start < 0:
        raise ValueError('boot banner not found')
    start = raw.rfind(b'\n', 0, start) + 1
    end = raw.find(b'\n' + prompt, start)
    if end < 0:
        raise ValueError('prompt not found')
    body = PRINTK_TIME.sub(b'', raw[start:end].replace(b'\r', b''))
    return body.split(b'\n')


def compare_transcripts(a, b, **kwargs):
    left, right = transcript_lines(a, **kwargs), transcript_lines(b, **kwargs)
    import difflib
    diff = list(difflib.unified_diff([x.decode('latin-1') for x in left], [x.decode('latin-1') for x in right],
                                     lineterm='', n=0))
    return {'lines': [len(left), len(right)], 'identical': left == right,
            'differences': [d for d in diff if d[:1] in '+-' and d[:3] not in ('+++', '---')]}


# ---- board session ---------------------------------------------------------------------------
FONT_QUARTER_WORDS = 256


def devmem_text(words):
    """BusyBox `devmem ADDR 32` output for each word: 0x%08X and a newline."""
    return ''.join(f'0x{word:08X}\n' for word in words).encode('ascii')


def font_quarter_command(quarter):
    base = VGA_BASE + FONT_OFFSET + quarter * FONT_QUARTER_WORDS * 4
    return (f'a={base:#x};i=0;while [ $i -lt {FONT_QUARTER_WORDS} ];do devmem $((a+i*4)) 32;i=$((i+1));done'
            ' | sha256sum')


def font_quarter_expected(font, quarter):
    words = [int.from_bytes(font[i:i + 4], 'little') for i in range(0, len(font), 4)]
    part = words[quarter * FONT_QUARTER_WORDS:(quarter + 1) * FONT_QUARTER_WORDS]
    return hashlib.sha256(devmem_text(part)).hexdigest()


def font_check(session, font):
    """Checked shell reads of the 4096-byte font RAM, hashed on the guest as `devmem` text in four
    1 KiB quarters, and the CTRL/COLOR registers (BusyBox devmem on /dev/mem, as vga-dump; `dd` on
    /dev/mem returns no bytes for this window). Nothing is written to the VGA windows."""
    quarters = []
    for quarter in range(4):
        body = session.exec(font_quarter_command(quarter), 60, echo_credit=True).decode('ascii', 'replace')
        board = body.split()[0] if body.strip() else ''
        quarters.append({'board': board, 'reference': font_quarter_expected(font, quarter),
                         'match': board == font_quarter_expected(font, quarter)})
    color = session.exec(f'devmem {VGA_BASE + 4:#x} 32', echo_credit=True).decode('ascii', 'replace').strip()
    ctrl = session.exec(f'devmem {VGA_BASE:#x} 32', echo_credit=True).decode('ascii', 'replace').strip()
    return {'font_reference_sha256': hashlib.sha256(font).hexdigest(), 'font_quarters': quarters,
            'font_match': all(q['match'] for q in quarters),
            'color': color, 'color_match': _hex(color) == DRIVER_COLOR,
            'ctrl': ctrl, 'ctrl_match': _hex(ctrl) == DRIVER_CTRL}


def _hex(text):
    try:
        return int(text, 16)
    except ValueError:
        return None


def stage_program(session, data, path):
    """Checked base64 lines into the FPGA Inbox, decoded and hashed on the guest; returns the sha256.
    Larger than the 32 KiB checked program upload, smaller than the 256 KiB present-check bound."""
    from src.nand2linux.tools import n2l_build_run as build_run
    digest = hashlib.sha256(data).hexdigest()
    encoded = path + '.b64'
    if len(data) > build_run.PRESENT_MAX_BYTES:
        raise ValueError('program exceeds the checked staging bound')

    def empty(command):
        body = session.exec(command, echo_credit=True)
        if body != b'':
            raise RuntimeError(f'unexpected output from staging line: {body[:80]!r}')
    directory = path.rsplit('/', 1)[0]
    empty(f'mkdir -p {shlex.quote(directory)} && test ! -e {shlex.quote(path)} && : > {shlex.quote(encoded)}')
    for offset in range(0, len(data), UPLOAD_CHUNK):
        chunk = base64.b64encode(data[offset:offset + UPLOAD_CHUNK]).decode('ascii')
        empty(f"printf '%s' '{chunk}' >> {shlex.quote(encoded)}")
    empty(f'base64 -d {shlex.quote(encoded)} > {shlex.quote(path)} && rm {shlex.quote(encoded)}')
    (command, expected), = build_run.preparation(path, digest)
    body = session.exec(command, echo_credit=True)
    if build_run.helper_absent(body, build_run.HELPER):
        (command, expected), = build_run.preparation(path, digest, inline=True)
        body = session.exec(command, echo_credit=True)
    if body != expected:
        raise RuntimeError('staged program check failed: ' + build_run.check_failure(body, digest))
    return digest


# ---- typed shell script (JTAG keyboard) ------------------------------------------------------
KEY_HOLD_SECONDS = 0.03      # make -> break, as a short key press
KEY_GAP_SECONDS = (0.12, 0.22)   # seeded uniform key-to-key interval: human typing speed
THINK_SECONDS = 0.8          # pause after the prompt appears before the first key of a command
PROMPT_WAIT_SECONDS = 60.0   # a `type` step waits at most this long for the prompt
SCRIPT_MAX_STEPS = 64


def parse_script(text):
    """Steps from a script: `type TEXT` (wait for the prompt, type TEXT and Enter), `press TEXT`
    (type TEXT now, no Enter, e.g. `q` to quit top) and `wait SECONDS`. `#` starts a comment line;
    blank lines are ignored. Every key must have a Set-2 scan code."""
    from tools.jtag import n2a_jtag_keyboard as jtag
    steps = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        verb, _, argument = line.partition(' ')
        if verb in ('type', 'press'):
            if not argument or not argument.isprintable():
                raise ValueError(f'script line {number}: {verb} needs printable text')
            try:
                jtag.key_strokes(argument.encode())
            except ValueError as exc:
                raise ValueError(f'script line {number}: {exc}') from None
            steps.append((verb, argument))
        elif verb == 'wait':
            try:
                seconds = float(argument)
            except ValueError:
                raise ValueError(f'script line {number}: wait needs seconds') from None
            if not 0 < seconds <= 60:
                raise ValueError(f'script line {number}: wait (0, 60] s')
            steps.append((verb, seconds))
        else:
            raise ValueError(f'script line {number}: unknown step {verb!r}')
    if not steps or len(steps) > SCRIPT_MAX_STEPS:
        raise ValueError(f'script needs 1..{SCRIPT_MAX_STEPS} steps')
    return steps


class Typist:
    """Types script steps through a JTAG keyboard session in a thread at human speed: each key is a
    press (make codes, KEY_HOLD_SECONDS, break codes) and the next key starts a seeded random
    KEY_GAP_SECONDS after the previous one began. Every key and step is logged with its host
    monotonic and UTC time. An error ends the script; it is kept in `error`."""

    def __init__(self, keyboard, steps, *, seed, log, jtag=None, clock=time.monotonic, sleep=time.sleep):
        import random
        import threading
        if jtag is None:
            from tools.jtag import n2a_jtag_keyboard as jtag
        self.keyboard, self.steps, self.jtag, self.log = keyboard, steps, jtag, log
        self.random, self.clock, self.sleep = random.Random(seed), clock, sleep
        self.done, self.stopping = threading.Event(), threading.Event()
        self.thread = None
        self.error = None
        self.keys = 0
        self.prompted = None

    def start(self, prompted):
        import threading
        self.prompted = prompted
        self.thread = threading.Thread(target=self._run, name='n2l-vga-typist', daemon=True)
        self.thread.start()

    def finished(self):
        return self.done.is_set()

    def stop(self, seconds=2 * 3.0 + 1):
        """Stop between keys (a pressed key is always released first) and join the thread."""
        self.stopping.set()
        if self.thread is not None:
            self.thread.join(seconds)
            if self.thread.is_alive():
                raise RuntimeError('typist did not stop')

    def _note(self, **fields):
        self.log(dict(fields, at=self.clock(),
                      utc=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds')))

    def _run(self):
        try:
            for index, (verb, argument) in enumerate(self.steps):
                self._check()
                self._note(step=index, verb=verb, argument=argument)
                if verb == 'wait':
                    self._pause(argument)
                    continue
                if verb == 'type':
                    deadline = self.clock() + PROMPT_WAIT_SECONDS
                    while not self.prompted():
                        self._check()
                        if self.clock() >= deadline:
                            raise RuntimeError(f'no prompt within {PROMPT_WAIT_SECONDS} s before {argument!r}')
                        self.sleep(0.02)
                    self._pause(THINK_SECONDS)
                self._type(argument + ('\n' if verb == 'type' else ''))
        except Exception as exc:
            self.error = f'{type(exc).__name__}: {exc}'
            self._note(error=self.error)
        finally:
            self.done.set()

    def _check(self):
        if self.stopping.is_set():
            raise RuntimeError('stopped before the script finished')

    def _pause(self, seconds):
        if self.stopping.wait(seconds):
            self._check()

    def _type(self, text):
        for make, release in self.jtag.key_strokes(text.encode()):
            self._check()
            began = self.clock()
            deadline = began + self.jtag.BATCH_SECONDS * 2
            self.jtag.send_all(self.keyboard, make, deadline=deadline, sleep=self.sleep)
            self._note(key=self.keys, codes=(make + release).hex())
            self.sleep(KEY_HOLD_SECONDS)
            self.jtag.send_all(self.keyboard, release, deadline=deadline, sleep=self.sleep)
            self.keys += 1
            self.sleep(max(0.0, began + self.random.uniform(*KEY_GAP_SECONDS) - self.clock()))


class JsonLog:
    """Append-only JSONL file of dicts, flushed per line (thread-safe enough for one writer)."""

    def __init__(self, path):
        self.file = Path(path).open('x')

    def __call__(self, item):
        self.file.write(json.dumps(item) + '\n')
        self.file.flush()

    def close(self):
        self.file.close()


def open_keyboard(settings):
    """The console's JTAG keyboard transport and session from the console Settings (exact cable and
    device names are mandatory, as for `n2l_headless type`)."""
    from src.nand2linux.tools import n2l_console_quartus as quartus, n2l_headless as headless
    from tools.jtag import n2a_jtag_keyboard as jtag
    data = {k: settings[k] for k in headless.JTAG_SETTING_KEYS if k in settings}
    data.setdefault('quartus_bin', quartus.QUARTUS_BIN)
    data = jtag.settings(data)
    if not data['jtag_cable']:
        raise ValueError('JTAG input unavailable: configure exact cable and device names')
    transport = jtag.open_transport(data)
    try:
        session = jtag.Session(transport)
    except BaseException:
        transport.close()
        raise
    return transport, session, {k: data[k] for k in ('jtag_cable', 'jtag_device')}


def run_session(args, settings, *, out, keyboard=None):
    from src.nand2linux.tools import n2l_console as core, n2l_console_dma as dma, n2l_headless as headless
    from src.nand2linux.tools import n2l_build_run as build_run
    port = args.port or settings.get('port')
    if not port:
        raise ValueError('no serial port: pass --port or set it in console Settings')
    if args.program and args.script:
        raise ValueError('--program and --script are separate sessions')
    images = [args.firmware, args.kernel, args.dtb]
    prepared, plan = dma.read_plan([v for p in images for v in (str(p), headless.sha256(p))] + ['LOADER_READY'])
    font = reference_font()
    program = Path(args.program).read_bytes() if args.program else None
    script = Path(args.script).read_text() if args.script else None
    steps = parse_script(script) if script is not None else None
    result = {'port': port, 'images': {Path(p).name: headless.sha256(p) for p in images},
              'font_reference_sha256': hashlib.sha256(font).hexdigest(), 'interval_s': args.interval,
              'quiet_s': args.quiet, 'boot_record': args.boot_record,
              'status': 'error'}
    if program is not None:
        result['program'] = {'name': Path(args.program).name, 'sha256': hashlib.sha256(program).hexdigest(),
                             'bytes': len(program), 'arguments': args.arguments}
    if steps is not None:
        result['script'] = {'name': Path(args.script).name, 'sha256': hashlib.sha256(script.encode()).hexdigest(),
                            'steps': len(steps), 'seed': args.seed}
    if not args.yes:
        return 0, dict(result, status='plan', dry_run='nothing opened; add --yes to load and record the board')
    headless.hardware_free()
    out.mkdir(parents=True, exist_ok=False)
    (out / 'plan.json').write_text(json.dumps(plan, indent=2, default=str))
    transport = None
    try:
        with (out / 'rx.raw').open('xb') as rx, (out / 'tx.raw').open('xb') as tx, \
                (out / 'events.jsonl').open('xb') as events:
            s = core.Session(core.open_port(port), rx=rx, tx=tx, events=events)
            try:
                started = time.monotonic()
                loaded = s.dma_load(prepared, plan, confirmation=plan['confirmation'], loader_ready=True,
                                    observe_boot=False)
                result['dma'] = {k: v for k, v in loaded.items() if k != 'segments'}
                result['dma_done_utc'] = _utc()
                dma_done = time.monotonic()
                result['dma_seconds'] = round(dma_done - started, 3)
                if args.boot_record == 'uart':
                    log = ChunkLog(out / 'uart.jsonl')
                    try:
                        boot = uart_boot(s, log, max_seconds=args.boot_seconds, quiet_s=args.quiet)
                    finally:
                        log.close()
                    result['uart_boot'] = dict(boot, start_after_dma_s=round(boot['started_at'] - dma_done, 3))
                    if boot['prompt_at'] is not None:
                        result['uart_boot']['prompt_after_dma_s'] = round(boot['prompt_at'] - dma_done, 3)
                    (out / 'boot-console.raw').write_bytes(bytes(s._boot_transcript))
                else:
                    log = FrameLog(out / 'boot.jsonl')
                    try:
                        boot = record(s, log, phase='boot', interval_s=args.interval,
                                      max_seconds=args.boot_seconds, quiet_s=args.quiet)
                    finally:
                        log.close()
                    (out / 'boot-console.raw').write_bytes(bytes(s._boot_transcript))
                    result['boot'] = {k: v for k, v in boot.items() if k != 'console'}
                    result['boot']['claim_after_dma_s'] = round(boot['claimed_at'] - dma_done, 3)
                    if boot['prompt_at'] is not None:
                        result['boot']['prompt_after_dma_s'] = round(boot['prompt_at'] - dma_done, 3)
                result['sync'] = s.sync_linux()
                result['font_check'] = font_check(s, font)
                if program is not None:
                    path = build_run.FPGA_INBOX + '/' + Path(args.program).stem[:24]
                    digest = stage_program(s, program, path)
                    line, encoded = build_run.command(path, digest, args.arguments)
                    result['program']['command'] = line
                    s.bridge_probe()
                    s.input(encoded, approved_run=core.ApprovedRunInput(encoded, path, digest))
                    result['program']['started_utc'] = _utc()
                    log = FrameLog(out / 'run.jsonl')
                    try:
                        run = record(s, log, phase='run', interval_s=args.interval, max_seconds=args.run_seconds,
                                     quiet_s=args.quiet)
                    finally:
                        log.close()
                    (out / 'run-console.raw').write_bytes(run['console'])
                    result['run'] = {k: v for k, v in run.items() if k != 'console'}
                    result['final_sync'] = s.sync_linux()
                if steps is not None:
                    # The keyboard endpoint is held in the SoC's functional reset while the boot
                    # loader owns the board, so it opens only once Linux is running.
                    transport, keyboard_session, names = (keyboard or open_keyboard)(settings)
                    result['script'].update(names)
                    keys = JsonLog(out / 'keys.jsonl')
                    typist = Typist(keyboard_session, steps, seed=args.seed, log=keys)
                    log = FrameLog(out / 'script.jsonl')
                    try:
                        result['script']['started_utc'] = _utc()
                        run = record(s, log, phase='script', interval_s=args.interval,
                                     max_seconds=args.run_seconds, quiet_s=args.quiet,
                                     on_claim=typist.start, finished=typist.finished)
                    finally:
                        try:            # a typist that cannot stop must not mask the phase's own error
                            typist.stop()
                        except RuntimeError as exc:
                            result['script']['stop_error'] = f'{type(exc).__name__}: {exc}'
                        log.close()
                        keys.close()
                    (out / 'script-console.raw').write_bytes(run['console'])
                    result['script'].update(keys=typist.keys, error=typist.error)
                    result['run'] = {k: v for k, v in run.items() if k != 'console'}
                    result['final_sync'] = s.sync_linux()
                result['status'] = 'ok'
                result['publishable'] = publishable(result)
            except Exception as exc:
                result['error'] = f'{type(exc).__name__}: {exc}'
            finally:
                try:
                    s.disconnect()
                except Exception as exc:
                    result['disconnect'] = f'{type(exc).__name__}: {exc}'
                    result['status'] = 'error'
    finally:
        if transport is not None:
            result.setdefault('script', {})['keyboard_close'] = transport.close()
    (out / 'result.json').write_text(json.dumps(result, indent=2, default=str))
    return (0 if result['status'] == 'ok' and result.get('publishable') else 1), dict(result, out=str(out))


def publishable(result):
    """Publication needs the board font and registers to match the render assumption and every
    recorded phase to have ended at the prompt; the recordings are kept either way."""
    check = result.get('font_check', {})
    phases = [result.get('uart_boot') if result.get('boot_record') == 'uart' else result.get('boot')]
    phases += [result.get('run')] if 'program' in result or 'script' in result else []
    return bool(check.get('font_match') and check.get('color_match') and check.get('ctrl_match') and
                all(phase and phase.get('stop') == 'prompt' for phase in phases) and
                not result.get('script', {}).get('error') and not result.get('script', {}).get('stop_error'))


def _utc():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds')


def render(args):
    frames = load_frames(args.frames)
    font = reference_font()
    start = args.start if args.start is not None else first_change(frames)
    timed = segments(frames, start=start, end=args.end, hold_ms=args.hold)
    gif_frames = schedule(timed, speed=args.speed, min_delay_ms=args.min_delay, hold_ms=args.hold)
    data = encode_gif(gif_frames, font)
    Path(args.out).write_bytes(data)
    first, last = frames[start][0], frames[(args.end or len(frames)) - 1][0]
    return {'frames_recorded': len(frames), 'start_index': start, 'end_index': args.end,
            'distinct_grids': len(timed), 'gif_frames': len(gif_frames),
            'real_seconds': round(last - first, 3), 'speed': args.speed,
            'gif_seconds': round(sum(d for _, d in gif_frames) / 1000, 2), 'min_delay_ms': args.min_delay,
            'hold_ms': args.hold, 'gif_bytes': len(data), 'gif_sha256': hashlib.sha256(data).hexdigest(),
            'font_sha256': hashlib.sha256(font).hexdigest(), 'color': f'{DRIVER_COLOR:#04x}'}


def pause_argument(value):
    text, _, ms = value.rpartition('=')
    if not text or not ms.isdigit() or not 0 < int(ms) <= 30000:
        raise argparse.ArgumentTypeError('TEXT=MS with 1..30000 ms')
    return text, int(ms)


def render_uart(args):
    """The UART chunk log through the terminal as a real-time GIF: one screen per arrival, the same
    merging, scheduling, font and exact palette as `render`, in UART_COLOR."""
    chunks = load_chunks(args.chunks)
    font = reference_font()
    frames = terminal_frames(chunks)
    points = pause_points(chunks, args.pause)
    for index, ms in points:                # editorial holds: every later screen starts ms later
        frames = frames[:index + 1] + [(at + ms / 1000, grid) for at, grid in frames[index + 1:]]
    timed = segments(frames, hold_ms=args.hold)
    gif_frames = schedule(timed, speed=args.speed, min_delay_ms=args.min_delay, hold_ms=args.hold)
    data = encode_gif(gif_frames, font, color=UART_COLOR)
    Path(args.out).write_bytes(data)
    return {'chunks': len(chunks), 'bytes': sum(len(d) for _, d in chunks), 'distinct_screens': len(timed),
            'gif_frames': len(gif_frames), 'real_seconds': round(chunks[-1][0] - chunks[0][0], 3),
            'speed': args.speed, 'gif_seconds': round(sum(d for _, d in gif_frames) / 1000, 2),
            'min_delay_ms': args.min_delay, 'hold_ms': args.hold,
            'pauses': [{'text': text, 'ms': ms, 'chunk': index}
                       for (text, ms), (index, _) in zip(args.pause, points)],
            'gif_bytes': len(data), 'gif_sha256': hashlib.sha256(data).hexdigest(),
            'font_sha256': hashlib.sha256(font).hexdigest(), 'color': f'{UART_COLOR:#04x}'}


def first_change(frames):
    """Index of the last frame before the first change from the initial screen (the readout before
    the Linux VGA console takes over is kept as one opening frame)."""
    for index, (_, grid) in enumerate(frames):
        if grid != frames[0][1]:
            return max(0, index - 1)
    return 0


def parser():
    p = argparse.ArgumentParser(prog='python3 -m src.nand2linux.tools.n2l_vga_record',
                                description=__doc__.split('\n\n', 1)[0])
    sub = p.add_subparsers(dest='action', required=True)
    s = sub.add_parser('session', help='DMA-load Linux, record the boot (and a program) as FRAME readouts')
    s.add_argument('--firmware', required=True, type=Path)
    s.add_argument('--kernel', required=True, type=Path)
    s.add_argument('--dtb', required=True, type=Path)
    s.add_argument('--program', type=Path, help='static RV32 Linux ELF to stage and record, e.g. donut')
    s.add_argument('--arguments', default='', help='program arguments (one line)')
    s.add_argument('--script', type=Path, help='shell script typed through the JTAG keyboard while the VGA '
                                                 'console is recorded (type/press/wait steps)')
    s.add_argument('--seed', type=int, default=533, help='typing-interval seed (default 533)')
    s.add_argument('--boot-record', choices=('vga', 'uart'), default='vga',
                   help='boot recording: VGA readouts (default) or the passive console UART capture')
    s.add_argument('--interval', type=float, default=0.1, help='minimum seconds between readouts (default 0.1)')
    s.add_argument('--quiet', type=float, default=QUIET_SECONDS,
                   help='console silence after the prompt that ends a phase (default 2; longer holds the final '
                        'screen under readout, e.g. for a webcam still)')
    s.add_argument('--boot-seconds', type=float, default=240.0)
    s.add_argument('--run-seconds', type=float, default=120.0)
    s.add_argument('--port', help='serial device (default: console Settings port)')
    s.add_argument('--out', type=Path, help='run directory (default: workdir/vga-record/<time>)')
    s.add_argument('--yes', action='store_true', help='act on the board; without it only the plan is shown')
    r = sub.add_parser('render', help='render a recorded frames JSONL as a GIF')
    r.add_argument('frames', type=Path)
    r.add_argument('--out', required=True, type=Path)
    r.add_argument('--start', type=int, help='first frame index (default: just before the first change)')
    r.add_argument('--end', type=int, help='frame index to stop before (default: all)')
    r.add_argument('--speed', type=float, default=1.0, help='playback speed-up over real time (default 1)')
    r.add_argument('--min-delay', type=int, default=GIF_MIN_DELAY_MS, help='shortest GIF delay in ms')
    r.add_argument('--hold', type=int, default=3000, help='final frame hold in ms')
    u = sub.add_parser('render-uart', help='render a UART chunk log as a terminal GIF')
    u.add_argument('chunks', type=Path)
    u.add_argument('--out', required=True, type=Path)
    u.add_argument('--speed', type=float, default=1.0, help='playback speed-up over real time (default 1)')
    u.add_argument('--min-delay', type=int, default=GIF_MIN_DELAY_MS, help='shortest GIF delay in ms')
    u.add_argument('--hold', type=int, default=3000, help='final frame hold in ms')
    u.add_argument('--pause', type=pause_argument, action='append', default=[], metavar='TEXT=MS',
                   help='editorial hold: keep the screen MS ms longer once TEXT has arrived (repeatable; '
                        'name it in the caption)')
    t = sub.add_parser('transcript', help='compare two boot transcripts without printk timestamps')
    t.add_argument('left', type=Path)
    t.add_argument('right', type=Path)
    return p


def main(argv=None, *, settings=None):
    args = parser().parse_args(argv)
    try:
        if args.action == 'session':
            from src.nand2linux.tools import n2l_headless as headless
            settings = headless.default_settings() if settings is None else settings
            out = args.out or ROOT / 'workdir/vga-record' / time.strftime('%Y%m%dT%H%M%S')
            code, result = run_session(args, settings, out=out)
        elif args.action == 'render':
            code, result = 0, render(args)
        elif args.action == 'render-uart':
            code, result = 0, render_uart(args)
        else:
            result = compare_transcripts(args.left.read_bytes(), args.right.read_bytes())
            code = 0 if result['identical'] else 1
    except (ValueError, OSError, RuntimeError) as exc:
        print(f'n2l_vga_record: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, default=str))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
