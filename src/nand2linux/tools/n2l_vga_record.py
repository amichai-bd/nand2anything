"""Record real VGA text-memory readouts of a Linux boot and a demo; render them as GIFs.

    python3 -m src.nand2linux.tools.n2l_vga_record session --firmware FW --kernel IMAGE --dtb DTB \\
        [--program ELF --arguments '150 33'] [--port DEV] [--interval 0.1] [--yes]
    python3 -m src.nand2linux.tools.n2l_vga_record render RUN/boot.jsonl --out boot.gif [--speed 4]
    python3 -m src.nand2linux.tools.n2l_vga_record transcript A.raw B.raw

`session` drives the console's own DMA load (as `n2l_headless boot`), then claims the UART host
bridge while the Session is still boot-pending -- the recorder's explicit early admission; the
console never claims before a checked prompt -- and streams paced FRAME readouts until the boot
prompt is followed by quiet. It releases the bridge, runs the ordinary post-DMA sync, checks the
board's font RAM and color register against the reference, and with `--program` stages the ELF
through checked shell lines, starts it as an approved foreground Run and records it the same way
until its prompt returns. Every frame is kept with its host timestamps in a JSONL file; console
bytes the splitter separated are kept raw. Without `--yes` nothing is opened.

`render` decodes recorded grids with the n2l_capture_media glyph and palette logic, the reference
VGA8x16 font and the driver's color, merges unchanged frames and writes a GIF whose delays are the
real capture intervals divided by `--speed`. `transcript` compares two boot transcripts with printk
timestamps removed. Owner: wiki/tools/n2l-capture/SPEC.md "Live readout recording".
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


def record(session, sink, *, phase, interval_s=0.1, max_seconds=180.0, quiet_s=QUIET_SECONDS):
    """Claim the bridge, stream FRAMEs at most one per `interval_s` until the console has shown the
    prompt and then stayed quiet for `quiet_s`, then release. For 'boot' the prompt is a line-start
    prompt anywhere (the post-DMA sync's rule: kernel messages may follow it); for 'run' the console
    must end with it, so program output can never end the phase. `sink(grid, timing)` receives each
    complete frame. Returns a summary; the console bytes are in summary['console'].

    phase 'boot' is the only early admission: the Session must be boot-pending after its own DMA
    load at 2 Mbaud. Its console bytes extend the Session's boot transcript, so the ordinary
    post-DMA sync proves the prompt afterwards. phase 'run' needs the console's normal admission
    (checked Linux, or an approved foreground Run with verified bridge presence)."""
    if phase not in ('boot', 'run'):
        raise ValueError('phase must be boot or run')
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
            while True:
                now = time.monotonic()
                if now - started >= max_seconds:
                    stop_reason = 'max-seconds'
                    break
                if frames >= MAX_FRAMES:
                    stop_reason = 'max-frames'
                    break
                prompted = (exchange.prompt_at is not None if phase == 'boot' else
                            exchange.console.endswith(session.prompt))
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


def run_session(args, settings, *, out):
    from src.nand2linux.tools import n2l_console as core, n2l_console_dma as dma, n2l_headless as headless
    from src.nand2linux.tools import n2l_build_run as build_run
    port = args.port or settings.get('port')
    if not port:
        raise ValueError('no serial port: pass --port or set it in console Settings')
    images = [args.firmware, args.kernel, args.dtb]
    prepared, plan = dma.read_plan([v for p in images for v in (str(p), headless.sha256(p))] + ['LOADER_READY'])
    font = reference_font()
    program = Path(args.program).read_bytes() if args.program else None
    result = {'port': port, 'images': {Path(p).name: headless.sha256(p) for p in images},
              'font_reference_sha256': hashlib.sha256(font).hexdigest(), 'interval_s': args.interval,
              'quiet_s': args.quiet,
              'status': 'error'}
    if program is not None:
        result['program'] = {'name': Path(args.program).name, 'sha256': hashlib.sha256(program).hexdigest(),
                             'bytes': len(program), 'arguments': args.arguments}
    if not args.yes:
        return 0, dict(result, status='plan', dry_run='nothing opened; add --yes to load and record the board')
    headless.hardware_free()
    out.mkdir(parents=True, exist_ok=False)
    (out / 'plan.json').write_text(json.dumps(plan, indent=2, default=str))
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
            log = FrameLog(out / 'boot.jsonl')
            try:
                boot = record(s, log, phase='boot', interval_s=args.interval, max_seconds=args.boot_seconds,
                              quiet_s=args.quiet)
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
    (out / 'result.json').write_text(json.dumps(result, indent=2, default=str))
    return (0 if result['status'] == 'ok' and result.get('publishable') else 1), dict(result, out=str(out))


def publishable(result):
    """Publication needs the board font and registers to match the render assumption and every
    recorded phase to have ended at the prompt; the recordings are kept either way."""
    check = result.get('font_check', {})
    phases = [result.get('boot')] + ([result.get('run')] if 'program' in result else [])
    return bool(check.get('font_match') and check.get('color_match') and check.get('ctrl_match') and
                all(phase and phase.get('stop') == 'prompt' for phase in phases))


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
