"""nand2linux UART console core: one session, one serial owner, serialized bounded operations.

Owning specification: wiki/tools/n2l-console/SPEC.md. Shared CLI/API/TUI backend:
  Session.listen / sync_linux / exec / input / retrieve_text_file / readtext / upload_helper /
  upload_program / run_program / cancel / disconnect.
`serial` is imported only on explicit connection; --plan, --help and tests need no device.
No automatic reset, retry, purge, or mode inference from an open port. Any transport exception,
short write, late return, unexpected reply or deadline latches the session faulted (sticky):
no further write is possible. Unresolved live/receiver ownership persists across disconnect
and process restart; a new session may listen passively but cannot write or sync.
Every received byte is appended to the raw RX log at the moment it is read, including residual
bytes after a reply and bytes received before an exception.
"""
from __future__ import annotations
import argparse
import base64
import hashlib
import json
import os
import re
import sys
import threading
import subprocess
import select
import secrets
import shlex
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TERM_COLUMNS = 80                # observed BusyBox line-editor profile of the baseline image (see SPEC)
SGR = re.compile(rb'\x1b\[(?:0|00|1|01|0;0|(?:0|00|1|01);3[0-7]|3[0-7])?m')
CHAR_DELAY = 0.020               # per typed byte, 16-byte 16550 FIFO (115200/500000 shell typing)
WINDOWED_TYPING_BAUD = 2000000   # shell lines use echo-credit windows instead of CHAR_DELAY
ECHO_CREDIT_BYTES = 8            # at most this many typed bytes await echo
PASSIVE_POLL_SECONDS = 2.0       # completion bound, distinct from listen observation window
TEXT_WORDS = 600                 # 2400 cells / 4
ROWS, COLS = 30, 80
TEXT_BEGIN = b'VGA-TEXT-BEGIN 600\n'
TEXT_END = b'VGA-TEXT-END\n'
TEXT_OUTPUTS = ('stdout', 'uart-ttyS0')
WORD_LINE = re.compile(rb'^0x[0-9A-F]{8}$')
BUDGETS = {'listen': 2.0, 'probe': 5.0, 'exec': 30.0, 'input': 5.0, 'retrieve': 20.0, 'readtext': 20.0}
BOOT_PROMPT_SECONDS = 120.0
BOOT_QUIET_SECONDS = 2.0
BOOT_TRANSCRIPT_BYTES = 1 << 20
RUN_OUTPUT_QUIET_SECONDS = 2.0   # after a confirmed Run, silence that ends the passive drain
RUN_OUTPUT_DRAIN_SECONDS = 10.0  # bound on that drain before a shell command refuses to type
RUN_OUTPUT_BYTES = 1 << 20
EXIT = {'ok': 0, 'fail': 1, 'usage': 2, 'unsupported': 3, 'mode': 4}
DEVICE_OPS = ('status', 'listen', 'sync', 'exec', 'input', 'retrieve', 'readtext', 'upload')
LINUX_OPS = ('exec', 'input', 'retrieve', 'readtext', 'upload')
PROGRAM_OPS = ('upload-program', 'run-program')
LOADER_OPS = ('load', 'go', 'monitor')
DEVICE_OPS += PROGRAM_OPS + ('live',) + LOADER_OPS
LINUX_OPS += PROGRAM_OPS + ('live',)
UNSUPPORTED = {
    'run': 'use explicit run-program ELF SHA GUEST [ARGS] with its supported profile and plan confirmation',
    'peek': 'safe MMIO region table not yet specified',
    'poke': 'mutating; plan/confirm/bounds not yet specified',
    'reboot': 'generic reboot is unsupported; canonical warm-reset hardware does not establish the loaded image; '
              'warm restart requires the separate confirmed /warm-reset consumer and matched deployment, '
              'no guessed address, no JTAG/power/reconfiguration fallback',
}


class ConsoleError(RuntimeError):
    """Operation failed; Session.status.health tells whether the wire is now faulted."""


class Busy(ConsoleError):
    pass


class WrongMode(ConsoleError):
    pass


class OutputPending(ConsoleError):
    """Program output still arrived at the drain bound; nothing was typed, the Session stays healthy."""


def validate_text_output(profile: str) -> str:
    if profile not in TEXT_OUTPUTS:
        raise ValueError('text output must be stdout or uart-ttyS0 (fixed platform profile)')
    return profile


def validate_helper_elf(data: bytes, expected_sha256: str) -> dict:
    """Narrow reviewed Clang helper ABI, not a generic ELF loader or code safety proof.
    The caller supplies the independently approved artifact hash. No device I/O."""
    if not isinstance(data, bytes) or not 52 <= len(data) <= 32768:
        raise ValueError('helper must be 52..32768 bytes')
    digest = hashlib.sha256(data).hexdigest()
    if not re.fullmatch('[0-9a-f]{64}', expected_sha256) or digest != expected_sha256:
        raise ValueError('helper SHA256 does not match the approved artifact')
    if data[:9] != b'\x7fELF\x01\x01\x01\x00\x00':
        raise ValueError('helper needs ELF32 little-endian System V ABI')
    kind, machine, version, entry, phoff, shoff, flags, ehsize, phsize, phnum, shsize, shnum, _ = struct.unpack_from('<HHIIIIIHHHHHH', data, 16)
    if (kind, machine, version, flags, ehsize, phsize, shsize) != (2, 243, 1, 0, 52, 32, 40):
        raise ValueError('helper needs static RV32 ILP32 EXEC, flags 0')
    if not phnum or not shnum or phoff < 52 or shoff < 52 or phoff+phnum*32 > len(data) or shoff+shnum*40 > len(data):
        raise ValueError('helper ELF tables truncated or invalid')
    executable = False
    stack = False
    for i in range(phnum):
        typ, off, addr, _, size, memsize, perms, align = struct.unpack_from('<IIIIIIII', data, phoff+i*32)
        if off+size > len(data) or (typ == 1 and (size > memsize or addr+memsize > 0x100000000)):
            raise ValueError('helper segment outside ELF/RV32 bounds')
        if typ in (2, 3) or (typ == 1 and perms & 3 == 3):
            raise ValueError('helper must have no dynamic/interpreter or writable executable segment')
        if typ == 0x6474e551:
            if perms != 6:
                raise ValueError('helper requires non-executable stack')
            stack = True
        if typ == 1:
            if align != 4096 or (addr-off) % align:
                raise ValueError('helper requires congruent 4096-byte load alignment')
            if perms & 1:
                executable |= addr <= entry < addr+size and entry % 4 == 0
                if size % 4 or any(data[p] & 3 != 3 for p in range(off, off+size, 4)):
                    raise ValueError('helper code must contain only uncompressed instructions')
    # Exact reviewed Clang ISA/stack attributes; other producer profiles are unsupported.
    attrs = []
    for i in range(shnum):
        _, typ, _, _, off, size, *_ = struct.unpack_from('<IIIIIIIIII', data, shoff+i*40)
        if typ != 8 and off+size > len(data):
            raise ValueError('helper section truncated')
        if typ == 0x70000003:
            attrs.append(data[off:off+size])
    arch = b'rv32i2p1_m2p0_a2p1_zicsr2p0_zifencei2p0\0'
    payload = b'\x04\x10\x05' + arch
    file_tag = b'\x01' + struct.pack('<I', 5+len(payload)) + payload
    expected_attrs = b'A' + struct.pack('<I', 10+len(file_tag)) + b'riscv\0' + file_tag
    if not executable or not stack or attrs != [expected_attrs]:
        raise ValueError('helper entry/stack/ISA attributes outside reviewed RV32 profile')
    return {'sha256': digest, 'bytes': len(data), 'elf': 'static ELF32 LE RV32IMA ILP32',
            'entry': entry, 'chunks': (len(data)+191)//192}


def validate_program_elf(data: bytes, digest: str) -> dict:
    """Explicit Clang static program subset; helper acceptance is not broadened."""
    result = validate_helper_elf(data, digest)
    phoff = struct.unpack_from('<I', data, 28)[0]
    phnum = struct.unpack_from('<H', data, 44)[0]
    extents = []
    for i in range(phnum):
        typ, off, addr, _, size, memsize, perms, align = struct.unpack_from('<IIIIIIII', data, phoff+i*32)
        if typ not in (1, 6, 0x6474e551, 0x70000003):
            raise ValueError('program header outside static Clang program profile')
        if typ == 1:
            if not memsize or addr < 0x10000 or addr+memsize > 0x10000000 or perms & ~7:
                raise ValueError('program load outside supported user-space extent')
            extents.append((addr, addr+memsize))
    extents.sort()
    if (sum(end-start for start, end in extents) > 1 << 20 or
            any((left[1]+4095)//4096 > right[0]//4096 for left, right in zip(extents, extents[1:]))):
        raise ValueError('program overlapping or excessive load memory')
    return dict(result, profile='rv32-clang-static-v1')


def _program_path(guest):
    component = r'[A-Za-z0-9][A-Za-z0-9_-]{0,23}'
    if not isinstance(guest, str) or not re.fullmatch('/tmp/'+component+'/'+component, guest):
        raise ValueError('program destination must be /tmp/NAME/FILE, components 1..24 plain characters')
    return guest.rsplit('/', 1)[0]


def _program_components(directory):
    return f'test -d /tmp && test ! -L /tmp && test -d {directory} && test ! -L {directory}'


def _program_upload_commands(data, digest, guest):
    """Single sequence used for both preflight costing and execution. No I/O."""
    directory = _program_path(guest)
    encoded, part, probe = (directory+suffix for suffix in ('/.program.b64', '/.program.part', '/.probe'))
    commands = [
        ("printf 'TjJM' | base64 -d", b'N2L'),
        ("printf 'N2L' | wc -c", 3),
        ("printf 'N2L' | sha256sum", hashlib.sha256(b'N2L').hexdigest().encode()+b'  -\n'),
        (f'test -d /tmp && test ! -L /tmp && test -w /tmp && test ! -e {directory} && '
         f'test ! -L {directory} && command -v ln >/dev/null && command -v rm >/dev/null', b''),
        (f'mkdir -m 700 {directory} && (set -C; : > {encoded}) && '
         f'ln -T {encoded} {probe} && ! ln -T {encoded} {probe} 2>/dev/null && rm {probe}', b''),
    ]
    for offset in range(0, len(data), 192):
        chunk = base64.b64encode(data[offset:offset+192]).decode('ascii')
        commands.append((f"printf '%s' '{chunk}' >> {encoded}", b''))
    commands += [
        (f'base64 -d {encoded} > {part}', b''),
        (f'wc -c < {part}', len(data)),
        (f'sha256sum < {part}', digest.encode()+b'  -\n'),
        (_program_components(directory)+f' && test -f {part} && test ! -L {part} && '
         f'test ! -e {guest} && test ! -L {guest} && chmod 500 {part} && ln -T {part} {guest} && rm {part}', b''),
    ]
    return commands


def _program_run_command(data, digest, guest, argv):
    directory = _program_path(guest)
    return (_program_components(directory)+f' && test -f {guest} && test ! -L {guest} && test -x {guest} && '
            f'test "$(wc -c < {guest})" -eq {len(data)} && '
            f'test "$(sha256sum < {guest})" = {shlex.quote(digest+"  -")} && '+
            ' '.join(shlex.quote(arg) for arg in (guest, *argv)))


def program_plan(op, data, digest, guest, argv=(), budget=30):
    """Deterministic immutable-input intent; no port discovery or target action."""
    if op not in PROGRAM_OPS:
        raise ValueError('unknown program operation')
    provenance = validate_program_elf(data, digest)
    _program_path(guest)
    if not isinstance(argv, (tuple, list)) or len(argv) > 16 or any(
            not isinstance(arg, str) or len(arg) > 128 or any(not 32 <= ord(ch) <= 126 for ch in arg) for arg in argv):
        raise ValueError('program argv requires <=16 printable ASCII arguments, each <=128 characters')
    if type(budget) not in (int, float) or not 0 < budget <= 60:
        raise ValueError('run budget must be finite within (0,60]')
    if op == 'upload-program' and argv:
        raise ValueError('upload-program does not execute or take argv')
    commands = (_program_upload_commands(data, digest, guest) if op == 'upload-program' else
                [(_program_run_command(data, digest, guest, argv), None)])
    # The longest publish command can consume most of 15 s in paced input and
    # terminal echo on the 12.5 MHz board. Leave a bounded reply window too.
    seconds = 30 if op == 'upload-program' else budget
    # Includes worst tag/nonce suffix and LF (actual tag bounded by180 commands).
    max_line = max(len(cmd.encode('ascii'))+48 for cmd, _ in commands)
    if len(commands) > 180 or max_line > 1024 or max_line*CHAR_DELAY+0.5 >= seconds:
        raise ValueError('program plan exceeds command count/line/paced-time limits')
    result = dict(provenance, op=op, guest=guest, argv=list(argv),
                  commands=len(commands), command_seconds=seconds,
                  whole_seconds=2700 if op == 'upload-program' else budget,
                  max_line_bytes=max_line, publication='atomic no-replace hard link')
    result['confirmation'] = hashlib.sha256(json.dumps(result, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return result


def read_program_plan(op, arguments, budget=30):
    """CLI/TUI bounded source read; source identity retained outside plan digest."""
    if len(arguments) < 3:
        raise ValueError(op+' ELF APPROVED_SHA256 /tmp/NAME/FILE [ARG ...]')
    source, digest, guest, *argv = arguments
    with Path(source).open('rb') as stream:
        data = stream.read(32769)
    plan = program_plan(op, data, digest, guest, argv, budget)
    return data, dict(plan, source=str(Path(source).absolute()))


def expected_echo(prompt: bytes, line: str, columns: int = TERM_COLUMNS) -> bytes:
    """Bytes the BusyBox line editor echoes for `line` after `prompt`: CR CR LF each time the cursor
    reaches `columns` (prompt counted). Enter adds CR LF only if not already at column zero."""
    out = bytearray()
    col = len(prompt)
    for ch in line.encode():
        out.append(ch)
        col += 1
        if col == columns:
            out += b'\r\r\n'
            col = 0
    # BusyBox 1.37.0 libbb/lineedit.c goto_new_line(): the final glyph's
    # wrap already moved to a new line when cmdedit_x == 0. Do not consume
    # the command's leading status newline as an extra echo newline.
    return bytes(out) + (b'\r\n' if not line or col != 0 else b'')


def normalize(raw: bytes) -> bytes:
    raw = SGR.sub(b'', raw)
    raw = re.sub(rb'\r{1,2}\n', b'\n', raw)
    if any(b not in (9, 10) and not 32 <= b <= 126 for b in raw):
        raise ConsoleError('unsupported control/non-ASCII bytes in reply (retained in raw log)')
    return raw


def decode_text_words(body: bytes):
    """Exact 600-word framing -> 2400 little-endian glyph codes -> 30x80 preview rows."""
    if not body.startswith(TEXT_BEGIN) or not body.endswith(TEXT_END):
        raise ConsoleError('text framing mismatch')
    lines = body[len(TEXT_BEGIN):-len(TEXT_END)].split(b'\n')
    if lines and lines[-1] == b'':
        lines = lines[:-1]
    if len(lines) != TEXT_WORDS or any(not WORD_LINE.match(l) for l in lines):
        raise ConsoleError(f'text body: expected {TEXT_WORDS} lines matching 0x[0-9A-F]{{8}}, got {len(lines)}')
    grid = b''.join(int(l[2:], 16).to_bytes(4, 'little') for l in lines)
    return grid, rows_escaped(grid), rows_grid(grid)


def rows_escaped(grid: bytes):
    """Diagnostic rows: printable ASCII kept, every other glyph code as a four-character \\xNN escape
    (rows are therefore longer than 80 characters; exact codes preserved)."""
    return [''.join(chr(c) if 32 <= c <= 126 else f'\\x{c:02x}' for c in grid[r * COLS:(r + 1) * COLS]) for r in range(ROWS)]


def rows_grid(grid: bytes, replacement: str = '·'):
    """Display rows: exactly 80 visible characters per row, one replacement character per non-printable
    cell (glyph codes are not rendered: no font/pixel accuracy claim)."""
    return [''.join(chr(c) if 32 <= c <= 126 else replacement for c in grid[r * COLS:(r + 1) * COLS]) for r in range(ROWS)]


def decode_word_file(body: bytes):
    """Retrieved target file (one 0x%08X per line written earlier by a devmem loop). Exactly 600 lines
    are required; a partial file is rejected, never padded."""
    lines = body.split(b'\n')
    if lines and lines[-1] == b'':
        lines = lines[:-1]
    if len(lines) != TEXT_WORDS:
        raise ConsoleError(f'word file has {len(lines)} lines, expected {TEXT_WORDS}: partial/foreign file rejected')
    return decode_text_words(TEXT_BEGIN + b'\n'.join(lines) + b'\n' + TEXT_END)


@dataclass(frozen=True)
class ApprovedRunInput:
    """Internal confirmed Build Run request; never constructed by raw /key parsing."""
    payload: bytes
    path: str
    sha256: str


@dataclass
class Status:
    connection: str = 'disconnected'     # disconnected | connected | closing | close-unknown | closed
    mode: str = 'unknown'                # unknown | linux | loader | monitor (bring-up monitor answered its report)
    health: str = 'ok'                   # ok | busy | faulted (sticky)
    port: str | None = None
    baud: int = 2000000
    identity: dict = field(default_factory=lambda: {'kind': 'none', 'note': 'no live hardware identity query exists'})
    fault: str | None = None

    def as_dict(self):
        return dict(vars(self))


class Session:
    """Single owner; concurrent/reentrant operations refused, cancellation is thread-safe."""

    def __init__(self, transport, *, rx, tx, events, clock=time.monotonic, sleep=time.sleep, prompt: bytes = b'# ', nonce: str = 'a5c0de00', passive_only=False, guest_directory=None):
        if not re.fullmatch('[0-9a-f]{8}', nonce):
            raise ValueError('nonce must be eight lowercase hex characters')
        if not prompt or len(prompt) >= TERM_COLUMNS or any(b < 32 or b > 126 for b in prompt):
            raise ValueError('prompt must be 1..79 printable ASCII bytes')
        self._lock = threading.RLock()
        self._cancel = threading.Event()
        self._event_lock = threading.Lock()  # UI-thread timing records share the one ordered sink
        self.t, self.rx, self.tx, self.ev = transport, rx, tx, events
        self.clock, self.sleep = clock, sleep
        self.prompt, self.nonce = prompt, nonce
        self.status = Status(connection='connected', port=getattr(transport, 'port', None), baud=getattr(transport, 'baudrate', 2000000))
        self._busy = False
        self._bridge_presence = None
        self._mailbox_proof = None      # (Files version, guest identity) of the last checked mailbox close
        self._guest_generation = 0      # advanced by every operation that may replace the running guest
        self._foreground_run = None
        self._run_output = False        # a confirmed Run was typed; drain its output before the next shell line
        self.guest_operations = 0       # admitted non-passive operations; an unchanged count proves no guest I/O since
        self.bridge_shell_safe = False
        self._close_error = None
        self._pending = b''             # bytes already logged to rx but not yet consumed by an operation
        self._boot_transcript = bytearray()  # post-release boot bytes kept for boot-pending Sync
        from src.nand2linux.tools.n2l_guest_guard import GuestQuarantine
        self.guest_guard=GuestQuarantine(guest_directory or ownership_directory(),self.status.port)
        self.passive_only=passive_only
        if self.guest_guard.exists():
            self.status.health='quarantined'
            self.status.fault='guest state unresolved; passive listen only'
        elif passive_only:
            self.status.health='passive'
            self.status.fault='passive-only session; writes disabled'
        if getattr(transport, 'native_identity', None):
            self.event('native-owner', identity=transport.native_identity,
                       backend=getattr(transport, 'backend', None), com_queues=getattr(transport, 'com_queues', None))

    # ---- logging -----------------------------------------------------------------------------
    def event(self, kind, **data):
        # `at` lets a caller stamp the time it observed under its own lock; default is now.
        at = data.pop('at', None)
        with self._event_lock:
            self.ev.write((json.dumps(dict(t=self.clock() if at is None else at, kind=kind, **data)) + '\n').encode()); self.ev.flush()

    def _retain(self, data: bytes, kind: str = 'rx'):
        if data:
            offset = self.rx.tell(); self.rx.write(data); self.rx.flush()
            self.event(kind, offset=offset, bytes=len(data))

    def fault(self, reason: str):
        self.status.health = 'faulted'
        self.status.fault = self.status.fault or reason
        self.event('fault', reason=reason)
        raise ConsoleError(reason)

    # ---- guarded I/O -----------------------------------------------------------------------------
    def _guest_write_guard(self):
        if self.passive_only:
            raise ConsoleError('passive-only session; writes disabled')
        try:self.guest_guard.check()
        except (OSError,ValueError,RuntimeError) as exc:raise ConsoleError(str(exc)) from exc

    def _guest_begin(self, operation, **facts):
        self._guest_write_guard()
        evidence={name:str(getattr(stream,'name','')) for name,stream in
                  (('rx',self.rx),('tx',self.tx),('events',self.ev))}
        self.guest_guard.begin(operation=operation,nonce=self.nonce,prompt_hex=self.prompt.hex(),
                               native_identity=getattr(self.t,'native_identity',None),
                               native_token=getattr(self.t,'token',None),evidence=evidence,**facts)
        self.event('guest-quarantine-created',operation=operation,
                   record=str(self.guest_guard.path))

    def _guest_complete(self, proof):
        self.event('guest-handoff-proven',proof=proof,record=str(self.guest_guard.path))
        self.guest_guard.complete()

    def _guard(self, *, passive=False):
        if self.status.connection != 'connected':
            raise ConsoleError('not connected')
        if self.status.health == 'faulted':
            raise ConsoleError('session faulted: ' + str(self.status.fault) + '; disconnect and start a new session')
        if self._cancel.is_set():
            self.fault("cancelled; disconnect and establish target state before reconnecting")
        if self._busy:
            raise Busy('another operation owns the wire')
        if not passive:self._guest_write_guard()

    def _operation(self, fn, *, passive=False, admission=None, preserve_foreground=False, invalidate_bridge=False):
        """Run one wire-touching operation: busy while running; any exception after the wire may have
        been touched latches faulted (sticky), including transport OSError."""
        if not self._lock.acquire(blocking=False):
            raise Busy('another operation owns the wire')
        try:
            self._guard(passive=passive)
            # Admission is read-only and under the same ownership lock as wire work.
            # Its refusal says nothing about device uncertainty.
            if admission is not None:
                admission()
            if not passive and not preserve_foreground:
                self._foreground_run = None
            if invalidate_bridge:
                self._bridge_presence = None
                self._guest_generation += 1
        except BaseException:
            self._lock.release()
            raise
        self._busy = True
        self.status.health = 'busy'
        if not passive:
            self.guest_operations += 1
        try:
            result = fn()
            self._check_stop()
            return result
        except OutputPending:
            raise
        except ConsoleError as exc:
            if self.status.health != 'faulted':
                self.status.health = 'faulted'
                self.status.fault = str(exc)
                self.event('fault', reason=self.status.fault)
            raise
        except Exception as exc:              # transport/driver exceptions: state uncertain
            self.status.health = 'faulted'
            self.status.fault = self.status.fault or f'transport exception: {exc!r}'
            self.event('fault', reason=self.status.fault)
            raise ConsoleError(self.status.fault) from exc
        except BaseException:
            self.status.health = 'faulted'
            self.status.fault = self.status.fault or 'operation interrupted; target state unknown'
            raise
        finally:
            self._busy = False
            if self.status.health == 'busy':
                self.status.health = ('quarantined' if self.guest_guard.exists() and self.guest_guard.owned is None
                                      else 'passive' if self.passive_only else 'ok')
            self._lock.release()

    def cancel(self):
        """Thread-safe stop request; never sends a guest Ctrl-C or resets the target."""
        self._cancel.set()
        self.status.health = 'faulted'
        self.status.fault = self.status.fault or 'cancelled; target state unknown'

    def _check_stop(self):
        if self._cancel.is_set() or self.status.connection != 'connected':
            self.fault('cancelled/closed; target state unknown; no further I/O')

    def _write(self, data: bytes, deadline: float, *, paced=True):
        self._guest_write_guard()
        for i in range(len(data)):
            self._check_stop()
            if self.clock() >= deadline:
                self.fault('deadline before write; no further writes')
            n = self.t.write(data[i:i + 1])
            if n == 1:
                self.tx.write(data[i:i + 1]); self.tx.flush()
            if self.clock() > deadline:
                self.fault('write returned after deadline; target state uncertain')
            if n != 1:
                self.fault('short serial write; target state uncertain')
            self._check_stop()
            if paced:
                self.sleep(CHAR_DELAY)
        self.event('write', bytes=len(data))

    def _read_chunk(self, deadline: float, size: int = 256) -> bytes:
        """One nonblocking driver read, retained immediately; late return faults with the bytes kept."""
        self._check_stop()
        if type(size) is not int or not 1 <= size <= 256:
            raise ValueError('native read size must be 1..256')
        chunk = self.t.read(size)
        if not isinstance(chunk, bytes):
            self.fault('non-byte transport response')
        if len(chunk) > size:
            self.fault('native read exceeded requested size; target state unknown')
        self._retain(chunk)
        self._check_stop()
        if self.clock() > deadline:
            self.fault(f'read returned after deadline; {len(chunk)} late bytes retained; target state unknown')
        return chunk

    def _read_until(self, terminator: bytes, deadline: float, cap: int = 1 << 20) -> bytes:
        buf = bytearray(self._pending); self._pending = b''
        while terminator not in buf:
            if self.clock() >= deadline:
                self._pending = bytes(buf)
                self.fault(f'deadline waiting for {terminator!r}; {len(buf)} bytes retained; target state unknown')
            chunk = self._read_chunk(deadline)
            if chunk:
                buf += chunk
            else:
                self.sleep(0.001)
            if len(buf) > cap:
                self._pending = bytes(buf)
                self.fault('reply exceeds cap; retained')
        end = buf.index(terminator) + len(terminator)
        self._pending = bytes(buf[end:])          # residual: already in the raw log, not consumed
        if self._pending:
            self.event('residual', bytes=len(self._pending))
        return bytes(buf[:end])

    def _boot_observe(self, end: float | None = None) -> bool:
        """Passively extend the retained boot transcript until a line-start prompt followed by
        BOOT_QUIET_SECONDS without output, or `end` (default BOOT_PROMPT_SECONDS from now).
        Sends nothing. The driver RX queue is finite, so boot output must be read as it
        arrives rather than when Sync starts."""
        if end is None:
            end = self.clock() + BOOT_PROMPT_SECONDS
        boot = self._boot_transcript
        boot += self._pending; self._pending = b''
        quiet_end = None
        while True:
            now = self.clock()
            if quiet_end is None and b'\n' + self.prompt in boot:
                quiet_end = now + BOOT_QUIET_SECONDS
            if quiet_end is not None and now >= quiet_end:
                return True
            if now >= end:
                return False
            chunk = self._read_chunk(now + PASSIVE_POLL_SECONDS)
            if chunk:
                boot += chunk
                if len(boot) > BOOT_TRANSCRIPT_BYTES:
                    self.fault('post-DMA boot transcript exceeds cap')
                if quiet_end is not None:
                    quiet_end = self.clock() + BOOT_QUIET_SECONDS
            else:
                self.sleep(0.001)

    @property
    def run_output_pending(self):
        return self._run_output

    def _drain_run_output(self):
        """After a confirmed Run, passively consume its output until RUN_OUTPUT_QUIET_SECONDS
        of silence, within RUN_OUTPUT_DRAIN_SECONDS. Sends nothing. Output still arriving
        at the bound raises OutputPending before any byte is typed; the next command drains again."""
        if not self._run_output:
            return
        start = self.clock()
        end = start + RUN_OUTPUT_DRAIN_SECONDS
        drained = len(self._pending); self._pending = b''
        quiet_end = start + RUN_OUTPUT_QUIET_SECONDS
        while True:
            now = self.clock()
            if now >= quiet_end:
                break
            if now >= end or drained > RUN_OUTPUT_BYTES:
                self.event('run-output-drain', bytes=drained, elapsed_seconds=now-start, quiet=False)
                raise OutputPending(f'program output still arriving after {RUN_OUTPUT_DRAIN_SECONDS:g} s '
                                    f'({drained} bytes drained); nothing typed. Let the program finish, then retry')
            chunk = self._read_chunk(now + PASSIVE_POLL_SECONDS)
            if chunk:
                drained += len(chunk)
                quiet_end = self.clock() + RUN_OUTPUT_QUIET_SECONDS
            else:
                self.sleep(0.001)
        self._run_output = False
        self.event('run-output-drain', bytes=drained, elapsed_seconds=self.clock()-start, quiet=True)

    # ---- operations -----------------------------------------------------------------------------
    def warm_reset(self, arguments, *, confirmation):
        from . import n2l_console_reset
        return n2l_console_reset.execute(self, arguments, confirmation=confirmation)

    def loader(self, prepared, operation, baud, *, confirmation, loader_ready=False, publish=None):
        from . import n2l_console_loader
        return n2l_console_loader.execute(self, prepared, operation, baud,
                                         confirmation=confirmation, loader_ready=loader_ready, publish=publish)

    def dma_load(self, prepared, plan, *, confirmation, loader_ready=False, observe_boot=True):
        from . import n2l_console_dma
        return n2l_console_dma.execute(self, prepared, plan, confirmation=confirmation,
                                       loader_ready=loader_ready, observe_boot=observe_boot)

    def qualify_uart(self, helper: str, sha256: str, mode: str, count: int, seed: int):
        from . import n2l_uart_qual
        return n2l_uart_qual.execute(self, helper, sha256, mode, count, seed)

    def listen(self, seconds: float = BUDGETS['listen']) -> bytes:
        """Passive observation window; an in-flight poll has its own bounded completion.
        Retain its bytes even across the window boundary; never infer mode or retry."""
        if not 0 < seconds <= 60:
            raise ValueError('listen seconds must be within (0, 60]')

        def op():
            start = self.clock()
            end = start + seconds
            got = bytearray(self._pending); self._pending = b''
            while True:
                now = self.clock()
                if now >= end:
                    break
                chunk = self._read_chunk(now + PASSIVE_POLL_SECONDS)
                if chunk:
                    got += chunk
                if self.clock() >= end:
                    break
                if not chunk:
                    self.sleep(0.001)
            self.event('listen', bytes=len(got), window_seconds=seconds,
                       elapsed_seconds=self.clock()-start, poll_seconds=PASSIVE_POLL_SECONDS)
            return bytes(got)
        return self._operation(op,passive=True)

    def sync_linux(self, budget: float = BUDGETS['probe']) -> dict:
        """Explicit Linux prompt synchronization: one nonce-tagged ':' line; exact echo, status 0,
        configured prompt, all within `budget`. After DMA, first wait passively
        for the boot prompt within the bounded boot window. Success sets mode linux;
        anything else faults."""
        if not 0 < budget <= 60:
            raise ValueError('sync budget must be within (0, 60] s')
        def op():
            if self.status.mode.startswith('loader'):
                raise WrongMode('Linux sync forbidden while loader owns the UART')
            if self.status.mode == 'monitor':
                raise WrongMode('Linux sync forbidden: the bring-up monitor owns the UART and the boot ROM is gone; '
                                'reset or reprogram, then load Linux')
            if self.status.mode == 'boot-pending':
                # DMA has already drained its release frame and given UART to
                # the CPU. Resume from the transcript retained since release and
                # observe a complete Linux prompt plus quiet before sending the
                # first shell byte; a missing prompt leaves the session faulted.
                end = self.clock() + BOOT_PROMPT_SECONDS
                if not self._boot_observe(end):
                    self.fault(f'post-DMA boot prompt and quiet not observed; '
                               f'{len(self._boot_transcript)} boot bytes retained')
                boot = self._boot_transcript
                self._boot_transcript = bytearray()
                self._run_output = False
                remaining = min(5, end - self.clock())
                if remaining <= 0 or self._command(':', 'sync', remaining, echo_credit=True) != b'':
                    self.fault('post-DMA strict Linux synchronization failed')
                self.status.mode = 'linux'
                self.event('mode', mode='linux', proof='post-DMA prompt and exact sync',
                           boot_bytes=len(boot))
                return {'mode': 'linux', 'prompt': self.prompt.decode(), 'boot_bytes': len(boot)}
            self._drain_run_output()
            if self._pending:
                self.fault(f'{len(self._pending)} unconsumed bytes before sync (retained); listen first or resolve state')
            if self._command(':', 'sync', budget, echo_credit=True) != b'':
                self.fault('sync body not empty')
            self.status.mode = 'linux'
            self.event('mode', mode='linux')
            return {'mode': 'linux', 'prompt': self.prompt.decode()}
        return self._operation(op)

    def exec(self, cmd: str, budget: float = BUDGETS['exec'], *, echo_credit: bool = False) -> bytes:
        if not cmd.strip() or any(not 32 <= ord(ch) <= 126 for ch in cmd) or len(cmd) > 2048:
            raise ValueError('single non-empty printable ASCII shell line, at most 2048 characters required')
        if not 0 < budget <= 60:
            raise ValueError('exec budget must be within (0, 60] s')
        self._guard()
        if self.status.mode != 'linux':
            raise WrongMode(f'exec requires verified linux mode (mode is {self.status.mode}); run sync first')

        def op():
            if self.status.mode != 'linux':
                raise WrongMode('exec requires verified linux mode at operation ownership')
            self._drain_run_output()
            if self._pending:
                self.fault(f'{len(self._pending)} unconsumed bytes before exec (retained)')
            return self._command(cmd, 'x', budget, echo_credit=echo_credit)
        return self._operation(op)

    def input(self, data: bytes, budget: float | None = None, *, approved_run: ApprovedRunInput | None = None) -> int:
        """Raw keystrokes to the Linux console. No reply parsing; listen afterwards."""
        if budget is None:
            # _write deliberately paces every byte. A fixed five seconds can
            # never admit a checked line longer than 250 bytes at that rate.
            # Approved Run is a bounded plain invocation after checked prep.
            # Native one-byte RPCs add overhead beyond pacing (observed ~6 ms).
            # Reserve 10 ms per byte, retaining the deadline and no-retry rule.
            allowance = 0.010 if approved_run is not None else 0.0
            budget = max(BUDGETS['input'], len(data) * (CHAR_DELAY + allowance) + 3.0)
        if not 0 < budget <= 60 or not 0 < len(data) <= 2048:
            raise ValueError('input needs 1..2048 bytes and budget within (0, 60]')
        if approved_run is not None and (not isinstance(approved_run, ApprovedRunInput) or approved_run.payload != data):
            raise ValueError('approved Run must match the exact input payload')
        self._guard()
        if self.status.mode != 'linux':
            raise WrongMode('input requires verified linux mode')
        def op():
            if self.status.mode != 'linux':
                raise WrongMode('input requires verified linux mode at operation ownership')
            deadline = self.clock() + budget
            line = bytes(data).removesuffix(b'\n')
            if approved_run is not None and self._windowed_typing() and line:
                # The checked prompt is fresh; type the command line with echo
                # credit and send Enter only after every byte was echoed.
                if self._pending or self._read_chunk(deadline):
                    self.fault('unconsumed bytes before Run input (retained); no input sent')
                self._type_echoed(line, deadline)
                self._write(bytes(data)[len(line):], deadline)
            else:
                self._write(bytes(data), deadline)
            self.status.mode = 'unknown'  # raw input can leave a partial line or foreground program
            if approved_run is not None:
                self._run_output = True
            if approved_run is not None and self._bridge_presence == self._bridge_provenance():
                self._foreground_run = (approved_run, self._bridge_presence)
                self.event('foreground-run-delivered', bytes=len(data), sha256=hashlib.sha256(data).hexdigest(),
                           path=approved_run.path, artifact_sha256=approved_run.sha256)
            return len(data)
        return self._operation(op)

    def retrieve_text_file(self, path: str = '/tmp/vgatext2-85ca002a/w.txt', budget: float = BUDGETS['retrieve']) -> dict:
        """Bounded read-only retrieval of a word file written earlier on the target (e.g. by the
        text002 loop). Provenance is 'collected earlier on target; retrieved now', never 'live'."""
        parts = path.split('/')
        if not re.fullmatch(r'/tmp/[A-Za-z0-9._/-]+', path) or any(p in ('', '.', '..') for p in parts[2:]):
            raise ValueError('only plain /tmp paths without traversal components are retrievable')
        # Host-side path check only; a symlink on the target could still point elsewhere. This is a
        # read-only convenience contract, not a security sandbox.
        body = self.exec(f'cat {path}', budget)
        grid, escaped, display = decode_word_file(body)
        return {'provenance': 'target file written by an earlier operation; retrieved read-only now (not a live read)',
                'path': path, 'sha256': hashlib.sha256(grid).hexdigest(), 'grid_hex': grid.hex(),
                'rows_escaped': escaped, 'rows_grid': display}

    def readtext(self, helper: str, budget: float = BUDGETS['readtext'], *, text_output: str = 'stdout') -> dict:
        """Execute an explicitly deployed read-only helper; never builds or uploads it."""
        validate_text_output(text_output)
        if not re.fullmatch(r'/tmp/[A-Za-z0-9_-]+/vga_text_read', helper):
            raise ValueError('helper must be /tmp/NAME/vga_text_read (no traversal or shell syntax)')
        cmd = helper
        if text_output == 'uart-ttyS0':
            # Only helper stdout bypasses script's PTY->tty1 mirror. The shell
            # echo, stderr, status and prompt retain their ordinary route.
            # Two paths may reorder: retain exact parsing/faults, never retry.
            cmd = 'test -c /dev/ttyS0 && test -w /dev/ttyS0 && ' + helper + ' > /dev/ttyS0'
        body = self.exec(cmd, budget)
        grid, escaped, display = decode_text_words(body)
        provenance = 'live text-memory sample via ' + helper + ' (sequential reads, not atomic)'
        if text_output == 'uart-ttyS0':
            provenance += '; frame via ttyS0, command echo/status still mirrored'
        return {'provenance': provenance,
                'path': helper, 'text_output': text_output,
                'sha256': hashlib.sha256(grid).hexdigest(), 'grid_hex': grid.hex(),
                'rows_escaped': escaped, 'rows_grid': display}

    def upload_helper(self, data: bytes, expected_sha256: str) -> dict:
        """Deploy only an approved VGA helper; one owner for all checked commands.
        No execution, retries, resume, target cleanup or arbitrary destination."""
        provenance = validate_helper_elf(data, expected_sha256)
        self._guard()
        if self.status.mode != 'linux':
            raise WrongMode('helper upload requires verified linux mode')
        directory = f'/tmp/n2l87-{self.nonce}'
        part, encoded = directory+'/helper.part', directory+'/helper.b64'
        destination = directory+'/vga_text_read'

        def op():
            if self.status.mode != 'linux':
                raise WrongMode('helper upload requires verified linux mode at operation ownership')
            end = self.clock() + 2700
            commands = 0
            self.event('upload-start', **provenance, path=destination)

            def checked(cmd):
                nonlocal commands
                self._check_stop()
                remaining = end-self.clock()
                if commands >= 180 or remaining <= 0:
                    self.fault('helper upload command/time ceiling reached')
                commands += 1
                body = self._command(cmd, f'u{commands}', min(15, remaining))
                self._check_stop()
                return body

            def empty(cmd):
                if checked(cmd) != b'':
                    self.fault('unexpected helper upload command output')

            def size_matches(body, size):
                if not re.fullmatch(rb'\s*[0-9]+\s*', body) or int(body) != size:
                    self.fault('helper byte count mismatch')

            def hash_matches(body, digest):
                if body != digest.encode()+b'  -\n':
                    self.fault('helper SHA256 mismatch')

            if checked("printf 'TjJM' | base64 -d") != b'N2L':
                self.fault('base64 decode capability mismatch')
            size_matches(checked("printf 'N2L' | wc -c"), 3)
            hash_matches(checked("printf 'N2L' | sha256sum"), hashlib.sha256(b'N2L').hexdigest())
            empty(f'mkdir -m 700 {directory} && : > {encoded}')
            for offset in range(0, len(data), 192):
                chunk = base64.b64encode(data[offset:offset+192]).decode('ascii')
                empty(f"printf '%s' '{chunk}' >> {encoded}")
            empty(f'base64 -d {encoded} > {part}')
            size_matches(checked(f'wc -c < {part}'), len(data))
            hash_matches(checked(f'sha256sum < {part}'), provenance['sha256'])
            empty(f'chmod 500 {part} && mv {part} {destination}')
            result = dict(provenance, path=destination, commands=commands,
                          provenance='host-approved ELF transferred and guest length/SHA256 verified; not executed')
            self.event('upload-complete', **result)
            return result
        return self._operation(op)

    def upload_program(self, data, digest, guest, *, confirmation):
        return self._program('upload-program', data, digest, guest, (), 30, confirmation)

    def upload_workbench(self, data, digest, guest, *, confirmation):
        return self._program('upload-program', data, digest, guest, (), 30, confirmation,
                             workbench=True)

    def run_program(self, data, digest, guest, argv=(), *, confirmation, budget=30):
        return self._program('run-program', data, digest, guest, argv, budget, confirmation)

    def _program(self, operation, data, digest, guest, argv, budget, confirmation, *, workbench=False):
        if workbench:
            from .n2l_workbench_session import bootstrap_plan
            plan = bootstrap_plan(sys.modules[__name__], operation, data, digest, guest)
        else:
            plan = program_plan(operation, data, digest, guest, argv, budget)
        if confirmation != plan['confirmation']:
            raise ValueError('exact program plan confirmation required')
        # Copy argv now: caller mutation cannot change the confirmed command.
        argv = tuple(plan['argv'])
        sequence = (_program_upload_commands(data, digest, guest) if operation == 'upload-program' else
                    [(_program_run_command(data, digest, guest, argv), None)])

        def op():
            if self.status.mode != 'linux':
                raise WrongMode('program operation requires verified linux mode at operation ownership')
            self.event('program-start', plan=plan)
            end = self.clock()+plan['whole_seconds']
            if workbench and operation == 'upload-program':
                from .n2l_bootstrap_receiver import run
                result=run(self,sys.modules[__name__],data,digest,guest,plan,end)
                self.event('program-complete',result=result)
                return result
            body = b''
            for index, (command, expected) in enumerate(sequence, 1):
                self._check_stop()
                remaining = end-self.clock()
                if remaining <= 0:
                    self.fault('program whole deadline reached')
                if workbench:
                    body = self._command(command, f'p{index}', min(plan['command_seconds'], remaining),
                                         echo_credit=True)
                else:
                    body = self._command(command, f'p{index}', min(plan['command_seconds'], remaining))
                self._check_stop()
                if self.clock() >= end:
                    self.fault('program whole deadline reached')
                if isinstance(expected, int):
                    if not re.fullmatch(rb'\s*[0-9]+\s*', body) or int(body) != expected:
                        self.fault('program byte count mismatch')
                elif expected is not None and body != expected:
                    self.fault('program capability/output/SHA256 mismatch')
            result = dict(plan, body=body.decode('ascii') if operation == 'run-program' else '',
                          provenance='guest byte identity checked; '+
                          ('explicit run returned exact status/prompt' if operation == 'run-program' else
                           'published without replacement; not executed'))
            self.event('program-complete', result=result)
            return result
        return self._operation(op)

    def disconnect(self):
        self._cancel.set()
        with self._lock:  # current operation observes cancellation before another byte
            if self._close_error is not None:
                raise ConsoleError(self._close_error)
            if self.status.connection == 'closed':
                return
            self.status.connection = 'closing'
            try:
                self.t.close()
                self.status.connection = 'closed'
            except BaseException as exc:
                self.status.connection = 'close-unknown'
                self.status.health = 'faulted'
                self._close_error = f'close failed; serial ownership unresolved: {exc}'
                self.status.fault = (self.status.fault + '; ' if self.status.fault else '') + self._close_error
                if isinstance(exc, Exception):
                    raise ConsoleError(self._close_error) from exc
                raise
            finally:
                self.event('close', outcome=self.status.connection)

    def live(self, data, digest, guest, *, confirmation, controls, publish, console_input='legacy'):
        from src.nand2linux.tools.n2l_live_session import run
        return run(self, data, digest, guest, confirmation, controls, publish, console_input=console_input)

    def workbench(self, data, digest, guest, *, confirmation, controls, publish, console_input='legacy'):
        from src.nand2linux.tools.n2l_workbench_session import run
        return run(self, data, digest, guest, confirmation, controls, publish, console_input=console_input)

    # ---- UART host bridge: nothing on the guest, packets on the same wire -------------
    def _bridge_provenance(self):
        """Local Session evidence, never transferred to another serial/native owner."""
        return (id(self), id(self.t), self.status.port, self.t.baudrate,
                self.prompt, self.nonce, json.dumps(self.status.identity, sort_keys=True),
                getattr(self.t, 'token', None),
                json.dumps(getattr(self.t, 'native_identity', None), sort_keys=True))

    def _guest_identity(self):
        """This Session, its transport and the guest generation, as named fields.

        Unlike _bridge_provenance it leaves out `t.token`: the Windows adapter's
        ownership token is already inside native_identity, and a bridge claim or
        release (which the bridge fakes record as t.token) does not replace the
        guest. Only guest replacement or another transport ends the identity."""
        return dict(session=id(self), transport=id(self.t), port=self.status.port, baud=self.t.baudrate,
                    prompt=self.prompt, nonce=self.nonce,
                    identity=json.dumps(self.status.identity, sort_keys=True),
                    native=json.dumps(getattr(self.t, 'native_identity', None), sort_keys=True),
                    generation=self._guest_generation)

    def record_mailbox_version(self, version):
        """Bind a checked mailbox close's negotiated Files version to the running guest."""
        self._mailbox_proof = (version, self._guest_identity())

    def mailbox_version(self):
        """The Files version this Session last proved on the running guest, or None.

        DMA load, reset and loader operations advance the guest generation, and a
        reconnect is another Session, so either ends the proof."""
        proof = self._mailbox_proof
        return proof[0] if proof is not None and proof[1] == self._guest_identity() else None

    def foreground_bridge_ready(self):
        receipt = self._foreground_run
        if receipt is None:
            return False
        _, provenance = receipt
        if provenance != self._bridge_presence or provenance != self._bridge_provenance():
            self._foreground_run = None  # invalidation is permanent, not a temporary UI gate
            return False
        return True

    def can_bridge(self):
        return (self.status.connection == 'connected' and self.status.health == 'ok'
                and not self.passive_only and self.t.baudrate in (115200, 500000, 2000000)
                and self.status.baud == self.t.baudrate
                and (self.status.mode == 'linux' or
                     (self.status.mode == 'unknown' and self.foreground_bridge_ready())))

    def bridge_probe(self):
        """One PING without a claim; the Response, or None when this bitstream has no bridge."""
        from src.nand2linux.tools.n2l_bridge_session import probe
        return probe(self)

    def bridge(self, *, controls, publish):
        """Bridge mode: claim the token, mirror VGA text and inject keys until controls.exit; release."""
        from src.nand2linux.tools.n2l_bridge_session import run
        return run(self, controls, publish)

    # ---- strict shell command ------------------------------------------------------------------
    def _windowed_typing(self):
        """At 2 Mbaud every shell line is typed in echo-credit windows; slower bauds keep pacing."""
        return getattr(self.t, 'baudrate', None) == WINDOWED_TYPING_BAUD

    def _type_echoed(self, encoded: bytes, deadline: float) -> int:
        """Type `encoded` (no Enter) after a fresh prompt in windows of at most eight bytes.

        Each window must be exactly echoed before the next is sent, so at most eight
        typed bytes are ever unechoed; FIFO capacity alone is not credit. Echo is
        credit, not completion. Any mismatch, short or late echo faults with no retry.
        Returns the number of echo bytes consumed."""
        column = len(self.prompt)
        consumed = 0
        for offset in range(0, len(encoded), ECHO_CREDIT_BYTES):
            chunk = encoded[offset:offset+ECHO_CREDIT_BYTES]
            expected = bytearray()
            for byte in chunk:
                expected.append(byte)
                column += 1
                if column == TERM_COLUMNS:
                    expected += b'\r\r\n'
                    column = 0
            received = None
            if hasattr(self.t, 'exchange_echo_credit'):
                self._check_stop()
                window_deadline = min(deadline, self.clock()+0.5)
                count, received = self.t.exchange_echo_credit(chunk, bytes(expected), deadline=window_deadline)
                if type(count) is int and 0 < count <= len(chunk):
                    self.tx.write(chunk[:count]); self.tx.flush()
                if type(received) is not bytes or len(received) > 32:
                    self.fault('invalid shell echo-credit response; never retry')
                self._retain(received)
                self._pending = received
                self._check_stop()
                if type(count) is not int or count != len(chunk) or self.clock() >= window_deadline:
                    self.fault('shell echo-credit exchange short/late; never retry')
                if received != bytes(expected):
                    self.fault('shell echo-credit mismatch; no further writes')
                self._pending = b''
            elif hasattr(self.t, 'write_binary'):
                # One already-bounded adapter exchange for the eight-byte
                # credit window, not eight Windows IPC round trips.
                self._check_stop()
                write_deadline = min(deadline, self.clock()+0.5)
                if self.clock() >= write_deadline:
                    self.fault('deadline before shell echo-credit window write')
                writer = getattr(self.t, 'write_echo_credit', self.t.write_binary)
                count = writer(chunk, deadline=write_deadline)
                if type(count) is int and 0 < count <= len(chunk):
                    self.tx.write(chunk[:count]); self.tx.flush()
                if type(count) is not int or count != len(chunk) or self.clock() >= write_deadline:
                    self.fault('shell echo-credit window write short/late; never retry')
                self._check_stop()
            else:
                self._write(chunk, deadline, paced=False)
            if received is None:
                received = self._read_echo(bytes(expected), deadline)
            if received != bytes(expected) or self._pending:
                self.fault('shell echo-credit mismatch; no further writes')
            consumed += len(expected)
        return consumed

    def _read_echo(self, expected: bytes, deadline: float) -> bytes:
        """Read at most len(expected) bytes, stopping at the first byte that diverges."""
        buf = bytearray(self._pending); self._pending = b''
        while len(buf) < len(expected) and expected.startswith(bytes(buf)):
            if self.clock() >= deadline:
                self._pending = bytes(buf)
                self.fault(f'deadline waiting for shell echo; {len(buf)} bytes retained; target state unknown')
            chunk = self._read_chunk(deadline, len(expected) - len(buf))
            if chunk:
                buf += chunk
            else:
                self.sleep(0.001)
        return bytes(buf)

    def _command(self, cmd: str, tag: str, budget: float, *, echo_credit=False, continuation=None) -> bytes:
        self._guest_write_guard()
        self._drain_run_output()
        deadline = self.clock() + budget
        if self._pending or self._read_chunk(deadline):
            self.fault('unconsumed bytes before command (retained); listen first')
        marker = f'R{self.nonce}_{tag}'.encode()
        line = cmd + "; printf '\\n" + marker.decode() + ":%s\\n' \"$?\""
        self.event('command', line=line)
        echo = expected_echo(self.prompt, line)
        if echo_credit or self._windowed_typing():
            consumed = self._type_echoed(line.encode('ascii'), deadline)
            # Do not execute the command until every typed character was echoed.
            self._write(b'\n', deadline)
            echo = echo[consumed:]
        else:
            self._write(line.encode() + b'\n', deadline)
        if continuation is not None:
            echo,deadline=continuation(echo,deadline)
        # First consume the exact echo: terminal wrapping can put the literal
        # marker text from the command itself at the start of an echo line.
        # A command can also print a line beginning with the prompt (for
        # example, a shell comment beginning "# "). Only after the echo may
        # its nonce status marker and final prompt terminate the reply.
        def read_part(collected: bytes, terminator: bytes) -> bytes:
            remaining = (1 << 20) - len(collected)
            if remaining <= 0:
                self.fault('reply exceeds cap; retained')
            part = self._read_until(terminator, deadline, cap=remaining)
            if len(part) > remaining:
                self.fault('reply exceeds cap; retained')
            return collected + part

        raw = read_part(b'', echo)
        if raw != echo:
            self.fault('echo mismatch against exact 80-column reconstruction; state unknown')
        marker_end = b'\n' + marker + b':'
        raw = read_part(raw, marker_end)
        raw = read_part(raw, b'\n' + self.prompt)
        if self.clock() > deadline:
            self.fault('reply completed after deadline; retained; target state unknown')
        rest = normalize(raw[len(echo):])
        suffix = b'\n' + marker + b':0\n' + self.prompt
        if not rest.endswith(suffix):
            self.fault('status/prompt mismatch (nonzero status or wrong prompt)')
        return rest[:-len(suffix)]


# ---- CLI -----------------------------------------------------------------------------------------
def open_port(port: str, baud=2000000):
    """Only place that imports serial. Closed-port DTR/RTS false, fixed timeouts, then open; a failing
    open closes the constructed object before re-raising."""
    if type(baud) is not int or baud not in (115200, 500000, 2000000):
        raise ValueError("unsupported explicit UART baud")
    import serial

    class DirectSerial(serial.Serial):
        """A directly opened port (native Linux /dev/tty*) with the same transport method
        set as WindowsSerial (DMA, loader, bridge, sequence, duplex, paced/echo-credit and
        console-frame writes), so every console path runs without a WSL adapter. Late or
        short completion, or any driver exception during I/O, latches ``wire_fault``: from
        then on every transport operation refuses (close only) until the port is reopened."""
        wire_fault = False

        def open(self):
            super().open()
            self.wire_fault = False

        def _closed_only(self):
            if self.wire_fault:
                raise ConsoleError('serial short write or uncertain I/O: close only')

        def _on_wire(self, fn):
            """Run wire-touching ``fn``; any exception leaves the target state uncertain."""
            try:
                return fn()
            except BaseException:
                self.wire_fault = True
                raise

        def read(self, size=1):
            self._closed_only()
            return self._on_wire(lambda: super(DirectSerial, self).read(size))

        def write(self, data):
            self._closed_only()
            return self._on_wire(lambda: super(DirectSerial, self).write(data))

        def read_binary(self, count, *, deadline):
            if type(count) is not int or not 1 <= count <= READ_BINARY_MAX:
                raise ValueError(f'binary read requires 1..{READ_BINARY_MAX} bytes')
            return self.read(count)

        def write_dma(self, data, *, deadline):
            if type(data) is not bytes or not 1 <= len(data) <= 8192:
                raise ValueError('DMA piece requires 1..8192 bytes')
            self._closed_only()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ConsoleError('DMA deadline before write')
            saved = self.write_timeout
            try:
                self.write_timeout = remaining
                count = self.write(data)
            except serial.SerialTimeoutException as exc:
                self.wire_fault = True
                raise ConsoleError('DMA write late; close only, state uncertain') from exc
            finally:
                self.write_timeout = saved
            if count != len(data) or time.monotonic() > deadline:
                self.wire_fault = True
                raise ConsoleError('DMA write short or late; close only, state uncertain')
            return count

        def drain_dma(self, *, deadline):
            # Bounded, unlike tcdrain (flush), which can block forever on a stalled
            # driver while the Session lock is held: poll the driver's output queue
            # (TIOCOUTQ) until empty, then allow the last characters to leave the
            # shift register. Unconfirmed completion by the deadline fails closed.
            self._closed_only()
            while True:
                try:
                    queued = self.out_waiting
                except (OSError, serial.SerialException) as exc:
                    self.wire_fault = True
                    raise ConsoleError(f'DMA TX drain uncertain: {exc}') from exc
                if queued == 0:
                    break
                if time.monotonic() >= deadline:
                    self.wire_fault = True
                    raise ConsoleError(f'DMA TX drain late ({queued} bytes queued); state uncertain')
                time.sleep(0.001)
            time.sleep(20 / self.baudrate + 0.001)   # two 10-bit characters plus margin
            if time.monotonic() > deadline:
                self.wire_fault = True
                raise ConsoleError('DMA TX drain late; state uncertain')

        def set_baud(self, baud, *, deadline):
            if type(baud) is not int or baud not in (115200, 500000, 2000000):
                raise ValueError('unsupported loader baud')
            self._closed_only()
            self._on_wire(lambda: setattr(self, 'baudrate', baud))

        # ---- WindowsSerial transport parity: the same operations, bounds and receipts,
        # performed in-process. Each mirrors its native adapter opcode (L, B, P, Q, X, E,
        # F, Y) and keeps the caller's absolute deadline: end = min(deadline, now + cap).
        backend_summary = property(lambda self: f'direct serial port {self.port}')

        def _admit(self, deadline, cap):
            """Absolute end of a new operation, never later than ``deadline``."""
            self._closed_only()
            now = time.monotonic()
            if deadline - now <= 0:
                raise ConsoleError('deadline before serial request')
            return min(deadline, now + cap)

        def _wire_write(self, data, end):
            """Nonblocking driver write of ``data`` by ``end``; returns the bytes accepted,
            a short count on the deadline. Never reconfigures the port or waits on tcdrain."""
            sent = 0
            while sent < len(data):
                remaining = end - time.monotonic()
                if remaining <= 0:
                    break
                try:
                    if not select.select([], [self.fd], [], remaining)[1]:
                        break
                    if time.monotonic() >= end:   # a late wakeup never starts an expired write
                        break
                    sent += os.write(self.fd, data[sent:])
                except BlockingIOError:
                    continue
                except OSError as exc:
                    self.wire_fault = True
                    raise ConsoleError(f'serial write failed: {exc}; state uncertain') from exc
            return sent

        def _paced(self, data, end, gap_after):
            """Native per-byte writes with ``gap_after(byte)`` between bytes (X/E/F/Y)."""
            count = 0
            for byte in data:
                if time.monotonic() >= end:
                    break
                actual = self._wire_write(bytes([byte]), end)
                count += actual
                if actual != 1 or time.monotonic() >= end:
                    break
                if count < len(data):
                    time.sleep(min(gap_after(byte), max(0, end - time.monotonic())))
            if count != len(data) or time.monotonic() >= end:
                self.wire_fault = True
            return count

        def write_loader(self, data, *, deadline):
            if type(data) is not bytes or not 1 <= len(data) <= 128:
                raise ValueError('loader native piece requires1..128 bytes')
            end = self._admit(deadline, 0.5)
            count = self._wire_write(data, end)
            if count != len(data) or time.monotonic() >= end:
                self.wire_fault = True
            return count

        def write_bridge(self, data, *, deadline):
            if type(data) is not bytes or not (len(data) == 16 or 6 <= len(data) <= 258 and len(data) % 4 == 2):
                raise ValueError('bridge write requires16-byte header or aligned CRC payload')
            end = self._admit(deadline, 0.5)
            count = self._wire_write(data, end)
            if count != len(data) or time.monotonic() >= end:
                self.wire_fault = True
                raise ConsoleError('bridge bulk write short or late; close only, state uncertain')
            return count

        def bridge_sequence(self, data, count, *, deadline):
            """The native P sequence (shared code with the Windows adapter): (done, code, raw RX)."""
            if (type(data) is not bytes or not 24 <= len(data) <= BRIDGE_SEQUENCE_BYTES or
                    type(count) is not int or not 1 <= count <= BRIDGE_SEQUENCE_ITEMS):
                raise ValueError('bridge sequence requires 24..4096 bytes and 1..64 items')
            end = self._admit(deadline, BRIDGE_SEQUENCE_BUDGET_MS / 1000)
            code = _bridge_sequence_namespace(self, end)
            items = code['bridge_items'](data)
            if len(items) != count:
                raise ValueError('bridge sequence item count mismatch')
            if time.monotonic() >= end:   # preparation spends the same authority
                raise ConsoleError('deadline before serial request')
            result, done, rx = self._on_wire(lambda: code['bridge_sequence'](items, end))
            if result == SEQUENCE_WRITE:
                self.wire_fault = True
            return done, result, bytes(rx)

        def duplex_uart(self, data, *, deadline):
            """One interleaved TX/RX data burst (native Q): (received, overlap)."""
            if type(data) is not bytes or not 1 <= len(data) <= 32:
                raise ValueError('UART duplex piece requires 1..32 bytes')
            self.last_duplex_receipt = None
            end = self._admit(deadline, 1.5)
            def burst():
                sent, observed, overlap = 0, bytearray(), 0
                while sent < len(data) and time.monotonic() < end:
                    piece = data[sent:sent+4]
                    actual = self._wire_write(piece, end)
                    sent += actual
                    if actual != len(piece):
                        break
                    while len(observed) < sent and time.monotonic() < end:
                        part = self.read(sent - len(observed))
                        observed.extend(part)
                        if sent < len(data):
                            overlap += len(part)
                        if not part:
                            time.sleep(0.0005)
                    if len(observed) != sent:
                        break
                return sent, bytes(observed), overlap
            sent, received, overlap = self._on_wire(burst)
            fault = (int(sent != len(data)) | (int(len(received) != len(data)) << 1) |
                     (int(time.monotonic() >= end) << 3))
            self.last_duplex_receipt = dict(sent=sent, native_fault=fault, overlap=overlap, received=received)
            if fault:
                self.wire_fault = True
                reasons = ','.join(name for bit, name in ((1, 'host-short'), (2, 'guest-short'), (8, 'deadline'))
                                   if fault & bit)
                last = f'0x{received[-1]:02x}' if received else 'none'
                raise ConsoleError('UART duplex short or late; '
                                   f'sent={sent}/{len(data)} native_fault={fault} '
                                   f'reasons={reasons} received={len(received)}/{len(data)} '
                                   f'overlap={overlap} last_byte={last}; close only, state uncertain')
            return received, overlap

        def write_binary(self, data, *, deadline):
            if type(data) is not bytes or not 1 <= len(data) <= 256:
                raise ValueError('binary write requires 1..256 bytes')
            return self._paced(data, self._admit(deadline, 0.5), lambda byte: 0.0005)

        def write_echo_credit(self, data, *, deadline):
            if type(data) is not bytes or not 1 <= len(data) <= 8:
                raise ValueError('echo-credit write requires 1..8 bytes')
            return self._paced(data, self._admit(deadline, 0.5), lambda byte: 0.0005)

        def exchange_echo_credit(self, data, expected, *, deadline):
            """One paced <=8-byte window plus its raw echo; the caller checks it independently."""
            if type(data) is not bytes or not 1 <= len(data) <= 8:
                raise ValueError('echo-credit exchange requires 1..8 bytes')
            if type(expected) is not bytes or not len(data) <= len(expected) <= len(data)+3:
                raise ValueError('invalid expected echo length')
            end = self._admit(deadline, 0.5)
            def window():
                count = self._paced(data, end, lambda byte: 0.0005)
                echoed = bytearray()
                while not self.wire_fault and len(echoed) < len(expected) and time.monotonic() < end:
                    part = self.read(32 - len(echoed))
                    echoed.extend(part)
                    if not expected.startswith(echoed):
                        break
                    if not part:
                        time.sleep(min(0.001, max(0, end - time.monotonic())))
                return count, bytes(echoed)
            count, echoed = self._on_wire(window)
            if echoed != expected or time.monotonic() >= end:
                self.wire_fault = True
            return count, echoed

        def write_console(self, data, *, deadline):
            """One console frame with native A5 spacing (native Y); wire_fault marks short/late."""
            if type(data) is not bytes or not 1 <= len(data) <= 128:
                raise ValueError('console frame requires 1..128 bytes')
            from . import n2l_live_session as live
            wire_seconds = live.FRAME_IO_SECONDS + data.count(b'\xa5') * live.CONSOLE_A5_GAP
            self._closed_only()
            if deadline - time.monotonic() < (wire_seconds + live.FRAME_REPLY_SECONDS -
                                              live.NATIVE_ADMISSION_MARGIN_SECONDS):
                raise ConsoleError('console frame lacks authority for native write and receipt')
            end = self._admit(deadline, wire_seconds)
            return self._paced(data, end, lambda byte: 0.020 if byte == 0xa5 else 0.0005)

    p = DirectSerial(port=None, baudrate=baud, timeout=0, write_timeout=0.1,
                     **({'exclusive': True} if os.name != 'nt' else {}))
    try:
        p.dtr = False; p.rts = False; p.port = port; p.open()
    except Exception:
        try:
            p.close()
        finally:
            raise
    return p


# Native P: one ordered host-bridge packet sequence per adapter exchange. It
# mirrors the host Splitter and per-phase checks, so it stops before sending any
# packet the unbatched host would not have sent. Host rechecks every reply.
BRIDGE_SEQUENCE_BYTES, BRIDGE_SEQUENCE_ITEMS, BRIDGE_SEQUENCE_RX = 4096, 64, 16384
BRIDGE_SEQUENCE_BUDGET_MS, BRIDGE_SEQUENCE_REPLY_S = 1500, 0.1
SEQUENCE_OK, SEQUENCE_STOP, SEQUENCE_REFUSED, SEQUENCE_MISSING, SEQUENCE_WRITE, SEQUENCE_RX = range(6)
_WINDOWS_BRIDGE_SEQUENCE = r"""
BRIDGE_PHASE_S = 1.0
BRIDGE_RX = 16384
def crc16(data):
    crc = 0xffff
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xffff if crc & 0x8000 else (crc << 1) & 0xffff
    return crc
class BridgeSplit:
    def __init__(self):
        self.packet, self.header, self.need, self.escape, self.responses = bytearray(), None, 0, False, []
    def feed(self, data):
        for byte in data:
            try:
                self.byte(byte)
            except ValueError:
                bad = bytes(self.packet); self.packet.clear(); self.header = None
                self.feed(bad[1:])
    def byte(self, byte):
        if self.header is not None:
            self.packet.append(byte)
            if len(self.packet) == self.need:
                body = bytes(self.packet)
                if int.from_bytes(body[-2:], 'big') != crc16(body[:-2]): raise ValueError()
                self.responses.append((self.header, body[:-2])); self.packet.clear(); self.header = None
        elif self.packet:
            self.packet.append(byte)
            if len(self.packet) == 16:
                head = bytes(self.packet)
                if int.from_bytes(head[14:], 'big') != crc16(head[:14]) or head[1] != 1: raise ValueError()
                self.packet.clear()
                if head[2] == 0 and head[13]: self.header, self.need = head, head[13] * 4 + 2
                else: self.responses.append((head, b''))
        elif self.escape: self.escape = False
        elif byte == 0x5a: self.packet.append(byte)
        elif byte == 0xa5: self.escape = True
def bridge_items(payload):
    items, at = [], 0
    while at < len(payload):
        head, check = payload[at:at+16], payload[at+16:at+24]; at += 24
        if (len(check) != 8 or head[0] != 0xa5 or int.from_bytes(head[14:], 'big') != crc16(head[:14])
                or head[2] not in (0, 1, 2, 3) or head[2] in (2, 3) and not 1 <= head[13] <= 64):
            raise ValueError('invalid bridge sequence item')
        body = None
        if head[2] == 3:
            body = payload[at:at+head[13]*4+2]; at += len(body)
            if head[1] != 2 or len(body) != head[13]*4+2 or int.from_bytes(body[-2:], 'big') != crc16(body[:-2]):
                raise ValueError('invalid bridge sequence burst')
        items.append((head, int.from_bytes(check[:4], 'big'), int.from_bytes(check[4:], 'big'), body))
    if not 1 <= len(items) <= 64: raise ValueError('invalid bridge sequence count')
    return items
def bridge_sequence(items, end):
    split, rx = BridgeSplit(), bytearray()
    def send(data, limit):
        bound(limit - time.monotonic())
        count = p.write(data)
        if type(count) is not int or not 0 <= count <= len(data): raise ValueError('invalid bridge sequence write')
        bound(0.1)
        return count == len(data) and time.monotonic() < limit
    def wait(seq, limit):
        while time.monotonic() < limit:
            for i, response in enumerate(split.responses):
                if response[0][3] == seq:
                    del split.responses[:i+1]
                    return response
            split.responses.clear()
            room = min(256, BRIDGE_RX - len(rx))
            if room <= 0: return 5
            part = p.read(room)
            if type(part) is not bytes or len(part) > room: raise ValueError('invalid bridge sequence read')
            rx.extend(part); split.feed(part)
            if not part: time.sleep(0.0005)
        return 3
    for done, (head, mask, expect, body) in enumerate(items):
        op = head[2]
        limit = min(end, time.monotonic() + BRIDGE_PHASE_S)
        if not send(head, limit): return 4, done, rx
        reply = wait(head[3], limit)
        if type(reply) is int: return reply, done, rx
        if op == 3:
            if reply[0][2] != 0x0c or reply[0][4:8] != head[4:8] or reply[0][13] or reply[0][12] != 15: return 2, done, rx
            limit = min(end, time.monotonic() + BRIDGE_PHASE_S)
            if not send(body, limit): return 4, done, rx
            reply = wait(head[3], limit)
            if type(reply) is int: return reply, done, rx
            if reply[0][2] or reply[0][4:8] != head[4:8] or reply[0][13] or reply[0][12] != 15: return 2, done, rx
        elif (reply[0][2] or reply[0][4:8] != head[4:8] or reply[0][13] != (head[13] if op == 2 else 0)
                or op == 1 and reply[0][8:12] != head[8:12]):
            return 2, done, rx
        if int.from_bytes(reply[0][8:12], 'little') & mask != expect: return 1, done, rx
    return 0, len(items), rx
"""

_BRIDGE_SEQUENCE_CODE = compile(_WINDOWS_BRIDGE_SEQUENCE, '<bridge-sequence>', 'exec')


def _bridge_sequence_namespace(port, end):
    """Bind the Windows adapter's native P code to a directly opened port.

    One implementation of the sequence semantics: ``bound`` sets the same
    min(100 ms, remaining) per-write bound the adapter's write_timeout applies,
    enforced by the port's nonblocking deadline write and never past ``end``."""
    class Wire:
        limit = 0.0
        def write(self, data):
            return port._wire_write(data, self.limit)
        def read(self, count):
            return port.read(count)
    wire = Wire()
    def bound(remaining):
        wire.limit = min(end, time.monotonic() + min(0.1, max(0, remaining)))
    namespace = {'time': time, 'p': wire, 'bound': bound}
    exec(_BRIDGE_SEQUENCE_CODE, namespace)
    return namespace


READ_BINARY_MAX = 4096   # one native R request; equals the adapter's R size bound
# The native link is the pyserial COM port only (there is no D2XX backend).
# It needs the host FTDI LatencyTimer at 1 ms; DMA loads at 1 ms depend on
# the n2l_dma_transfer handoff guard.
_WINDOWS_COM = r"""
COM_RX_QUEUE, COM_TX_QUEUE = 65536, 4096
class COMMPROP(ctypes.Structure):
    _fields_ = [('wPacketLength', ctypes.c_uint16), ('wPacketVersion', ctypes.c_uint16),
                ('dwServiceMask', ctypes.c_uint32), ('dwReserved1', ctypes.c_uint32),
                ('dwMaxTxQueue', ctypes.c_uint32), ('dwMaxRxQueue', ctypes.c_uint32),
                ('dwMaxBaud', ctypes.c_uint32), ('dwProvSubType', ctypes.c_uint32),
                ('dwProvCapabilities', ctypes.c_uint32), ('dwSettableParams', ctypes.c_uint32),
                ('dwSettableBaud', ctypes.c_uint32), ('wSettableData', ctypes.c_uint16),
                ('wSettableStopParity', ctypes.c_uint16), ('dwCurrentTxQueue', ctypes.c_uint32),
                ('dwCurrentRxQueue', ctypes.c_uint32), ('dwProvSpec1', ctypes.c_uint32),
                ('dwProvSpec2', ctypes.c_uint32), ('wcProvChar', ctypes.c_wchar * 1)]
class CommApi:
    # Own kernel32 binding: pyserial 3.5 set_buffer_size ignores SetupComm's BOOL result.
    def __init__(self):
        self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        self.k.SetupComm.restype = self.k.GetCommProperties.restype = ctypes.c_int
        self.k.SetupComm.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
        self.k.GetCommProperties.argtypes = [ctypes.c_void_p, ctypes.POINTER(COMMPROP)]
    def setup(self, handle, rx, tx):
        return bool(self.k.SetupComm(handle, rx, tx))
    def queues(self, handle):
        prop = COMMPROP()
        ok = bool(self.k.GetCommProperties(handle, ctypes.byref(prop)))
        return ok, prop.dwCurrentRxQueue, prop.dwCurrentTxQueue
    def error(self):
        return ctypes.get_last_error()
def com_queues(p, api):
    # Returns the driver-reported current (rx, tx) queue sizes for the OPEN reply.
    if not api.setup(p._port_handle, COM_RX_QUEUE, COM_TX_QUEUE):
        raise OSError(f'SetupComm({COM_RX_QUEUE}, {COM_TX_QUEUE}) failed: Windows error {api.error()}')
    ok, rx, tx = api.queues(p._port_handle)
    if not ok:
        raise OSError(f'GetCommProperties failed: Windows error {api.error()}')
    return rx, tx
def open_serial(port, baud, backend):
    # Returns (port object, OPEN suffix); backend None is the legacy plain-OPEN harness.
    note = b' com' if backend == 'com' else b''
    p = serial.Serial(port=None, baudrate=baud, timeout=0, write_timeout=0.1)
    try:
        p.dtr = False
        p.rts = False
        p.port = port
        p.open()
        # SetupComm: a 64 KiB input queue holds 0.33 s of 2 Mbaud RX across host stalls. The
        # output queue stays 4096: every 4116-byte DMA D frame blocks in WriteFile as in the
        # qualified COM loads. A FALSE result fails the open; read-back sizes go in the OPEN reply.
        rx, tx = com_queues(p, CommApi())
    except BaseException:
        p.close()
        raise
    if backend == 'com':
        note += b' queues=%d/%d' % (rx, tx)
    return p, note
"""

# Private byte-transport adapter only: the Session and all shell framing remain in WSL.
# Passed as literal argv to the explicitly selected Windows interpreter, never through a shell.
_WINDOWS_SERIAL = r"""
import sys
import os
import time
import ctypes
from ctypes import wintypes
import serial
baud = int(sys.argv[3]) if len(sys.argv) > 3 else 2000000
if baud not in (115200, 500000, 2000000): raise ValueError('unsupported explicit UART baud')
# No backend argument: the legacy COM-only adapter with a plain OPEN reply.
backend = sys.argv[4] if len(sys.argv) > 4 else None
if backend not in (None, 'com'): raise ValueError('unsupported serial backend')
p = None
r, w = sys.stdin.buffer, sys.stdout.buffer
def exact(n):
    b = bytearray()
    while len(b) < n:
        part = r.read(n - len(b))
        if not part: raise EOFError()
        b.extend(part)
    return bytes(b)
def identity():
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    stamps = [wintypes.FILETIME() for _ in range(4)]
    if not kernel.GetProcessTimes(kernel.GetCurrentProcess(), *(ctypes.byref(x) for x in stamps)):
        raise OSError('GetProcessTimes failed')
    created = (stamps[0].dwHighDateTime << 32) | stamps[0].dwLowDateTime
    return f'{os.getpid()}:{created:x}:{sys.argv[2]}'.encode('ascii')
def reply(data):
    w.write(len(data).to_bytes(2, 'big') + data); w.flush()
def bound(remaining):
    # pyserial reconfigures the whole port (SetCommTimeouts/SetCommState) on every
    # write_timeout assignment; keep the same bound, skip redundant driver calls.
    limit = min(0.1, max(0, remaining))
    if p.write_timeout != limit: p.write_timeout = limit
""" + _WINDOWS_BRIDGE_SEQUENCE + _WINDOWS_COM + r"""
owner = identity()
cooperative = False
wire_fault = False
try:
    p, opened = open_serial(sys.argv[1], baud, backend)
    reply(b'OPEN ' + owner + opened)
    while True:
        op = exact(1)
        if op == b'C':
            cooperative = True
            break
        n = int.from_bytes(exact(2), 'big')
        if wire_fault: raise ValueError('short write: close only')
        if not 1 <= n <= (8192 if op == b'D' else 4096 if op in (b'P', b'R') else 512): raise ValueError('invalid size')
        if op == b'R':
            # Read-only phase markers let the host distinguish native admission,
            # the driver read, and reply delivery on a single immutable deadline.
            w.write(b'R'); w.flush()
            data = p.read(n)
            w.write(b'D'); w.flush()
        elif op == b'W':
            data = bytes([p.write(exact(n))]) if n == 1 else None
            if data is None: raise ValueError('only single-byte writes')
        elif op in (b'L', b'S', b'B', b'D', b'T', b'Q'):
            budget_ms = int.from_bytes(exact(2), 'big')
            if not 1 <= budget_ms <= (1500 if op == b'Q' else 500):
                raise ValueError('invalid loader completion budget')
            payload = exact(n)
            end = time.monotonic() + budget_ms / 1000
            if op == b'Q':
                if n > 32: raise ValueError('duplex burst exceeds32 bytes')
                sent = 0
                observed = bytearray()
                overlap = 0
                while sent < n and time.monotonic() < end:
                    piece = payload[sent:sent+4]
                    bound(end-time.monotonic())
                    actual = p.write(piece)
                    if type(actual) is not int or not 0 <= actual <= len(piece):
                        raise ValueError('invalid duplex write count')
                    sent += actual
                    if actual != len(piece): break
                    while len(observed) < sent and time.monotonic() < end:
                        part = p.read(sent-len(observed))
                        if type(part) is not bytes or len(part) > sent-len(observed):
                            raise ValueError('invalid duplex read')
                        observed.extend(part)
                        if sent < n: overlap += len(part)
                        if not part: time.sleep(0.0005)
                    if len(observed) != sent: break
                bound(0.1)
                # Q owns the interleaved data only. The host takes the guest
                # ACK through a separate bounded read before granting next Q.
                q_fault = (int(sent != n) | (int(len(observed) != n) << 1) |
                           (int(time.monotonic() >= end) << 3))
                wire_fault = q_fault != 0
                data = sent.to_bytes(2, 'big') + bytes([q_fault, overlap]) + bytes(observed)
            elif op in (b'L', b'B', b'D'):
                if op == b'B' and not (n == 16 or 6 <= n <= 258 and n % 4 == 2): raise ValueError('invalid bridge burst size')
                if op == b'L' and n > 128: raise ValueError('loader piece exceeds128 bytes')
                bound(end-time.monotonic())
                count = p.write(payload)
                if type(count) is not int or not 0 <= count <= n: raise ValueError('invalid loader count')
                bound(0.1)
                wire_fault = count != n or time.monotonic() >= end
                data = count.to_bytes(2, 'big') + bytes([int(wire_fault)])
            elif op == b'T':
                if n != 1 or payload != b'\x00': raise ValueError('invalid DMA drain request')
                while p.out_waiting and time.monotonic() < end:
                    time.sleep(0.001)
                # The last byte can leave the driver queue before the adapter
                # shifter finishes. One character guard exceeds that interval.
                if not p.out_waiting and time.monotonic() + 0.001 < end:
                    time.sleep(0.001)
                wire_fault = p.out_waiting != 0 or time.monotonic() >= end
                data = bytes([int(not wire_fault)])
            else:
                if n != 4: raise ValueError('invalid baud payload')
                baud = int.from_bytes(payload, 'big')
                if baud not in (115200, 500000, 2000000): raise ValueError('invalid baud')
                p.baudrate = baud
                wire_fault = time.monotonic() >= end
                data = b'' if wire_fault else payload
        elif op == b'P':
            budget_ms = int.from_bytes(exact(2), 'big')
            if not 1 <= budget_ms <= 1500: raise ValueError('invalid bridge sequence budget')
            items = bridge_items(exact(n))
            code, done, rx = bridge_sequence(items, time.monotonic() + budget_ms / 1000)
            wire_fault = code == 4
            data = done.to_bytes(2, 'big') + bytes([code]) + bytes(rx)
        elif op in (b'E', b'F', b'X', b'Y'):
            if op in (b'E', b'F') and n > 8: raise ValueError('echo-credit window exceeds eight bytes')
            if op == b'Y' and n > 128: raise ValueError('console frame exceeds 128 bytes')
            budget_ms = int.from_bytes(exact(2), 'big')
            if not 1 <= budget_ms <= (3060 if op == b'Y' else 500):
                raise ValueError('invalid frame completion budget')
            echo_size = exact(1)[0] if op == b'F' else 0
            if op == b'F' and not n <= echo_size <= n+3: raise ValueError('invalid echo size')
            payload = exact(n)
            expected = exact(echo_size) if op == b'F' else b''
            end = time.monotonic() + budget_ms / 1000
            count = 0
            for byte in payload:
                remaining = end - time.monotonic()
                if remaining <= 0: break
                bound(remaining)
                actual = p.write(bytes([byte]))
                if type(actual) is not int or not 0 <= actual <= 1: raise ValueError('invalid write count')
                count += actual
                if actual != 1 or time.monotonic() >= end: break
                if count < n:
                    gap = 0.020 if op == b'Y' and byte == 0xa5 else 0.0005
                    time.sleep(min(gap, max(0, end - time.monotonic())))
            bound(0.1)
            data = count.to_bytes(2, 'big')
            wire_fault = count != n or time.monotonic() >= end
            if op == b'Y': data += bytes([int(wire_fault)])
            if op == b'F':
                echoed = bytearray()
                while not wire_fault and len(echoed) < len(expected):
                    if time.monotonic() >= end: break
                    part = p.read(32-len(echoed))
                    if type(part) is not bytes or len(part) > 32-len(echoed): raise ValueError('invalid echo read')
                    echoed.extend(part)
                    if not expected.startswith(echoed): break
                    if not part:
                        time.sleep(min(0.001, max(0, end-time.monotonic())))
                data += echoed
                wire_fault = wire_fault or bytes(echoed) != expected or time.monotonic() >= end
        else: raise ValueError('invalid operation')
        reply(data)
except EOFError:
    pass
finally:
    if p is not None: p.close()
    if cooperative:
        reply(b'CLOSED ' + owner)
"""


class WindowsSerial:
    """WSL-only private stdio adapter; acknowledgements follow native driver calls.

    No shell commands, reconnect, batching, buffering of future writes, or network endpoint.
    Parent uses bounded nonblocking pipe I/O. Missing cooperative close acknowledgement
    leaves a persistent ownership record: proxy exit/kill is NOT native exit evidence.
    """
    def __init__(self, executable, port, baud=2000000):
        if type(baud) is not int or baud not in (115200, 500000, 2000000):
            raise ValueError("unsupported explicit UART baud")
        if os.name != 'posix' or not re.fullmatch(r'COM[1-9][0-9]*', port):
            raise ValueError('Windows adapter requires WSL and an explicit COM number')
        if not Path(executable).is_file():
            raise ValueError('--windows-python must name an existing native interpreter')
        self.port, self.baudrate = port, baud
        self.backend = None
        self.closed = False
        self.wire_fault = False
        self.close_error = None
        self.native_identity = None
        self.last_read_trace = None
        self.token = secrets.token_hex(16)
        owners = ownership_directory()
        owners.mkdir(parents=True, exist_ok=True)
        self.record = owners / (port + '.json')
        try:
            with self.record.open('x') as f:
                json.dump({'port': port, 'token': self.token, 'state': 'starting; ownership unknown'}, f)
        except FileExistsError as exc:
            raise ConsoleError(f'native ownership unresolved: {self.record}; no reconnect; '
                               'firstmate must verify native PID/start time and port release') from exc
        try:
            self.process = subprocess.Popen([str(executable), '-I', '-u', '-c', _WINDOWS_SERIAL, port, self.token, str(baud), 'com'],
                                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL, bufsize=0)
        except OSError:
            self.record.unlink()  # no child was created
            raise
        try:
            os.set_blocking(self.process.stdin.fileno(), False)
            os.set_blocking(self.process.stdout.fileno(), False)
            opened = self._packet(time.monotonic() + 5)
            owner = rb'([1-9][0-9]*:[0-9a-f]+:' + self.token.encode() + rb')'
            match = re.fullmatch(rb'OPEN ' + owner + rb' com queues=([0-9]{1,10})/([0-9]{1,10})', opened)
            if not match:
                raise ConsoleError('Windows serial adapter identity mismatch')
            self.native_identity = match[1].decode()
            self.backend, self.com_queues = 'com', (int(match[2]), int(match[3]))
            self._record('open')
        except BaseException as exc:
            self._unknown(str(exc))
            raise

    @property
    def backend_summary(self):
        """One line for the console log: which native link carries the UART bytes."""
        rx, tx = self.com_queues
        return f'COM port, driver queues rx {rx} / tx {tx} bytes'

    def _record(self, state):
        with self.record.open('w') as f:
            json.dump({'port': self.port, 'token': self.token, 'native_pid_start_token': self.native_identity,
                       'state': state}, f)
            f.flush()
            os.fsync(f.fileno())

    def _unknown(self, reason):
        self.closed = True
        self.close_error = 'native ownership unknown: ' + reason + '; reconnect blocked by ' + str(self.record)
        try:
            self._record(self.close_error)
        except OSError as exc:
            # The existing exclusive record still blocks opens even if its update failed.
            self.close_error += f'; ownership record update failed: {exc}'
        # EOF may release a healthy child, but is never sufficient proof to remove the record.
        self.process.stdin.close()
        self.process.stdout.close()
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass  # WSL proxy PID is not the verified native PID. Never kill by name or infer release.

    @staticmethod
    def _read_stamp():
        return (time.monotonic_ns(), time.thread_time_ns(), time.process_time_ns())

    def _receive(self, count, deadline, *, phase='reply', trace=None):
        result = bytearray()
        phase_trace = None
        if trace is not None:
            phase_trace = trace['phases'].setdefault(phase, {'selects': 0, 'reads': 0, 'bytes': 0})
        while len(result) < count:
            remaining = deadline - time.monotonic()
            if phase_trace is not None:
                phase_trace['select_start'] = self._read_stamp()
                phase_trace['selects'] += 1
            ready = remaining > 0 and bool(select.select([self.process.stdout], [], [], remaining)[0])
            if phase_trace is not None:
                phase_trace['select_end'] = self._read_stamp()
            if not ready:
                # A WSL host thread may resume after its deadline while native
                # markers are already buffered. Observe readiness, never read
                # or accept those late bytes into this failed exchange.
                buffered = bool(select.select([self.process.stdout], [], [], 0)[0])
                raise ConsoleError(f'Windows serial adapter deadline in {phase} '
                                   f'after {len(result)}/{count} bytes; '
                                   f'stdout_ready_at_deadline={int(buffered)}; target state unknown')
            if phase_trace is not None:
                phase_trace['read_start'] = self._read_stamp()
                phase_trace['reads'] += 1
            part = os.read(self.process.stdout.fileno(), count - len(result))
            if phase_trace is not None:
                phase_trace['read_end'] = self._read_stamp()
                phase_trace['bytes'] += len(part)
            if not part:
                raise ConsoleError(f'Windows serial adapter closed in {phase} '
                                   '(interpreter/pyserial/port error)')
            result.extend(part)
        return bytes(result)

    def _exchange(self, request, *, deadline=None, admission_deadline=None):
        if self.closed:
            raise ConsoleError('Windows serial adapter closed')
        self.exchanges = getattr(self, 'exchanges', 0) + 1
        if self.wire_fault and request != b'C':
            raise ConsoleError('Windows serial short write: close only')
        # Y includes native wire completion plus a separate receipt allowance.
        # Other serial/loader/shell requests keep their established two-second cap.
        cap = 5.06 if request[:1] == b'Y' else 2
        deadline = min(time.monotonic() + cap, deadline) if deadline is not None else time.monotonic() + cap
        trace = None
        if request[:1] == b'R':
            trace = {'request': 'R/' + str(int.from_bytes(request[1:3], 'big')),
                     'thread_id': threading.get_ident(), 'start': self._read_stamp(),
                     'deadline_monotonic_ns': int(deadline * 1_000_000_000),
                     'phases': {}}
            self.last_read_trace = trace
        try:
            admission = min(deadline, admission_deadline) if admission_deadline is not None else deadline
            remaining = admission - time.monotonic()
            if trace is not None:
                trace['write_select_start'] = self._read_stamp()
            writable = remaining > 0 and bool(select.select([], [self.process.stdin], [], remaining)[1])
            if trace is not None:
                trace['write_select_end'] = self._read_stamp()
            if not writable:
                raise ConsoleError('Windows serial adapter write deadline')
            if time.monotonic() >= admission:
                raise ConsoleError('Windows serial adapter write admission deadline')
            if trace is not None:
                trace['write_start'] = self._read_stamp()
            written = os.write(self.process.stdin.fileno(), request)
            if trace is not None:
                trace['write_end'] = self._read_stamp()
                trace['write_bytes'] = written
            while written < len(request):
                remaining = admission - time.monotonic()
                if remaining <= 0 or not select.select([], [self.process.stdin], [], remaining)[1]:
                    raise ConsoleError('partial Windows adapter pipe write; target state unknown')
                count = os.write(self.process.stdin.fileno(), request[written:])
                if count <= 0:
                    raise ConsoleError('short Windows adapter pipe write; target state unknown')
                written += count
            if request[:1] == b'R':
                for phase, expected in (('native-admission', b'R'), ('native-read', b'D')):
                    marker = self._receive(1, deadline, phase=phase, trace=trace)
                    if time.monotonic() >= deadline:
                        raise ConsoleError(f'Windows serial adapter late {phase} marker; target state unknown')
                    if marker != expected:
                        raise ConsoleError(f'Windows serial adapter invalid {phase} marker')
                return self._packet(deadline, phase='read-reply', trace=trace, limit=READ_BINARY_MAX)
            if request[:1] == b'P':
                return self._packet(deadline, limit=3+BRIDGE_SEQUENCE_RX)
            return self._packet(deadline)
        except BaseException as exc:
            if trace is not None:
                trace['error'] = type(exc).__name__
                trace['fault_at'] = self._read_stamp()
            self._unknown(str(exc))
            raise
        finally:
            if trace is not None:
                trace['end'] = self._read_stamp()

    def _packet(self, deadline, *, phase='reply', trace=None, limit=512):
        size = int.from_bytes(self._receive(2, deadline, phase=phase+'-header', trace=trace), 'big')
        if size > limit:
            raise ConsoleError('oversized Windows adapter response')
        return self._receive(size, deadline, phase=phase+'-body', trace=trace)

    def read(self, count):
        return self._exchange(b'R' + min(count, 256).to_bytes(2, 'big'))

    def write(self, data):
        if len(data) != 1:
            raise ValueError('Windows adapter accepts one byte per acknowledged write')
        answer = self._exchange(b'W\x00\x01' + data)
        if len(answer) != 1:
            self.close()
            raise ConsoleError('invalid Windows adapter write acknowledgement')
        return answer[0]

    def read_binary(self, count, *, deadline):
        if type(count) is not int or not 1 <= count <= READ_BINARY_MAX:
            raise ValueError(f'binary read requires 1..{READ_BINARY_MAX} bytes')
        return self._exchange(b'R'+count.to_bytes(2, 'big'), deadline=deadline)

    def _loader_exchange(self, opcode, data, deadline):
        remaining = deadline-time.monotonic()
        if remaining <= 0: raise ConsoleError('loader deadline before native request')
        # Q may need a full 1.5 s for Linux PTY and Windows scheduling. Its
        # native data receipt has a separate 100 ms framed-reply allowance.
        q = opcode == b'Q'
        budget = max(1, min(1500 if q else 500, int(remaining*1000)))
        return self._exchange(opcode+len(data).to_bytes(2,'big')+budget.to_bytes(2,'big')+data,
                              deadline=min(deadline,time.monotonic()+(1.6 if q else 0.5)))

    def write_loader(self, data, *, deadline):
        if type(data) is not bytes or not 1 <= len(data) <= 128:
            raise ValueError('loader native piece requires1..128 bytes')
        answer = self._loader_exchange(b'L', data, deadline)
        if len(answer) != 3 or int.from_bytes(answer[:2],'big') > len(data) or answer[2] not in (0,1):
            self._unknown('invalid loader write acknowledgement')
            raise ConsoleError(self.close_error)
        count = int.from_bytes(answer[:2],'big')
        self.wire_fault = count != len(data) or answer[2] == 1
        return count

    def write_dma(self, data, *, deadline):
        """One bounded contiguous DMA wire piece through the same owned port."""
        if type(data) is not bytes or not 1 <= len(data) <= 8192:
            raise ValueError('DMA native piece requires 1..8192 bytes')
        answer = self._loader_exchange(b'D', data, deadline)
        if len(answer) != 3 or int.from_bytes(answer[:2], 'big') > len(data) or answer[2] not in (0, 1):
            self._unknown('invalid DMA write acknowledgement')
            raise ConsoleError(self.close_error)
        count = int.from_bytes(answer[:2], 'big')
        self.wire_fault = count != len(data) or answer[2] == 1
        if self.wire_fault:
            raise ConsoleError('DMA write short or late; close only, state uncertain')
        return count

    def duplex_uart(self, data, *, deadline):
        """One owned-port 8-byte interleaved TX/RX data burst."""
        if type(data) is not bytes or not 1 <= len(data) <= 32:
            raise ValueError('UART duplex piece requires 1..32 bytes')
        self.last_duplex_receipt = None
        answer = self._loader_exchange(b'Q', data, deadline)
        if len(answer) < 4 or int.from_bytes(answer[:2], 'big') > len(data):
            self._unknown('invalid UART duplex response')
            raise ConsoleError(self.close_error)
        count = int.from_bytes(answer[:2], 'big')
        overlap = answer[3]
        received = answer[4:]
        self.last_duplex_receipt = dict(sent=count, native_fault=answer[2],
                                        overlap=overlap, received=received)
        self.wire_fault = count != len(data) or answer[2] != 0 or len(received) != len(data)
        if self.wire_fault:
            # Retain the native Q receipt shape for diagnosis. These fields do
            # not authorize replay of any possibly delivered input byte.
            reasons = ','.join(name for bit, name in ((1, 'host-short'), (2, 'guest-short'),
                                                       (8, 'deadline'))
                               if answer[2] & bit) or 'receipt-shape'
            last = f'0x{received[-1]:02x}' if received else 'none'
            raise ConsoleError('UART duplex short or late; '
                               f'sent={count}/{len(data)} native_fault={answer[2]} '
                               f'reasons={reasons} received={len(received)}/{len(data)} '
                               f'overlap={overlap} last_byte={last}; '
                               'close only, state uncertain')
        return received, overlap

    def drain_dma(self, *, deadline):
        if self._loader_exchange(b'T', b'\x00', deadline) != b'\x01':
            self._unknown('DMA native TX drain uncertain')
            raise ConsoleError(self.close_error)

    def write_bridge(self, data, *, deadline):
        """One bridge header or admitted CRC payload in one bounded native write.

        The mux's inter-byte deadline cannot tolerate Windows sleeps between
        individual bytes. Late completion is a wire fault even if all bytes left.
        """
        if type(data) is not bytes or not (len(data) == 16 or 6 <= len(data) <= 258 and len(data) % 4 == 2):
            raise ValueError('bridge write requires16-byte header or aligned CRC payload')
        answer = self._loader_exchange(b'B', data, deadline)
        if len(answer) != 3 or int.from_bytes(answer[:2], 'big') > len(data) or answer[2] not in (0, 1):
            self._unknown('invalid bridge write acknowledgement')
            raise ConsoleError(self.close_error)
        count = int.from_bytes(answer[:2], 'big')
        self.wire_fault = count != len(data) or answer[2] == 1
        if self.wire_fault:
            raise ConsoleError('bridge bulk write short or late; close only, state uncertain')
        return count

    def bridge_sequence(self, data, count, *, deadline):
        """One ordered bridge packet sequence in one native exchange: (done, code, raw RX).

        ``deadline`` bounds native completion; the framed reply has a separate
        allowance. The caller retains RX and rechecks every reply; SEQUENCE_WRITE
        latches the same close-only wire fault as a short ``B`` write.
        """
        if (type(data) is not bytes or not 24 <= len(data) <= BRIDGE_SEQUENCE_BYTES or
                type(count) is not int or not 1 <= count <= BRIDGE_SEQUENCE_ITEMS):
            raise ValueError('bridge sequence requires 24..4096 bytes and 1..64 items')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ConsoleError('bridge sequence deadline before native request')
        budget = max(1, min(BRIDGE_SEQUENCE_BUDGET_MS, int(remaining * 1000)))
        answer = self._exchange(b'P' + len(data).to_bytes(2, 'big') + budget.to_bytes(2, 'big') + data,
                                deadline=time.monotonic() + budget / 1000 + BRIDGE_SEQUENCE_REPLY_S)
        return self._sequence_reply(answer, count)

    def _sequence_reply(self, answer, count):
        if (len(answer) < 3 or int.from_bytes(answer[:2], 'big') > count or answer[2] > SEQUENCE_RX or
                (answer[2] == SEQUENCE_OK) != (int.from_bytes(answer[:2], 'big') == count)):
            self._unknown('invalid bridge sequence acknowledgement')
            raise ConsoleError(self.close_error)
        self.wire_fault = answer[2] == SEQUENCE_WRITE
        return int.from_bytes(answer[:2], 'big'), answer[2], answer[3:]

    def set_baud(self, baud, *, deadline):
        if type(baud) is not int or baud not in (115200,500000,2000000):
            raise ValueError('unsupported loader baud')
        payload = baud.to_bytes(4,'big')
        if self._loader_exchange(b'S',payload,deadline) != payload:
            self._unknown('late or invalid loader baud acknowledgement')
            raise ConsoleError(self.close_error)
        self.baudrate = baud

    def write_binary(self, data, *, deadline):
        if type(data) is not bytes or not 1 <= len(data) <= 256:
            raise ValueError('binary write requires 1..256 bytes')
        remaining=deadline-time.monotonic()
        if remaining<=0:raise ConsoleError('binary frame deadline before request')
        budget_ms=max(1,min(500,int(remaining*1000)))
        answer = self._exchange(b'X'+len(data).to_bytes(2, 'big')+budget_ms.to_bytes(2,'big')+data, deadline=deadline)
        if len(answer) != 2 or int.from_bytes(answer, 'big') > len(data):
            self._unknown('invalid bulk acknowledgement')
            raise ConsoleError(self.close_error)
        count = int.from_bytes(answer, 'big')
        self.wire_fault = count != len(data)
        return count

    def write_console(self, data, *, deadline):
        """One bounded console frame with native A5 spacing and one receipt.

        The caller retains the accepted prefix and treats ``wire_fault`` as
        uncertain even when native reported a full but late byte count.
        """
        if type(data) is not bytes or not 1 <= len(data) <= 128:
            raise ValueError('console frame requires 1..128 bytes')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ConsoleError('console frame deadline before request')
        from . import n2l_live_session as live
        wire_seconds = live.FRAME_IO_SECONDS + data.count(b'\xa5') * live.CONSOLE_A5_GAP
        # Pump starts the absolute deadline before calling this wrapper. Its
        # dispatch margin permits that small elapsed interval, but never a
        # stale request that has already spent the receipt allowance.
        if remaining < (wire_seconds + live.FRAME_REPLY_SECONDS -
                        live.NATIVE_ADMISSION_MARGIN_SECONDS):
            raise ConsoleError('console frame lacks authority for native write and receipt')
        budget_ms = int(round(wire_seconds * 1000))
        reply_deadline = min(deadline, time.monotonic() + wire_seconds + live.FRAME_REPLY_SECONDS)
        answer = self._exchange(b'Y' + len(data).to_bytes(2, 'big') +
                                budget_ms.to_bytes(2, 'big') + data, deadline=reply_deadline,
                                admission_deadline=reply_deadline-wire_seconds)
        if (len(answer) != 3 or int.from_bytes(answer[:2], 'big') > len(data) or
                answer[2] not in (0, 1)):
            self._unknown('invalid console frame acknowledgement')
            raise ConsoleError(self.close_error)
        count = int.from_bytes(answer[:2], 'big')
        self.wire_fault = count != len(data) or answer[2] == 1
        return count

    def exchange_echo_credit(self, data, expected, *, deadline):
        """One bounded paced window plus raw echo; caller independently checks it."""
        if type(data) is not bytes or not 1 <= len(data) <= 8:
            raise ValueError('echo-credit exchange requires 1..8 bytes')
        if type(expected) is not bytes or not len(data) <= len(expected) <= len(data)+3:
            raise ValueError('invalid expected echo length')
        remaining = deadline-time.monotonic()
        if remaining <= 0: raise ConsoleError('echo-credit deadline before request')
        budget_ms = max(1, min(500, int(remaining*1000)))
        answer = self._exchange(b'F'+len(data).to_bytes(2,'big')+budget_ms.to_bytes(2,'big')+
                                bytes([len(expected)])+data+expected, deadline=deadline)
        if not 2 <= len(answer) <= 34 or int.from_bytes(answer[:2],'big') > len(data):
            self._unknown('invalid echo-credit exchange acknowledgement')
            raise ConsoleError(self.close_error)
        count, echoed = int.from_bytes(answer[:2],'big'), answer[2:]
        self.wire_fault = count != len(data) or echoed != expected
        return count, echoed

    def write_echo_credit(self, data, *, deadline):
        """Checked-shell <=8-byte credit window; native bytes remain paced."""
        if type(data) is not bytes or not 1 <= len(data) <= 8:
            raise ValueError('echo-credit write requires 1..8 bytes')
        remaining = deadline-time.monotonic()
        if remaining <= 0:
            raise ConsoleError('echo-credit deadline before request')
        budget_ms = max(1, min(500, int(remaining*1000)))
        answer = self._exchange(b'E'+len(data).to_bytes(2,'big')+budget_ms.to_bytes(2,'big')+data,
                                deadline=deadline)
        if len(answer) != 2 or int.from_bytes(answer,'big') > len(data):
            self._unknown('invalid echo-credit acknowledgement')
            raise ConsoleError(self.close_error)
        count = int.from_bytes(answer,'big')
        self.wire_fault = count != len(data)
        return count

    def close(self):
        if self.closed:
            if self.close_error:
                raise ConsoleError(self.close_error)
            return
        try:
            answer = self._exchange(b'C')
            if answer != b'CLOSED ' + self.native_identity.encode():
                raise ConsoleError('missing/mismatched native close acknowledgement')
            self.process.stdin.close()
            if self.process.wait(timeout=2) != 0:
                raise ConsoleError('native adapter/proxy exit failed after close acknowledgement')
            self.process.stdout.close()
            self.closed = True
            self._record('cooperative serial close acknowledged; child/proxy exited')
            self.record.unlink()
        except BaseException as exc:
            if not self.closed:
                self._unknown(str(exc))
            raise ConsoleError(self.close_error or str(exc)) from exc


def ownership_directory():
    """One persistent port guard across this repository's worktrees; no git mutation."""
    common = ROOT / '.git'
    if common.is_file():
        marker = common.read_text().strip()
        if not marker.startswith('gitdir: '):
            raise ConsoleError('cannot identify shared repository ownership directory')
        gitdir = (ROOT / marker[8:]).resolve()
        common = (gitdir / (gitdir / 'commondir').read_text().strip()).resolve()
    repository = common.parent if common.is_dir() else ROOT
    return repository / 'workdir' / 'n2l-console-owners'


def guest_connect_check(port, *, passive=False):
    """Reject writable reconnect before port open; passive reads never clear state."""
    from src.nand2linux.tools.n2l_guest_guard import GuestQuarantine
    if not passive:
        try:GuestQuarantine(ownership_directory(),port).check()
        except (OSError,ValueError,RuntimeError) as exc:raise ConsoleError(str(exc)) from exc


def fresh_output(path: str) -> Path:
    """Exclusive fresh directory below this worktree's workdir; validated before any port access."""
    requested = Path(path).absolute()
    if any(node.is_symlink() for node in (requested, *requested.parents)):
        raise ValueError('--output path contains a symlink')
    out = requested.resolve()
    boundary = (ROOT / 'workdir').resolve()
    if out == boundary or boundary not in out.parents:
        raise ValueError('--output must be a new directory below workdir/')
    for node in (out, *out.parents):
        if node.is_symlink():
            raise ValueError('--output path contains a symlink')
    if out.exists():
        raise ValueError('--output must not exist yet (fresh evidence only)')
    return out


def plan():
    return {'mode': 'PLAN_ONLY_NO_DEVICE', 'operations': list(DEVICE_OPS) + ['decode'], 'linux_ops': list(LINUX_OPS),
            'sequence': 'device op: open -> [listen] -> (--mode linux: sync) -> op -> close once; no blind probe on connect',
            'unsupported': UNSUPPORTED, 'budgets_s': BUDGETS, 'term_columns': TERM_COLUMNS,
            'text_output_profiles': list(TEXT_OUTPUTS),
            'helper_upload': {'syntax': 'upload HELPER_ELF APPROVED_SHA256', 'scope': 'reviewed VGA helper only; never executes',
                              'destination': '/tmp/n2l87-NONCE/vga_text_read', 'max_bytes': 32768,
                              'chunk_bytes': 192, 'max_chunks': 171, 'command_seconds': 15,
                              'max_commands': 180, 'max_seconds': 2700},
            'program': {'operations': list(PROGRAM_OPS), 'profile': 'rv32-clang-static-v1',
                        'syntax': '--plan OP ELF SHA /tmp/NAME/FILE [ARGS]; repeat with --confirm DIGEST',
                        'max_bytes': 32768, 'max_commands': 180, 'upload_fixed_commands': 9,
                        'run_seconds': 30, 'run_max_seconds': 60, 'no_overwrite': True},
            'text': {'words': TEXT_WORDS, 'cells': ROWS * COLS, 'byte_order': 'little-endian word -> cells 4i..4i+3'}}


def main(argv=None, *, opener=open_port):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--baud', type=int, choices=(2000000, 500000, 115200), default=2000000, help='explicit initial UART baud; no detection (500000/115200 only for legacy N2L1/PMON images)')
    ap.add_argument('--plan', action='store_true'); ap.add_argument('--port'); ap.add_argument('--json', action='store_true')
    ap.add_argument('--output', help='new directory below workdir/ for rx.raw, tx.raw, events.jsonl, result.json (required for device ops)')
    ap.add_argument('--mode', choices=['linux'], help='explicit verified mode to establish in this session before a Linux op')
    ap.add_argument('--listen', type=float, default=0.5, help='passive listen seconds before any write (0 disables)')
    ap.add_argument('--windows-python', help='explicit WSL path to native Windows python.exe; private serial adapter')
    ap.add_argument('--text-output', choices=TEXT_OUTPUTS, default='stdout',
                    help='readtext output: stdout (default) or fixed guarded Linux UART ttyS0 profile')
    ap.add_argument('--confirm', help='exact digest from offline program --plan')
    ap.add_argument('--run-seconds', type=float, default=30, help='program run whole budget, at most60 seconds')
    ap.add_argument('--prompt', default='# '); ap.add_argument('--nonce', default='a5c0de00', help='eight lowercase hex characters tagging every marker line')
    ap.add_argument('op', nargs='?', choices=list(DEVICE_OPS) + ['decode'] + sorted(UNSUPPORTED))
    ap.add_argument('args', nargs='*', help='upload takes HELPER_ELF APPROVED_SHA256 (VGA helper only, no execution)')
    a = ap.parse_args(argv)
    out = (lambda d: print(json.dumps(d, indent=2))) if a.json else (lambda d: print(d if isinstance(d, str) else json.dumps(d)))
    program_data = program = None
    loader_data = loader_plan = None
    if a.op in LOADER_OPS:
        try:
            from src.nand2linux.tools import n2l_console_loader
            loader_data, loader_plan = n2l_console_loader.read_plan(a.op, a.args, a.prompt)
            if a.mode is not None:
                raise ValueError('loader operations cannot use --mode linux')
            if not a.plan and a.confirm != loader_plan['confirmation']:
                raise ValueError('first --plan then exact --confirm DIGEST')
        except (ValueError, OSError) as exc:
            out({'status':'usage','error':str(exc)}); return EXIT['usage']
        if a.plan:
            out(loader_plan); return EXIT['ok']
    if a.op in PROGRAM_OPS or a.op == 'live':
        try:
            program_data, program = read_program_plan('run-program' if a.op=='live' else a.op, a.args, a.run_seconds)
            if a.op=='live':
                from src.nand2linux.tools import n2l_live_session
                if program['argv']:raise ValueError('live takes ELF SHA GUEST only')
                program=n2l_live_session.plan(sys.modules[__name__],program_data,program['sha256'],program['guest'])
                if not a.plan and (not sys.stdin.isatty() or not sys.stdout.isatty()):
                    raise ValueError('live requires an interactive terminal')
            if not a.plan and a.confirm != program['confirmation']:
                raise ValueError('first --plan, then supply exact --confirm DIGEST')
        except (ValueError, OSError) as exc:
            out({'status': 'usage', 'error': str(exc)}); return EXIT['usage']
        if a.plan:
            out(program); return EXIT['ok']
    if a.plan or a.op is None:
        out(plan()); return EXIT['ok']
    if a.op in UNSUPPORTED:
        out({'op': a.op, 'status': 'unsupported', 'reason': UNSUPPORTED[a.op]}); return EXIT['unsupported']
    if a.op == 'decode':
        if len(a.args) != 1:
            ap.error('decode FILE')
        try:
            grid, escaped, display = decode_word_file(Path(a.args[0]).read_bytes())
        except (OSError, ConsoleError) as e:
            out({'status': 'fail', 'error': str(e)}); return EXIT['fail']
        out({'status': 'ok', 'sha256': hashlib.sha256(grid).hexdigest(), 'rows_grid': display, 'rows_escaped': escaped}); return EXIT['ok']
    # ---- device operations: validate everything before touching the port ----
    if a.text_output != 'stdout' and a.op != 'readtext':
        ap.error('--text-output uart-ttyS0 applies only to readtext')
    if not a.port or not a.output:
        ap.error('--port and --output are required for device operations')
    if a.op in LINUX_OPS and a.mode != 'linux':
        out({'status': 'wrong-mode', 'error': f'{a.op} needs --mode linux (explicit sync in this session); no blind probe'}); return EXIT['mode']
    if not re.fullmatch('[0-9a-f]{8}', a.nonce):
        ap.error('--nonce must be eight lowercase hex characters')
    if not 0 <= a.listen <= 60:
        ap.error('--listen must be within [0, 60]')
    if a.op in ('exec', 'input') and not a.args:
        ap.error(a.op + ' needs a command/input line')
    if a.op in ('status', 'sync') and a.args:
        ap.error(a.op + ' takes no positional arguments')
    if a.op in ('listen', 'retrieve') and len(a.args) > 1:
        ap.error(a.op + ' takes at most one argument')
    if a.op == 'listen' and a.args:
        try:
            if not 0 < float(a.args[0]) <= 60:
                raise ValueError()
        except ValueError:
            ap.error('listen seconds must be within (0, 60]')
    if a.op == 'exec' and (not ' '.join(a.args).strip() or len(' '.join(a.args)) > 2048 or
                           any(not 32 <= ord(ch) <= 126 for ch in ' '.join(a.args))):
        ap.error('exec requires printable ASCII, at most 2048 characters')
    if a.op == 'input' and len((' '.join(a.args) + '\n').encode()) > 2048:
        ap.error('input is limited to 2048 bytes including newline')
    if a.op == 'retrieve' and a.args:
        path = a.args[0]
        if not re.fullmatch(r'/tmp/[A-Za-z0-9._/-]+', path) or any(
                part in ('', '.', '..') for part in path.split('/')[2:]):
            ap.error('retrieve requires a plain /tmp path without traversal')
    if a.op == 'readtext' and (len(a.args) != 1 or not re.fullmatch(r'/tmp/[A-Za-z0-9_-]+/vga_text_read', a.args[0])):
        ap.error('readtext needs /tmp/NAME/vga_text_read, explicitly deployed beforehand')
    helper_data = None
    helper_provenance = None
    if a.op == 'upload':
        if len(a.args) != 2:
            ap.error('upload HELPER_ELF APPROVED_SHA256 (VGA helper only; never executes)')
        try:
            with Path(a.args[0]).open('rb') as source:
                helper_data = source.read(32769)
            helper_provenance = validate_helper_elf(helper_data, a.args[1])
            helper_provenance['source'] = str(Path(a.args[0]).absolute())
            helper_provenance['path'] = f'/tmp/n2l87-{a.nonce}/vga_text_read'
        except (OSError, ValueError) as e:
            out({'status': 'usage', 'error': str(e)}); return EXIT['usage']
    if not a.prompt or len(a.prompt) >= 80 or not a.prompt.isascii() or not a.prompt.isprintable():
        ap.error('--prompt must be 1..79 printable ASCII characters')
    try:
        outdir = fresh_output(a.output)
    except ValueError as e:
        out({'status': 'usage', 'error': str(e)}); return EXIT['usage']
    outdir.mkdir(parents=True)
    result = {'status': 'fail', 'op': a.op}
    if program_data is not None:
        (outdir / 'program.elf').write_bytes(program_data)
        (outdir / 'program-plan.json').write_text(json.dumps(program, indent=2)+'\n')
        result['program'] = program
    if helper_data is not None:
        (outdir / 'helper.elf').write_bytes(helper_data)
        (outdir / 'helper-provenance.json').write_text(json.dumps(helper_provenance, indent=2)+'\n')
        result['helper'] = helper_provenance
    port = None; session = None
    with (outdir / 'rx.raw').open('xb') as rx, (outdir / 'tx.raw').open('xb') as tx, (outdir / 'events.jsonl').open('xb') as ev:
        try:
            guest_connect_check(a.port,passive=a.op in ('listen','status'))
            port = WindowsSerial(a.windows_python, a.port, baud=a.baud) if a.windows_python else (opener(a.port) if a.baud == 2000000 else opener(a.port, baud=a.baud))
            session = Session(port, rx=rx, tx=tx, events=ev, prompt=a.prompt.encode(), nonce=a.nonce,
                              passive_only=a.op in ('listen','status'))
            if a.listen and a.op != 'status' and a.op not in LOADER_OPS:
                result['listened_bytes'] = len(session.listen(a.listen))
            if a.mode == 'linux' and a.op in LINUX_OPS:
                result['sync'] = session.sync_linux()
            if a.op == 'status':
                pass
            elif a.op in LOADER_OPS:
                result.update(session.loader(loader_data,a.op,loader_plan['baud'],
                                             confirmation=a.confirm,loader_ready=True))
            elif a.op == 'listen':
                result['listened_bytes'] = result.get('listened_bytes', 0) + len(session.listen(float(a.args[0]) if a.args else BUDGETS['listen']))
            elif a.op == 'sync':
                result['sync'] = session.sync_linux()
            elif a.op == 'exec':
                result['body'] = session.exec(' '.join(a.args)).decode()
            elif a.op == 'input':
                result['sent'] = session.input((' '.join(a.args) + '\n').encode())
            elif a.op == 'readtext':
                result.update(session.readtext(a.args[0], text_output=a.text_output))
            elif a.op == 'upload':
                result.update(session.upload_helper(helper_data, a.args[1]))
            elif a.op == 'upload-program':
                result.update(session.upload_program(program_data, program['sha256'], program['guest'], confirmation=a.confirm))
            elif a.op == 'run-program':
                result.update(session.run_program(program_data, program['sha256'], program['guest'], program['argv'],
                                                   confirmation=a.confirm, budget=a.run_seconds))
            elif a.op == 'live':
                from src.nand2linux.tools.n2l_console_tui import connected_live
                result.update(connected_live(session,program_data,program))
            elif a.op == 'retrieve':
                result.update(session.retrieve_text_file(*(a.args[:1])))
            result['status'] = 'ok'; code = EXIT['ok']
        except WrongMode as e:
            result.update(status='wrong-mode', error=str(e)); code = EXIT['mode']
        except (ConsoleError, ValueError, OSError, ImportError) as e:
            result.update(error=str(e)); code = EXIT['fail']
        finally:
            if session is not None:
                try:
                    session.disconnect()
                except Exception as e:
                    result['close_error'] = repr(e); result['status'] = 'fail'; code = EXIT['fail']
                result['status_after'] = session.status.as_dict()
            elif port is not None:
                try:
                    port.close()
                except Exception as e:
                    result['close_error'] = repr(e)
    (outdir / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    result['output'] = str(outdir)
    out(result)
    return code


if __name__ == '__main__':
    sys.path.insert(0,str(ROOT))
    sys.modules['src.nand2linux.tools.n2l_console']=sys.modules[__name__]
    raise SystemExit(main())
