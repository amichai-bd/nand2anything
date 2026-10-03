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
from src.nand2linux.tools.tests import loader_profile_fixture as fixture
from src.nand2linux.tools.tests.test_n2l_console_loader import Transport
from src.nand2linux.tools.tests.test_n2l_console import PROMPT

FIRMWARE, FIRMWARE_END = 0x80200000, 0x80400000
NO_DTB = 0
MONITOR_BAUD = 500000    # the one loader and monitor console rate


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
    """A synthetic v2 monitor profile (no binding files needed to load it)."""
    value = fixture.value('monitor')
    value.update(id='synthetic-monitor', payloads={'monitor': image_sha256})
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
            self.go_time = self.clock.now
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
        self.host_baud = 500000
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
            'monitor wire policy changed': dict(limits={**n.current_limits(), 'chunk_bytes': 8}),
            'monitor with authorization': dict(authorization=True),
        }
        for name, edits in cases.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.load(monitor_profile_value(sha, **edits))
        linux = fixture.value()
        for name, edits in {'linux with a monitor payload': dict(payloads={**linux['payloads'], 'monitor': sha}),
                            'linux without a dtb role': dict(dtb_role=None),
                            'linux roles entered at monitor': dict(entry_role='monitor')}.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                value = copy.deepcopy(linux); value.update(edits)
                self.load(value)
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
            n.prepare_image(rows, profile=fixture.PROFILE)          # a Linux profile refuses a monitor segment
        with self.assertRaises(ValueError):
            n.prepare_image(linux_tests.image().segments, profile=profile)   # and the monitor profile refuses the Linux three
        with self.assertRaisesRegex(ValueError, 'approved'):
            n.prepare_image(rows)                                   # there is no default profile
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
            n.N2L1(image, MonitorPeer(clock), clock=clock, deadline=1000, profile=fixture.PROFILE)   # a Linux profile refuses it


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
        args = [profile, sha, str(self.root), str(self.bin), '500000', 'LOADER_READY']
        prepared, plan = loader.read_plan('monitor', args)
        self.assertEqual((plan['op'], plan['payload_set'], plan['build_digest8'], plan['action'], plan['checks']),
                         ('monitor', 'monitor', self.build_digest[:8], 'write-and-readback-then-B-500000-one-G-and-monitor-report', list(rep.CHECKS)))
        self.assertEqual(plan['segments'], [{'role': 'monitor', 'address': FIRMWARE, 'bytes': len(self.image), 'sha256': digest(self.image)}])
        self.assertEqual(plan['provenance']['artifacts'], {'monitor': {'sha256': digest(self.image), 'bytes': len(self.image)}})
        self.assertEqual(plan['provenance']['binding']['profile_sha256'], sha)
        self.assertEqual(loader.read_plan('load', args)[1]['action'], 'write-and-readback-only')
        self.assertEqual(loader.read_plan('go', args)[1]['action'], 'full-readback-then-B-500000-one-G-and-monitor-report')
        self.assertNotEqual(loader.read_plan('load', args)[1]['confirmation'], plan['confirmation'])
        # Wrong shapes for this profile, wrong bytes, no profile, a Linux profile for /monitor
        linux_shape = [profile, sha, str(self.root), str(self.bin), str(self.bin), str(self.bin), str(self.bin), '500000', 'LOADER_READY']
        for name, bad in {'linux shape with monitor profile': ('monitor', linux_shape),
                          'monitor shape without profile': ('monitor', args[2:]),
                          'missing LOADER_READY': ('monitor', args[:-1] + ['READY']),
                          'bad baud': ('monitor', args[:4] + ['9600', 'LOADER_READY'])}.items():
            with self.subTest(name=name), self.assertRaises(ValueError):
                loader.read_plan(*bad)
        (self.root / 'other.bin').write_bytes(b'\x13\0\0\0' * 4)
        with self.assertRaises(ValueError):
            loader.read_plan('monitor', [profile, sha, str(self.root), str(self.root / 'other.bin'), '500000', 'LOADER_READY'])
        self.fixture.value = copy.deepcopy(self.linux_value); self.fixture.save()
        linux_sha = digest(self.fixture.profile_path.read_bytes())
        with self.assertRaises(ValueError):    # a Linux profile cannot take the monitor shape or the monitor op
            loader.read_plan('load', [str(self.fixture.profile_path), linux_sha, str(self.root), str(self.bin), '500000', 'LOADER_READY'])
        paths = {}
        dtb = (self.root / 'project/boot/nand2linux.dtb').read_bytes()   # the DTB the bound boot build produced
        for role in ('firmware', 'kernel', 'dtb', 'rootfs_provenance_only'):
            p = self.root / role; p.write_bytes(dtb if role == 'dtb' else role.encode()); paths[role] = str(p)
            self.fixture.value['payloads'][role] = digest(p.read_bytes())
        self.fixture.save(); linux_sha = digest(self.fixture.profile_path.read_bytes())
        linux_args = [str(self.fixture.profile_path), linux_sha, str(self.root), paths['firmware'], paths['kernel'], paths['dtb'],
                      paths['rootfs_provenance_only'], '500000', 'LOADER_READY']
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
            loader.read_plan('monitor', [str(self.fixture.profile_path), sha, str(self.root), str(plain), '500000', 'LOADER_READY'])


class MonitorSessionTests(unittest.TestCase):
    """The Session transaction on the fake wire: load, one G with dtb 0 at the single loader rate, the echo byte, the report."""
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
        # One rate end to end: ROM, host and monitor banner all at the current 500000 contract.
        self.t.peer.baud = self.t.peer.host_baud = self.t.peer.banner_baud = MONITOR_BAUD
        self.t.baudrate = self.s.status.baud = MONITOR_BAUD
        self.published = []

    def run_op(self, op='monitor', baud=500000):
        plan = loader.plan(self.prepared, op, baud, PROMPT.decode())
        return self.s.loader(self.prepared, op, baud, confirmation=plan['confirmation'], loader_ready=True,
                             publish=self.published.append)

    def preload(self):
        self.t.peer.memory.update((FIRMWARE + i, b) for i, b in enumerate(self.image))

    def test_monitor_transaction_load_G_echo_and_report_without_rate_change(self):
        result = self.run_op()
        self.assertEqual((result['mode'], result['entry_sent'], result['payload_set']), ('monitor', True, 'monitor'))
        self.assertEqual(self.s.status.mode, 'monitor'); self.assertEqual(self.s.status.health, 'ok')
        self.assertEqual([row[0] for row in self.t.peer.commands], list('PWRG'))   # no B: one rate throughout
        self.assertEqual(self.t.peer.commands[-1][3], b'G' + struct.pack('<II', FIRMWARE, NO_DTB))
        self.assertEqual(self.t.bauds, [MONITOR_BAUD])                                 # set once, never changed
        self.assertEqual((self.t.peer.go_baud, self.t.peer.host_baud), (MONITOR_BAUD, MONITOR_BAUD))   # G, ACK, jump, banner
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
        self.assertIsInstance(result['seconds'], float); self.assertGreaterEqual(result['seconds'], 0)   # the fake wire takes no time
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
        result = self.run_op('go', 500000)
        ops = [row[0] for row in self.t.peer.commands]
        self.assertEqual((ops[0], ops[-2:], ops.count('G'), ops.count('B')), ('P', ['R', 'G'], 1, 0))
        self.assertNotIn('W', ops); self.assertNotIn('Z', ops)
        self.assertEqual((result['mode'], result['action']), ('monitor', 'full-readback-then-B-500000-one-G-and-monitor-report'))
        self.assertEqual(self.t.bauds, [MONITOR_BAUD]); self.assertEqual(self.t.peer.go_baud, MONITOR_BAUD)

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
                    # The wait faults 10 ms before its deadline (the 1 ms poll guard), counted from the G ACK.
                    self.assertGreaterEqual(self.clock.now, self.t.peer.go_time + loader.MONITOR_SECONDS - 0.01)

    def test_monitor_operation_needs_a_monitor_profile_and_linux_plans_are_unchanged(self):
        image = linux_tests.image()
        value = fixture.value()
        value['payloads'].update({s.role: s.sha256 for s in image.segments})
        linux = loader.Prepared(image, '{}', fixture.admit(value))
        with self.assertRaises(ValueError):
            loader.plan(linux, 'monitor', 500000, PROMPT.decode())
        plan = loader.plan(linux, 'go', 500000, PROMPT.decode())
        self.assertEqual((plan['payload_set'], plan['action']), ('linux', 'full-readback-then-one-G-and-Linux-sync'))
        self.assertNotIn('build_digest8', plan)
        with self.assertRaises(ValueError):
            loader.plan(self.prepared, 'load', 9600, PROMPT.decode())


if __name__ == '__main__':
    unittest.main()
