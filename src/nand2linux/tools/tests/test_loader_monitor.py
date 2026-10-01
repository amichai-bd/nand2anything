"""Monitor payload set of the N2L1 loader: profile shape admission, the argument shapes selected by
the profile roles, the codec's `G <monitor> 0`, and the Session transaction (load, G, UART report) against
the fake peer with a canned monitor report. Pure Python; no port, toolchain or board. The Linux shape's
own tests (test_n2l1, test_n2l_console_loader, test_loader_replay_binding) stay the Linux oracle."""
import copy
import hashlib
import io
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.nand2linux.tools import n2l1 as n, n2l_console as core, n2l_console_loader as loader
from src.nand2linux.tools import n2l_monitor_build as mb, n2l_monitor_report as rep
from src.nand2linux.tools.tests import test_n2l1 as linux_tests
from src.nand2linux.tools.tests import test_loader_replay_binding as replay_tests
from src.nand2linux.tools.tests.test_n2l_console_loader import Transport
from src.nand2linux.tools.tests.test_n2l_console import PROMPT

FIRMWARE, FIRMWARE_END = 0x80200000, 0x80400000
NO_DTB = 0
MONITOR_BAUD, CONTROL_DIVISOR = 115200, 108   # the monitor's console rate; the ROM's truncated divisor for it


def digest(data):
    return hashlib.sha256(data).hexdigest()


def monitor_image(filler=b'\x13\x00\x00\x00' * 8):
    """A small image with the digest slot, patched exactly as the build tool ships it: (bytes, build digest)."""
    return mb.embed_digest(filler + mb.DIGEST_MARKER + mb.DIGEST_PLACEHOLDER + b'\0\0' + filler)


def canned_report(digest8, *, echo=True, fail=(), trap=None, tail=b''):
    """What the monitor prints after the ROM jumps: CR LF lines, the report (monitor/HAS.md), then `tail`."""
    banner = f'MONITOR 1 {digest8}'
    if trap:
        return ''.join(l + '\r\n' for l in ('', banner, trap)).encode()
    checks = [f"{name} {'FAIL' if name in fail else 'PASS'} key=1" for name in rep.CHECKS]
    summary = f'SUMMARY pass={len(rep.CHECKS) - len(fail)} fail={len(fail)}'
    report = 'REPORT ' + rep.report_digest([banner, *checks, summary])
    lines = ['', banner, *([chr(rep.ECHO_BYTE)] if echo else []), *checks, summary, report]
    return ''.join(l + '\r\n' for l in lines).encode() + tail


def monitor_profile_value(image_sha256, **edits):
    """A v2 monitor profile that shares the default profile's hardware block (no binding files needed to load it)."""
    value = json.loads(n.CONFIG.read_text())
    value['layout_sha256'] = digest(n.n2l_boot.MAP.read_bytes())
    value.update(schema='n2l.console-loader.v2', id='synthetic-monitor', roles=['monitor'], entry_role='monitor',
                 dtb_role=None, payloads={'monitor': image_sha256})
    value['hardware'].update(replay_sha256='0' * 64, fit_sha256='0' * 64)
    value['provenance']['qualified_protocol']['path'] = value['provenance']['current_protocol']['path']
    value['binding'] = dict(project='project', snapshot='project/inputs.json', record='acceptance-run-record.json',
                            replay='replay.json', fit='fit.json')
    value.update(edits)
    return value


class MonitorPeer(linux_tests.Peer):
    """The fake ROM until G, then the monitor: bytes written after G are the monitor's UART input."""
    def __init__(self, clock, report=b'', **kw):
        super().__init__(clock, **kw)
        self.go = (FIRMWARE, NO_DTB)
        self.report = report
        self.banner_baud = MONITOR_BAUD
        self.uart_in = bytearray()
        self.entered = False

    def _dispatch(self):
        if self.entered:
            self.uart_in.extend(self.pending); self.pending.clear(); return
        super()._dispatch()
        if self.commands and self.commands[-1][0] == 'G' and not self.entered:
            self.entered = True
            self.monitor_rate = self.banner_baud        # independent of ROM/host rate
            self.rx.extend(self.report)
            self.monitor_rate = None


class TaggedRx(bytearray):
    """The peer's rx stream with every emitted segment tagged by the baud it left the board at."""
    def __init__(self, peer):
        super().__init__()
        self.peer = peer

    def extend(self, data):
        super().extend(data)
        if data:   # received iff the host listened at the sender's rate when the bytes left the board
            self.peer.tags.append([len(data), (self.peer.monitor_rate or self.peer.baud) == self.peer.host_baud])


class BaudPeer(MonitorPeer):
    """Baud-aware wire model: a byte reaches the host only if the host listened at the sender's rate when
    it was sent; bytes at another rate are framing garbage and are dropped (never delivered later, even
    after the host changes its rate)."""
    def __init__(self, clock, report=b'', **kw):
        super().__init__(clock, report, **kw)
        self.monitor_rate = None
        self.tags = []
        self.rx = TaggedRx(self)
        self.host_baud = 115200
        self.dropped = bytearray()

    def read(self, count, *, deadline):
        data = super().read(count, deadline=deadline)
        kept, at = bytearray(), 0
        remaining = len(data)
        while remaining:
            size, received = self.tags[0]
            take = min(size, remaining)
            (kept if received else self.dropped).extend(data[at:at + take])
            at += take; remaining -= take; self.tags[0][0] -= take
            if self.tags[0][0] == 0:
                self.tags.pop(0)
        return bytes(kept)


class BaudTransport(Transport):
    """The console-side fake transport over a BaudPeer: the host's baud choice is what the peer models."""
    def __init__(self, clock, report=b''):
        super().__init__(clock)
        self.peer = BaudPeer(clock, report)

    def set_baud(self, baud, *, deadline):
        super().set_baud(baud, deadline=deadline)
        self.peer.host_baud = baud


class ProfileShapeTests(unittest.TestCase):
    def setUp(self):
        (n.ROOT / 'workdir').mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=n.ROOT / 'workdir'); self.addCleanup(self.tmp.cleanup)
        self.image, self.build_digest = monitor_image()

    def load(self, value, approved=True):
        path = Path(self.tmp.name) / 'profile.json'
        path.write_text(json.dumps(value))
        return n.load_profile(path, approved_sha256=digest(path.read_bytes()) if approved else None)

    def test_monitor_shape_is_admitted_with_the_firmware_window_reservation(self):
        profile = self.load(monitor_profile_value(digest(self.image)))
        self.assertEqual((profile['payload_set'], profile['roles'], profile['entry_role'], profile['dtb_role']),
                         ('monitor', ('monitor',), 'monitor', None))
        self.assertEqual(dict(profile['reservations']), {'monitor': (FIRMWARE, FIRMWARE_END)})
        self.assertEqual(set(profile['payloads']), {'monitor'})
        regions = n.n2l_boot.pinned_layout()
        self.assertEqual((regions['firmware']['base'], regions['firmware']['size']), (FIRMWARE, FIRMWARE_END - FIRMWARE))
        self.assertEqual(n.PROFILE['payload_set'], 'linux')                 # the default profile is unchanged
        self.assertEqual(n.PROFILE['roles'], ('firmware', 'kernel', 'dtb'))
        with self.assertRaises(TypeError):
            profile['roles'] = ['monitor']

    def test_other_shapes_are_refused(self):
        sha = digest(self.image)
        cases = {
            'monitor plus kernel': dict(roles=['monitor', 'kernel'], payloads={'monitor': sha, 'kernel': sha}),
            'monitor with rootfs provenance': dict(payloads={'monitor': sha, 'rootfs_provenance_only': sha}),
            'monitor with a dtb role': dict(dtb_role='dtb'),
            'monitor entered at firmware': dict(entry_role='firmware'),
            'single kernel': dict(roles=['kernel'], entry_role='kernel', payloads={'kernel': sha}),
            'single firmware': dict(roles=['firmware'], entry_role='firmware', payloads={'firmware': sha}),
            'monitor payload missing': dict(payloads={}),
            'monitor wire policy changed': dict(limits={**json.loads(n.CONFIG.read_text())['limits'], 'chunk_bytes': 8}),
            'monitor with authorization': dict(authorization=True),
        }
        for name, edits in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.load(monitor_profile_value(sha, **edits))
        linux = json.loads(n.CONFIG.read_text())
        for name, edits in {'linux with a monitor payload': dict(payloads={**linux['payloads'], 'monitor': sha}),
                            'linux without a dtb role': dict(dtb_role=None),
                            'linux roles entered at monitor': dict(entry_role='monitor')}.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                value = copy.deepcopy(linux); value.update(edits)
                self.load(value, approved=False)
        with self.subTest(name='monitor as v1'), self.assertRaises(ValueError):
            value = monitor_profile_value(sha, schema='n2l.console-loader.v1')
            for key in ('replay_sha256', 'fit_sha256'):
                value['hardware'].pop(key)
            value.pop('binding')
            self.load(value, approved=False)
        for bad in ('workspace', 'ram'):
            regions = n.n2l_boot.pinned_layout()
            if bad == 'workspace':
                regions['firmware']['base'] = regions['n2l_data']['base']
            else:
                regions['firmware']['base'] = 1 << 32
            with self.subTest(name=bad), patch.object(n.n2l_boot, 'pinned_layout', return_value=regions), self.assertRaises(ValueError):
                self.load(monitor_profile_value(sha))

    def test_prepare_image_and_codec_send_G_monitor_zero(self):
        profile = self.load(monitor_profile_value(digest(self.image)))
        rows = [n.Segment('monitor', FIRMWARE, self.image, digest(self.image))]
        image = n.prepare_image(rows, profile=profile)
        self.assertEqual((image.segments[0].role, image.segments[0].address, image.padded_bytes), ('monitor', FIRMWARE, len(self.image)))
        for bad in ([], rows + rows, [n.Segment('firmware', FIRMWARE, self.image, digest(self.image))],
                    [n.Segment('monitor', FIRMWARE + 4, self.image, digest(self.image))],
                    [n.Segment('monitor', FIRMWARE, bytes(FIRMWARE_END - FIRMWARE + 1), digest(bytes(FIRMWARE_END - FIRMWARE + 1)))]):
            with self.assertRaises(ValueError):
                n.prepare_image(bad, profile=profile)
        with self.assertRaises(ValueError):
            n.prepare_image(rows)                                   # the default (Linux) profile refuses a monitor segment
        with self.assertRaises(ValueError):
            n.prepare_image(linux_tests.image().segments, profile=profile)   # and the monitor profile refuses the Linux three
        clock = linux_tests.Clock(); peer = MonitorPeer(clock)
        codec = n.N2L1(image, peer, clock=clock, deadline=1000, profile=profile)
        codec.ping(); codec.switch_to_500k(set_baud=clock.baud, sleep=clock.sleep)
        result = codec.load_verified()
        self.assertEqual(result['verified_bytes'], len(self.image))
        codec.go()
        self.assertEqual([row[0] for row in peer.commands], list('PBPWRG'))
        self.assertEqual(peer.commands[-1][3], b'G' + struct.pack('<II', FIRMWARE, NO_DTB))
        self.assertEqual(bytes(peer.memory[FIRMWARE + i] for i in range(len(self.image))), self.image)
        self.assertEqual(codec.state, 'boot-pending')
        with self.assertRaises(ValueError):
            n.N2L1(image, MonitorPeer(clock), clock=clock, deadline=1000)   # the default profile refuses the monitor image


class ReadPlanShapeTests(unittest.TestCase):
    """The argument shapes against a complete synthetic replay binding (the same fixture the Linux v2 tests use)."""
    def setUp(self):
        self.fixture = replay_tests.ReplayBindingTests('test_positive_immutable_distinct_profile_and_original_failure_retained')
        self.fixture.setUp(); self.addCleanup(self.fixture.doCleanups)
        self.root = self.fixture.root
        self.image, self.build_digest = monitor_image()
        self.bin = self.root / 'monitor.bin'; self.bin.write_bytes(self.image)
        self.linux_value = copy.deepcopy(self.fixture.value)

    def monitor_profile(self):
        self.fixture.value = copy.deepcopy(self.linux_value)
        self.fixture.value.update(id='synthetic-monitor', roles=['monitor'], entry_role='monitor', dtb_role=None,
                                  payloads={'monitor': digest(self.image)})
        self.fixture.save()
        return str(self.fixture.profile_path), digest(self.fixture.profile_path.read_bytes())

    def test_monitor_profile_selects_the_monitor_shape(self):
        profile, sha = self.monitor_profile()
        args = [profile, sha, str(self.root), str(self.bin), '115200', 'LOADER_READY']
        before = n.PROFILE
        prepared, plan = loader.read_plan('monitor', args)
        self.assertIs(n.PROFILE, before)
        self.assertEqual((plan['op'], plan['payload_set'], plan['build_digest8'], plan['action'], plan['checks']),
                         ('monitor', 'monitor', self.build_digest[:8], 'write-and-readback-then-B-115200-one-G-and-monitor-report', list(rep.CHECKS)))
        self.assertEqual(plan['segments'], [{'role': 'monitor', 'address': FIRMWARE, 'bytes': len(self.image), 'sha256': digest(self.image)}])
        self.assertEqual(plan['provenance']['artifacts'], {'monitor': {'sha256': digest(self.image), 'bytes': len(self.image)}})
        self.assertEqual(plan['provenance']['binding']['profile_sha256'], sha)
        self.assertEqual(loader.read_plan('load', args)[1]['action'], 'write-and-readback-only')
        self.assertEqual(loader.read_plan('go', args)[1]['action'], 'full-readback-then-B-115200-one-G-and-monitor-report')
        self.assertNotEqual(loader.read_plan('load', args)[1]['confirmation'], plan['confirmation'])
        # Wrong shapes for this profile, wrong bytes, no profile, a Linux profile for /monitor
        linux_shape = [profile, sha, str(self.root), str(self.bin), str(self.bin), str(self.bin), str(self.bin), '115200', 'LOADER_READY']
        for name, bad in {'linux shape with monitor profile': ('monitor', linux_shape),
                          'monitor shape without profile': ('monitor', args[2:]),
                          'missing LOADER_READY': ('monitor', args[:-1] + ['READY']),
                          'bad baud': ('monitor', args[:4] + ['9600', 'LOADER_READY'])}.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                loader.read_plan(*bad)
        (self.root / 'other.bin').write_bytes(b'\x13\0\0\0' * 4)
        with self.assertRaises(ValueError):
            loader.read_plan('monitor', [profile, sha, str(self.root), str(self.root / 'other.bin'), '115200', 'LOADER_READY'])
        self.fixture.value = copy.deepcopy(self.linux_value); self.fixture.save()
        linux_sha = digest(self.fixture.profile_path.read_bytes())
        with self.assertRaises(ValueError):    # a Linux profile cannot take the monitor shape or the monitor op
            loader.read_plan('load', [str(self.fixture.profile_path), linux_sha, str(self.root), str(self.bin), '115200', 'LOADER_READY'])
        paths = {}
        for role in ('firmware', 'kernel', 'dtb', 'rootfs_provenance_only'):
            p = self.root / role; p.write_bytes(role.encode()); paths[role] = str(p)
            self.fixture.value['payloads'][role] = digest(p.read_bytes())
        self.fixture.save(); linux_sha = digest(self.fixture.profile_path.read_bytes())
        linux_args = [str(self.fixture.profile_path), linux_sha, str(self.root), paths['firmware'], paths['kernel'], paths['dtb'],
                      paths['rootfs_provenance_only'], '115200', 'LOADER_READY']
        self.assertEqual(loader.read_plan('load', linux_args)[1]['payload_set'], 'linux')
        with self.assertRaises(ValueError):
            loader.read_plan('monitor', linux_args)

    def test_monitor_payload_without_digest_slot_is_refused(self):
        plain = self.root / 'plain.bin'; plain.write_bytes(b'\x13\0\0\0' * 16)
        self.fixture.value = copy.deepcopy(self.linux_value)
        self.fixture.value.update(id='synthetic-monitor', roles=['monitor'], entry_role='monitor', dtb_role=None,
                                  payloads={'monitor': digest(plain.read_bytes())})
        self.fixture.save()
        sha = digest(self.fixture.profile_path.read_bytes())
        with self.assertRaisesRegex(ValueError, 'not a monitor image'):
            loader.read_plan('monitor', [str(self.fixture.profile_path), sha, str(self.root), str(plain), '115200', 'LOADER_READY'])


class MonitorSessionTests(unittest.TestCase):
    """The Session transaction on the fake wire: load, one G with dtb 0, 115200 hand-over, the echo byte, the report."""
    def setUp(self):
        (n.ROOT / 'workdir').mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=n.ROOT / 'workdir'); self.addCleanup(self.tmp.cleanup)
        self.image, self.build_digest = monitor_image()
        path = Path(self.tmp.name) / 'profile.json'
        path.write_text(json.dumps(monitor_profile_value(digest(self.image))))
        self.profile = n.load_profile(path, approved_sha256=digest(path.read_bytes()))
        self.img = n.prepare_image([n.Segment('monitor', FIRMWARE, self.image, digest(self.image))], profile=self.profile)
        self.prepared = loader.Prepared(self.img, '{}', self.profile)
        self.clock = linux_tests.Clock()
        self.t = BaudTransport(self.clock, canned_report(self.build_digest[:8]))
        self.rx, self.tx, self.events = io.BytesIO(), io.BytesIO(), io.BytesIO()
        self.s = core.Session(self.t, rx=self.rx, tx=self.tx, events=self.events, clock=self.clock,
                              sleep=lambda seconds: setattr(self.clock, 'now', self.clock.now + seconds), prompt=PROMPT)
        self.published = []

    def run_op(self, op='monitor', baud=115200):
        plan = loader.plan(self.prepared, op, baud, PROMPT.decode())
        return self.s.loader(self.prepared, op, baud, confirmation=plan['confirmation'], loader_ready=True,
                             publish=self.published.append)

    def preload(self):
        self.t.peer.memory.update((FIRMWARE + i, b) for i, b in enumerate(self.image))

    def test_current_monitor_banner_500k_requires_no_B_or_post_G_rate_change(self):
        profile = dict(self.profile, uart=n.current_uart(), control_divisor=25)
        self.prepared = loader.Prepared(self.img, '{}', profile)
        self.t.peer.baud = self.t.peer.host_baud = self.t.peer.banner_baud = 500000
        self.t.baudrate = self.s.status.baud = 500000
        result = self.run_op('monitor', 500000)
        self.assertEqual(result['mode'], 'monitor')
        self.assertEqual(self.t.bauds, [500000])
        self.assertEqual(self.t.peer.go_baud, 500000)
        self.assertEqual(bytes(self.t.peer.dropped), b'')
        self.assertNotIn('B', [row[0] for row in self.t.peer.commands])
        self.assertTrue(result['report']['ok'])

    def test_monitor_transaction_load_G_115200_echo_and_report(self):
        result = self.run_op()
        self.assertEqual((result['mode'], result['entry_sent'], result['payload_set']), ('monitor', True, 'monitor'))
        self.assertEqual(self.s.status.mode, 'monitor'); self.assertEqual(self.s.status.health, 'ok')
        self.assertEqual([row[0] for row in self.t.peer.commands], list('PBPWRBPG'))   # ... B 108 P before the one G
        self.assertEqual(self.t.peer.commands[5][3], b'B' + struct.pack('<H', CONTROL_DIVISOR))
        self.assertEqual(self.t.peer.commands[-1][3], b'G' + struct.pack('<II', FIRMWARE, NO_DTB))
        self.assertEqual(self.t.bauds, [115200, 500000, 115200])                 # control, fast load, back to control before G
        self.assertEqual((self.t.peer.go_baud, self.t.peer.host_baud), (115200, 115200))   # G, ACK, jump and banner all at 115200
        self.assertEqual(bytes(self.t.peer.dropped), b'')                          # nothing was on the wire at a foreign rate
        events = [json.loads(line) for line in self.events.getvalue().splitlines()]
        kinds = [e['kind'] for e in events]
        self.assertLess(max(i for i, k in enumerate(kinds) if k == 'loader-baud'), kinds.index('mode'))   # no baud change after G
        self.assertEqual(bytes(self.t.peer.uart_in), bytes([rep.ECHO_BYTE]))      # the one byte the uart check echoes
        report = result['report']
        self.assertTrue(report['ok'] and report['echo']); self.assertEqual(report['digest8'], self.build_digest[:8])
        self.assertEqual(result['summary'], f'9/9 PASS {self.build_digest[:8]}')
        self.assertEqual(result['report_lines'][0], f'MONITOR 1 {self.build_digest[:8]}')
        self.assertEqual(result['report_lines'][1], chr(rep.ECHO_BYTE))
        self.assertEqual(self.published, result['report_lines'])
        self.assertGreater(result['seconds'], 0)
        self.assertTrue(self.rx.getvalue().endswith(b'\r\n'))
        self.assertEqual(self.s._pending, b'')
        modes = [e for e in events if e['kind'] == 'mode']
        self.assertEqual([e['mode'] for e in modes], ['boot-pending', 'monitor']); self.assertTrue(modes[-1]['ok'])
        # Monitor mode: a Linux sync refuses (and latches the fault like every wrong-mode operation) without a byte
        tx_before = bytes(self.t.peer.tx) + bytes(self.t.peer.uart_in)
        with self.assertRaisesRegex(core.WrongMode, 'boot ROM is gone'): self.s.sync_linux()
        self.assertEqual(bytes(self.t.peer.tx) + bytes(self.t.peer.uart_in), tx_before)
        self.assertEqual(self.t.shell.writes, [])
        self.assertEqual(self.s.status.mode, 'monitor')

    def test_monitor_mode_refuses_exec_and_a_new_loader_admission(self):
        """After a monitor run the ROM is gone: exec is wrong-mode and /load, /go, /monitor refuse before P."""
        for op in ('exec', 'load', 'go', 'monitor'):
            with self.subTest(op=op):
                self.setUp()
                self.s.status.mode = 'monitor'
                if op == 'exec':
                    with self.assertRaises(core.WrongMode): self.s.exec('pwd')
                else:
                    with self.assertRaisesRegex(core.ConsoleError, 'boot ROM is gone'): self.run_op(op)
                self.assertEqual(bytes(self.t.peer.tx), b''); self.assertEqual(self.t.shell.writes, []); self.assertEqual(self.t.bauds, [])

    def test_go_on_a_monitor_profile_reads_back_then_reports(self):
        self.preload()
        self.t.peer.baud = 500000                     # the ROM already runs at the fast rate (continuity lost after a load)
        result = self.run_op('go', 500000)
        ops = [row[0] for row in self.t.peer.commands]
        self.assertEqual((ops[0], ops[-4:], ops.count('G'), ops.count('B')), ('P', ['R', 'B', 'P', 'G'], 1, 1))
        self.assertNotIn('W', ops); self.assertNotIn('Z', ops)
        self.assertEqual((result['mode'], result['action']), ('monitor', 'full-readback-then-B-115200-one-G-and-monitor-report'))
        self.assertEqual(self.t.bauds, [500000, 115200]); self.assertEqual(self.t.peer.go_baud, 115200)

    def test_load_only_never_enters(self):
        result = self.run_op('load')
        self.assertEqual((result['mode'], result['entry_sent'], self.s.status.mode), ('loader', False, 'loader'))
        self.assertNotIn('G', [row[0] for row in self.t.peer.commands]); self.assertEqual(self.published, [])

    def test_fail_lines_are_a_result_and_missing_echo_is_reported(self):
        self.t.peer.report = canned_report(self.build_digest[:8], echo=False, fail=('sdram', 'clint'))
        result = self.run_op()
        self.assertEqual((result['mode'], self.s.status.mode, self.s.status.health), ('monitor', 'monitor', 'ok'))
        self.assertFalse(result['report']['ok']); self.assertFalse(result['report']['echo'])
        self.assertEqual(result['report']['failed'], ['sdram', 'clint'])
        self.assertEqual(result['summary'], f'2 FAIL: sdram, clint {self.build_digest[:8]}')

    def test_idle_bytes_after_REPORT_stay_pending(self):
        self.t.peer.report = canned_report(self.build_digest[:8], tail=b'k\r\nKEY 01c\r\n')
        result = self.run_op()
        self.assertTrue(result['report']['ok']); self.assertEqual(self.s._pending, b'k\r\nKEY 01c\r\n')

    def test_wrong_banner_trap_and_silence_fault_without_retry(self):
        for name, report in (('foreign digest', canned_report('deadbeef')),
                             ('trap', canned_report(self.build_digest[:8], trap='TRAP cause=5 epc=80200040 tval=20000000')),
                             ('not a report', b'garbage\r\n' * 100),
                             ('silence', b'')):
            with self.subTest(name=name):
                self.setUp()
                self.t.peer.report = report
                with self.assertRaises(core.ConsoleError):
                    self.run_op()
                self.assertEqual([row[0] for row in self.t.peer.commands].count('G'), 1)
                self.assertEqual((self.s.status.mode, self.s.status.health), ('unknown', 'faulted'))
                self.assertEqual(bytes(self.t.peer.uart_in), bytes([rep.ECHO_BYTE]))   # one echo byte, never a retry
                if name == 'trap':
                    self.assertIn('monitor halted', self.s.status.fault)
                if name == 'silence':
                    self.assertIn('no complete monitor report within', self.s.status.fault)
                    self.assertGreaterEqual(self.clock.now, 10 + loader.MONITOR_SECONDS)

    def test_baud_model_a_host_switch_after_G_loses_the_banner_and_B_108_before_G_keeps_it(self):
        """The codec alone: the ROM ACKs G and jumps at 500 kbaud, the monitor prints
        its banner at 115200 within microseconds; a host that changes baud only after the ACK never receives
        those bytes (they are garbage at 500 k and gone by the time the host listens at 115200). Returning
        the ROM to 115200 with B before G delivers every byte."""
        def flow(peer, *, control_before_go):
            clock = peer.clock
            set_baud = lambda baud, *, deadline: setattr(peer, 'host_baud', baud)
            codec = n.N2L1(self.img, peer, clock=clock, deadline=1000, profile=self.profile)
            codec.identify(115200); codec.switch_to_500k(set_baud=set_baud, sleep=clock.sleep)
            codec.load_verified()
            if control_before_go:
                codec.switch_to_control(set_baud=set_baud, sleep=clock.sleep)
            codec.go()                                   # the G ACK arrives at the host's current rate
            peer.host_baud = 115200                      # the (old) post-G host switch, or a no-op
            got = bytearray()
            while peer.rx:
                got.extend(peer.read(256, deadline=1000))
            return codec, bytes(got)
        report = canned_report(self.build_digest[:8])
        old = BaudPeer(linux_tests.Clock(), report)
        codec, got = flow(old, control_before_go=False)
        self.assertEqual((codec.state, old.go_baud), ('boot-pending', 500000))
        self.assertEqual(got, b'')                                          # the whole report was garbage at 500 k
        self.assertEqual(bytes(old.dropped), report)
        self.assertNotIn(b'MONITOR', got)
        new = BaudPeer(linux_tests.Clock(), report)
        codec, got = flow(new, control_before_go=True)
        self.assertEqual((codec.state, new.go_baud), ('boot-pending', 115200))
        self.assertEqual(got, report)                                       # banner first, nothing dropped
        self.assertTrue(got.startswith(b'\r\nMONITOR 1 ' + self.build_digest[:8].encode()))
        self.assertEqual(bytes(new.dropped), b'')
        self.assertEqual([row[0] for row in new.commands], list('PBPWRBPG'))
        self.assertEqual(new.commands[5][3], b'B' + struct.pack('<H', CONTROL_DIVISOR))
        self.assertEqual(self.profile['control_divisor'], CONTROL_DIVISOR)
        with self.assertRaises(n.Error):
            codec.switch_to_control(set_baud=lambda *a, **k: None, sleep=new.clock.sleep)   # only from `verified`

    def test_monitor_operation_needs_a_monitor_profile_and_linux_plans_are_unchanged(self):
        linux = loader.Prepared(linux_tests.image(), '{}')
        payloads = {s.role: s.sha256 for s in linux.image.segments}
        with patch.object(n, 'PROFILE', dict(n.PROFILE, payloads=payloads)):
            with self.assertRaises(ValueError):
                loader.plan(linux, 'monitor', 115200, PROMPT.decode())
            plan = loader.plan(linux, 'go', 115200, PROMPT.decode())
        self.assertEqual((plan['payload_set'], plan['action']), ('linux', 'full-readback-then-one-G-and-Linux-sync'))
        self.assertNotIn('build_digest8', plan)
        with self.assertRaises(ValueError):
            loader.plan(self.prepared, 'load', 9600, PROMPT.decode())


if __name__ == '__main__':
    unittest.main()
