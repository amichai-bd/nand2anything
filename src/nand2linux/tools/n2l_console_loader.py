"""Explicit matched N2L1 admission and Session adapter; never opens a port.

Two payload sets share the codec (`n2l1.PAYLOAD_SETS`): the Linux image (firmware/kernel/dtb plus
rootfs provenance; `go` ends in passive boot acquisition and the strict `:` sync, mode `linux`) and the
bring-up monitor (one `monitor` image at the firmware window; `go` ends in the monitor's UART report
parsed with `n2l_monitor_report`, mode `monitor`). `monitor` is the combined transaction load → G →
report the TUI's Monitor action uses. The shapes are selected by the explicitly approved profile's
roles, never by argument count alone.
"""
from dataclasses import dataclass
import hashlib
import json
import math

from . import n2l1
from . import n2l_monitor_report as report_lib

OPERATIONS = ('load', 'go', 'monitor')
BOOT_SECONDS = 120
MONITOR_SECONDS = 60    # G ACK to the REPORT line; the monitor's own check budgets sum to a few seconds
# Argument shapes after the optional `V2_PROFILE APPROVED_SHA256` pair, by payload set.
SHAPES = {'linux': ('BINDING_ROOT', 'FIRMWARE', 'KERNEL', 'DTB', 'ROOTFS', 'BAUD', 'LOADER_READY'),
          'monitor': ('BINDING_ROOT', 'MONITOR', 'BAUD', 'LOADER_READY')}
ACTIONS = {('load', 'linux'): 'write-and-readback-only', ('load', 'monitor'): 'write-and-readback-only',
           ('go', 'linux'): 'full-readback-then-one-G-and-Linux-sync',
           ('go', 'monitor'): 'full-readback-then-B-{console_baud}-one-G-and-monitor-report',
           ('monitor', 'monitor'): 'write-and-readback-then-B-{console_baud}-one-G-and-monitor-report'}


@dataclass(frozen=True)
class Prepared:
    image: n2l1.Image
    provenance_json: str
    profile: object = None  # Immutable explicitly approved v2; None retains v1.


def plan(prepared, operation, baud, prompt):
    if not isinstance(prepared, Prepared) or not isinstance(prepared.image, n2l1.Image):
        raise ValueError('prepared immutable hardware image required')
    profile = n2l1.PROFILE if prepared.profile is None else prepared.profile
    validated = n2l1.prepare_image(prepared.image.segments, profile=profile)
    if validated != prepared.image or any(hashlib.sha256(s.data).hexdigest() != profile['payloads'][s.role]
                                           for s in prepared.image.segments):
        raise ValueError('only exact pinned hardware payloads are admitted')
    if operation not in OPERATIONS:
        raise ValueError('loader operation must be load, go or monitor')
    payload_set = profile['payload_set']
    if (operation, payload_set) not in ACTIONS:
        raise ValueError('the monitor operation requires a monitor payload-set profile')
    if type(baud) is not int or baud not in (profile['uart']['control_baud'], profile['uart']['fast_baud']):
        raise ValueError('explicit loader baud must match the qualified profile control/fast rate')
    if not isinstance(prompt, str) or not 1 <= len(prompt) < 80 or not prompt.isascii() or not prompt.isprintable():
        raise ValueError('explicit printable initial Linux shell prompt required')
    result = {'op': operation, 'profile': profile['id'], 'payload_set': payload_set, 'baud': baud,
              'admission': 'externally-established-loader-ready',
              'whole_seconds': profile['limits']['whole_seconds'],
              'boot_seconds': BOOT_SECONDS, 'prompt': prompt,
              'provenance': json.loads(prepared.provenance_json),
              'segments': [{'role': s.role, 'address': s.address, 'bytes': len(s.data),
                            'sha256': hashlib.sha256(s.data).hexdigest()} for s in prepared.image.segments],
              'action': ACTIONS[(operation, payload_set)].format(console_baud=profile['uart']['console_baud'])}
    if payload_set == 'monitor':
        # The banner must name the loaded bytes: the build digest is recomputable from the image
        # (monitor/HAS.md "Build digest"); bytes without the slot are not a monitor image.
        from . import n2l_monitor_build
        try:
            digest = n2l_monitor_build.build_digest_of(prepared.image.segments[0].data)
        except ValueError as exc:
            raise ValueError('monitor payload is not a monitor image: ' + str(exc)) from None
        result.update(build_digest8=digest[:8], report_seconds=MONITOR_SECONDS, checks=list(report_lib.CHECKS))
    result['confirmation'] = hashlib.sha256(json.dumps(result, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return result


def read_plan(operation, arguments, prompt='# '):
    """`[V2_PROFILE APPROVED_SHA256] BINDING FW KERNEL DTB ROOTFS BAUD LOADER_READY` for a Linux profile
    (the default profile needs no explicit selection), `V2_PROFILE APPROVED_SHA256 BINDING MONITOR BAUD
    LOADER_READY` for a monitor profile; the profile's roles select the shape."""
    profile = None
    if len(arguments) in (len(SHAPES['linux']) + 2, len(SHAPES['monitor']) + 2):
        profile = n2l1.load_profile(arguments[0], approved_sha256=arguments[1])
        if profile['schema'] != 'n2l.console-loader.v2':
            raise ValueError('explicit profile selection requires v2')
        arguments = arguments[2:]
    payload_set = 'linux' if profile is None else profile['payload_set']
    shape = SHAPES[payload_set]
    if len(arguments) != len(shape) or arguments[-1] != 'LOADER_READY':
        raise ValueError('loader requires [V2_PROFILE APPROVED_SHA256] ' + ' '.join(SHAPES['linux']) +
                         ' (Linux payload set) or V2_PROFILE APPROVED_SHA256 ' + ' '.join(SHAPES['monitor']) +
                         ' (monitor payload set), the shape selected by the profile roles; '
                         'LOADER_READY asserts external current loader state, never Linux/unknown discovery')
    if payload_set == 'linux':
        root, firmware, kernel, dtb, rootfs, baud, _ = arguments
        paths = dict(firmware=firmware, kernel=kernel, dtb=dtb, rootfs_provenance_only=rootfs)
    else:
        root, monitor, baud, _ = arguments
        paths = dict(monitor=monitor)
    image, provenance = n2l1.prepare_hardware_image(paths, root, profile=profile)
    prepared = Prepared(image, json.dumps(provenance, sort_keys=True), profile)
    return prepared, plan(prepared, operation, int(baud), prompt)


class Adapter:
    """Positive logical views only; actual partial native write is terminal."""
    def __init__(self, session):
        self.s = session
        self.last = session.clock()

    def check(self, deadline):
        now = self.s.clock()
        self.s._check_stop()
        if not math.isfinite(now) or now < self.last or now >= deadline:
            self.s.fault('loader clock/deadline violation; no further I/O')
        self.last = now
        return now

    def write(self, data, *, deadline):
        self.check(deadline)
        self.s._guest_write_guard()
        piece = data[:128]
        count = self.s.t.write_loader(piece, deadline=deadline)
        if type(count) is int and 0 < count <= len(piece):
            self.s.tx.write(piece[:count]); self.s.tx.flush()
        self.check(deadline)
        if type(count) is not int or count != len(piece) or getattr(self.s.t,'wire_fault',False):
            self.s.fault('short/late loader native write; no retry')
        self.s.event('loader-write', bytes=count)
        return count

    def poll(self, count, *, deadline):
        """One bounded read: retained pending bytes first, else one native read (possibly empty), logged."""
        self.check(deadline)
        if self.s._pending:
            data = self.s._pending[:count]
            self.s._pending = self.s._pending[len(data):]
            return data
        data = self.s.t.read_binary(min(count, 256), deadline=deadline)
        if not isinstance(data, bytes) or len(data) > min(count, 256):
            self.s.fault('invalid loader read')
        self.s._retain(data)
        self.check(deadline)
        return data

    def read(self, count, *, deadline):
        while True:
            data = self.poll(count, deadline=deadline)
            if data:
                return data
            self.sleep(0.001, deadline=deadline)

    def boot_prompt(self, deadline):
        """Chunked passive acquisition; never discard bytes following a candidate prompt."""
        boot = bytearray()
        marker = b'\n' + self.s.prompt
        while True:
            boot.extend(self.read(256, deadline=deadline))
            if len(boot) > 1 << 20:
                self.s.fault('loader boot transcript exceeds cap')
            at = boot.find(marker)
            if at >= 0:
                stop = at + len(marker)
                self.s._pending = bytes(boot[stop:]) + self.s._pending
                if self.s._pending:
                    self.s.fault('bytes after boot prompt retained; no blind synchronization')
                return len(boot)

    def report_lines(self, deadline, publish=None):
        """Passive acquisition of the monitor's report: CR LF lines published as they complete, until
        the REPORT line. A TRAP line, the line/byte cap or the deadline faults with the lines retained
        in the raw log; bytes after REPORT (the idle loop) stay pending, never discarded."""
        buffer, lines = bytearray(), []
        while True:
            if self.s.clock() + 0.01 >= deadline:   # named before the 1 ms poll sleep would trip the guard
                self.s.fault(f'no complete monitor report within {MONITOR_SECONDS} s; {len(lines)} lines retained')
            data = self.poll(256, deadline=deadline)
            if not data:
                self.sleep(0.001, deadline=deadline)
                continue
            buffer.extend(data)
            while b'\n' in buffer:
                raw, _, rest = bytes(buffer).partition(b'\n')
                buffer = bytearray(rest)
                line = raw.decode('ascii', 'replace').rstrip('\r')
                lines.append(line)
                if publish is not None and line:
                    publish(line)
                if line.startswith('TRAP '):
                    self.s.fault('monitor halted: ' + line)
                if report_lib.REPORT.match(line):
                    self.s._pending = bytes(buffer) + self.s._pending
                    if self.s._pending:
                        self.s.event('residual', bytes=len(self.s._pending))
                    return lines
            if len(buffer) > 4096 or len(lines) > report_lib.MAX_LINES:
                self.s.fault('monitor output is not a report; retained')

    def sleep(self, seconds, *, deadline):
        now = self.check(deadline)
        if now + seconds >= deadline:
            self.s.fault('insufficient loader guard budget')
        self.s.sleep(seconds)
        self.check(deadline)

    def set_baud(self, baud, *, deadline):
        self.check(deadline)
        self.s.t.set_baud(baud, deadline=deadline)
        self.check(deadline)
        self.s.status.baud = baud
        self.s.event('loader-baud', baud=baud)


def monitor_report(session, adapter, end, details, publish):
    """After the G ACK of a monitor image — sent at the control rate, see `execute` — the one byte the
    `uart` check echoes, then the report collected and judged by the shared oracle. Mode `monitor` on
    success; FAIL lines are a result, not an exception (the monitor is idling and reported honestly)."""
    report_end = min(end, session.clock() + MONITOR_SECONDS)
    # No host baud change here: the ROM and monitor already share the profile's console rate,
    # selected before G if needed. The ACK, jump, monitor initialization and banner are all
    # received at the rate the host already listens on. The `uart` check waits 20 ms for one byte after
    # the banner; the measured USB ACK latency (~13 ms) makes the echo best-effort, hence informative.
    adapter.write(bytes([report_lib.ECHO_BYTE]), deadline=min(report_end, session.clock() + 2))
    lines = adapter.report_lines(report_end, publish)
    try:
        parsed = report_lib.parse(lines, expected_digest8=details['build_digest8'])
    except ValueError as exc:
        session.fault('monitor report rejected: ' + str(exc))
    session.status.mode = 'monitor'
    session.event('mode', mode='monitor', proof='MONITOR banner of the loaded digest and a recomputed REPORT digest',
                  ok=parsed['ok'], failed=parsed['failed'], report_sha256=parsed['report_sha256'], echo=parsed['echo'])
    return {'report': parsed, 'report_lines': [line for line in lines if line], 'summary': report_lib.summary_text(parsed)}


def execute(session, prepared, operation, baud, *, confirmation, loader_ready, publish=None):
    """One explicitly admitted transaction; load never executes, go never writes an image, monitor
    (monitor payload set only) writes, verifies and enters in one transaction."""
    details = plan(prepared, operation, baud, session.prompt.decode('ascii'))
    if loader_ready is not True or confirmation != details['confirmation']:
        raise ValueError('external loader-ready admission and exact plan confirmation required')
    if any(not callable(getattr(session.t, name, None)) for name in ('write_loader', 'read_binary', 'set_baud')):
        raise ValueError('transport lacks bounded same-owner loader operations')
    profile = n2l1.PROFILE if prepared.profile is None else prepared.profile

    def operation_body():
        if session.status.mode not in ('unknown', 'loader'):
            raise ValueError('loader admission refused outside unknown/loader mode; never overwrite Linux '
                             '(after a monitor run the boot ROM is gone: reset or reprogram first)')
        if session._pending:
            raise ValueError('unconsumed bytes forbid loader admission; do not discard to probe')
        adapter = Adapter(session)
        started = adapter.last
        end = started + details['whole_seconds']
        codec = n2l1.N2L1(prepared.image, adapter, clock=session.clock, deadline=end, profile=profile)
        try:
            # Explicit current target baud is authority; host baud selection is not a probe.
            adapter.set_baud(baud, deadline=min(end, adapter.last + 2))
            session.status.mode = 'loader-identifying'
            codec.identify(baud)
            session.status.mode = 'loader'
            session.status.identity = {'kind':'protocol', 'protocol':'N2L1',
                                       'note':'hardware binding is retained provenance, not a live identity query'}
            if baud != profile['uart']['fast_baud']:
                codec.switch_to_500k(set_baud=adapter.set_baud, sleep=adapter.sleep)
            result = codec.verify_existing() if operation == 'go' else codec.load_verified()
            session.event('loader-image-verified', **result)
            if operation == 'load':
                return dict(details, **result, mode='loader', entry_sent=False)
            if details['payload_set'] == 'monitor':
                # The monitor banner follows G immediately: establish its declared rate first.
                # The admitted policies have console == control; 500k needs no B roundtrip.
                if profile['uart']['console_baud'] != profile['uart']['fast_baud']:
                    codec.switch_to_control(set_baud=adapter.set_baud, sleep=adapter.sleep)
            codec.go()
            session.status.mode = 'boot-pending'
            session.event('mode', mode='boot-pending')
            if details['payload_set'] == 'monitor':
                report = monitor_report(session, adapter, end, details, publish)
                return dict(details, **result, **report, mode='monitor', entry_sent=True,
                            seconds=session.clock() - started)
            boot_end = min(end, session.clock() + BOOT_SECONDS)
            if session.t.baudrate != profile['uart']['console_baud']:
                adapter.set_baud(profile['uart']['console_baud'], deadline=min(boot_end, session.clock() + 2))
            # Observe only: no shell command until a complete prompt at a line boundary.
            boot_bytes = adapter.boot_prompt(boot_end)
            adapter.check(boot_end)
            remaining = min(5, boot_end - session.clock())
            if remaining <= 0 or session._command(':', 'sync', remaining) != b'':
                session.fault('post-G strict Linux synchronization failed')
            adapter.check(boot_end)
            session.status.mode = 'linux'
            session.event('mode', mode='linux', proof='post-G prompt and exact sync')
            return dict(details, **result, mode='linux', entry_sent=True, boot_bytes=boot_bytes)
        except BaseException:
            codec.poison()
            session.status.mode = 'unknown'
            raise
    return session._operation(operation_body, invalidate_bridge=True)
