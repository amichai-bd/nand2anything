"""Same-owner console transport for the boot-only hardware DMA transaction.

Admission and image binding belong to the caller's explicit TUI plan. This
adapter performs no discovery, port open, reset, or implicit rate fallback.
"""

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re

from . import n2l_dma_codec as wire
from . import n2l_dma_transfer

WHOLE_SECONDS = 600.0
PROFILE_PATH = Path(__file__).resolve().parents[1] / 'cfg/console_dma.json'
# The 2 Mbaud-only fit: control, image and console share one rate.
PROFILE_ID = 'n2l-dma-2m-only-20260928'
RECOVERY = ('a wrong-rate or failed identification leaves the loader in sticky FAILED; '
            'recover by reprogramming the SOF (pipeline.program over USB-Blaster); '
            'no KEY0 or power cycle is needed')


def production_profile():
    """Read the selected production image contract before planning or writing."""
    raw = PROFILE_PATH.read_bytes()
    profile = json.loads(raw)
    if (profile.get('schema') != 'n2l.dma-production.v1' or
            profile.get('id') != PROFILE_ID or
            profile.get('protocol') != 'N2DMA-v1' or
            profile.get('clock_hz') != 12_500_000 or
            profile.get('uart') != {'control_baud': 2_000_000,
                                    'image_baud': 2_000_000,
                                    'console_baud': 2_000_000} or
            set(profile.get('payloads', {})) != set(wire.ROLE_IDS)):
        raise ValueError('invalid production DMA profile')
    hardware = profile.get('hardware') or {}
    rollback = profile.get('rollback') or {}
    if (set(hardware) != {'fitted_source_head', 'snapshot_manifest_sha256',
                         'sof_sha256', 'rom_bin_sha256', 'rom_hex_sha256'} or
            set(rollback) != {'qualified_500k_sof_sha256',
                              'qualified_500k_profile_sha256'} or
            not re.fullmatch(r'[0-9a-f]{40}', hardware['fitted_source_head'])):
        raise ValueError('invalid production hardware or rollback binding')
    pins = [profile.get('rootfs_provenance_sha256'),
            *(value for key, value in hardware.items() if key != 'fitted_source_head'),
            *rollback.values()]
    if any(not isinstance(pin, str) or not re.fullmatch(r'[0-9a-f]{64}', pin)
           for pin in pins):
        raise ValueError('invalid production SHA256 binding')
    for role in wire.ROLE_IDS:
        entry = profile['payloads'][role]
        if (type(entry.get('bytes')) is not int or entry['bytes'] <= 0 or
                not re.fullmatch(r'[0-9a-f]{64}', entry.get('sha256', ''))):
            raise ValueError(f'invalid production {role} binding')
    return profile, hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class Prepared:
    images: dict[str, bytes]
    source_sha256: dict[str, str]
    candidate: object = None


def read_plan(arguments, *, production=True):
    """Prepare three explicitly hashed files; no device or UART operation."""
    if len(arguments) not in (7, 8) or arguments[6] != 'LOADER_READY' or (
            len(arguments) == 8 and arguments[7] != 'READBACK'):
        raise ValueError('dma-load requires FW SHA KERNEL SHA DTB SHA LOADER_READY [READBACK]')
    images = {}
    sources = {}
    digests = {}
    for role, (source, expected) in zip(wire.ROLE_IDS,
                                        zip(arguments[:6:2], arguments[1:6:2])):
        if not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise ValueError(f'{role} requires a lowercase SHA256')
        try:
            path = Path(source).expanduser().resolve(strict=True)
            if not path.is_file():
                raise ValueError(f'{role} is not a regular file')
            limit = wire._role_limits()[role]
            with path.open('rb') as stream:
                data = stream.read(limit + 1)
        except OSError as exc:
            raise ValueError(f'{role} image cannot be read: {exc}') from exc
        if not 1 <= len(data) <= limit:
            raise ValueError(f'{role} length outside pinned DMA region')
        digest = hashlib.sha256(data).hexdigest()
        if digest != expected:
            raise ValueError(f'{role} SHA256 mismatch')
        images[role] = data
        sources[role] = str(path)
        digests[role] = digest
    wire.encode_manifest(images)  # all fixed address/capacity constraints
    selected = None
    if production:
        profile, profile_sha = production_profile()
        for role in wire.ROLE_IDS:
            expected = profile['payloads'][role]
            if len(images[role]) != expected['bytes'] or digests[role] != expected['sha256']:
                raise ValueError(f'{role} differs from selected production DMA profile')
        selected = {'id': profile['id'], 'sha256': profile_sha,
                    'sof_sha256': profile['hardware']['sof_sha256']}
    plan = {'op': 'dma-load', 'protocol': 'N2DMA-v1', 'control_baud': 2_000_000,
            'image_baud': 2_000_000, 'whole_seconds': WHOLE_SECONDS,
            'external_loader_ready': True, 'diagnostic_readback': len(arguments) == 8,
            'segments': [{'role': role, 'source': sources[role],
                          'bytes': len(images[role]), 'sha256': digests[role]}
                         for role in wire.ROLE_IDS],
            'action': 'hardware stored-SDRAM digest, optional exact readback, one-shot CPU release',
            'recovery': RECOVERY}
    if selected is not None:
        plan['production_profile'] = selected
    plan['confirmation'] = hashlib.sha256(
        json.dumps(plan, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return Prepared(images, digests), plan


def read_probe_plan(arguments):
    """An explicit physical diagnostic, bound to the same three image hashes."""
    if not arguments or arguments[0] not in ('BAD_CRC_RETRY', 'WRONG_DIGEST'):
        raise ValueError('dma-probe requires BAD_CRC_RETRY or WRONG_DIGEST')
    prepared, plan = read_plan(arguments[1:], production=False)
    probe = {'BAD_CRC_RETRY': 'bad_crc_retry',
             'WRONG_DIGEST': 'wrong_digest'}[arguments[0]]
    if probe == 'wrong_digest' and plan['diagnostic_readback']:
        raise ValueError('wrong-digest probe cannot request readback')
    plan['op'] = 'dma-probe'
    plan['probe'] = probe
    plan['action'] = ('reject first CRC-bad chunk, prove uncommitted cursor, retry, verify and boot'
                      if probe == 'bad_crc_retry' else
                      'load with wrong expected digest, prove rejection and denied boot; reset required')
    plan['confirmation'] = hashlib.sha256(
        json.dumps({key: value for key, value in plan.items() if key != 'confirmation'},
                   sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return prepared, plan


class DmaPort:
    """Bounded DMA transport; independent of the N2L1 loader profile."""
    max_write_bytes = 8192

    def __init__(self, session):
        self.s = session
        self.last = session.clock()

    def check(self, deadline):
        now = self.s.clock()
        self.s._check_stop()
        if not math.isfinite(now) or now < self.last or now >= deadline:
            self.s.fault('DMA clock/deadline violation; no further I/O')
        self.last = now
        return now

    def poll(self, count, *, deadline):
        self.check(deadline)
        if self.s._pending:
            data = self.s._pending[:count]
            self.s._pending = self.s._pending[len(data):]
            return data
        data = self.s.t.read_binary(min(count, 256), deadline=deadline)
        if not isinstance(data, bytes) or len(data) > min(count, 256):
            self.s.fault('invalid DMA read')
        self.s._retain(data)
        self.check(deadline)
        return data

    def clock(self):
        return self.s.clock()

    def write(self, data, *, deadline):
        self.check(deadline)
        self.s._guest_write_guard()
        count = self.s.t.write_dma(data, deadline=deadline)
        if type(count) is int and 0 < count <= len(data):
            self.s.tx.write(data[:count])
            self.s.tx.flush()
        self.check(deadline)
        if type(count) is not int or count != len(data) or getattr(self.s.t, 'wire_fault', False):
            self.s.fault('short/late DMA native write; no replay')
        self.s.event('dma-write', bytes=count)
        return count

    def read(self, count, *, deadline):
        return self.poll(count, deadline=deadline)

    def drain_tx(self, *, deadline):
        self.check(deadline)
        self.s.t.drain_dma(deadline=deadline)
        self.check(deadline)
        self.s.event('dma-drain')

    def sleep(self, seconds, *, deadline):
        now = self.check(deadline)
        if now + seconds >= deadline:
            self.s.fault('insufficient DMA guard budget')
        self.s.sleep(seconds)
        self.check(deadline)

    def set_baud(self, baud, *, deadline):
        self.check(deadline)
        self.s.t.set_baud(baud, deadline=deadline)
        self.check(deadline)
        self.s.status.baud = baud
        self.s.event('loader-baud', baud=baud)


def execute(session, prepared, plan, *, confirmation, loader_ready):
    """One explicit same-owner boot transaction; CPU entry is not Linux proof."""
    if not isinstance(prepared, Prepared) or not isinstance(plan, dict) or (
            confirmation != plan.get('confirmation') or loader_ready is not True or
            plan.get('op') not in ('dma-load', 'dma-probe')):
        raise ValueError('exact DMA plan and external loader-ready admission required')
    if prepared.candidate is not None or 'candidate_binding' in plan:
        from . import n2l_dma_candidate
        n2l_dma_candidate.revalidate(prepared, plan)
    probe = plan.get('probe')
    if (plan['op'] == 'dma-load' and probe is not None) or (
            plan['op'] == 'dma-probe' and probe not in ('bad_crc_retry', 'wrong_digest')):
        raise ValueError('DMA plan has an unsupported probe mode')
    canonical = dict(plan)
    canonical.pop('confirmation', None)
    if hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(',', ':')).encode()).hexdigest() != confirmation:
        raise ValueError('DMA plan changed after confirmation')
    if any(hashlib.sha256(prepared.images[role]).hexdigest() != prepared.source_sha256[role]
           for role in wire.ROLE_IDS):
        raise ValueError('prepared DMA image changed before transfer')
    if [(row.get('role'), row.get('bytes'), row.get('sha256')) for row in plan.get('segments', [])] != [
            (role, len(prepared.images[role]), prepared.source_sha256[role]) for role in wire.ROLE_IDS]:
        raise ValueError('DMA plan does not bind the prepared image bytes')
    selected = plan.get('production_profile')
    if selected is not None:
        profile, profile_sha = production_profile()
        if selected != {'id': profile['id'], 'sha256': profile_sha,
                        'sof_sha256': profile['hardware']['sof_sha256']}:
            raise ValueError('production DMA profile changed after confirmation')
    if (plan.get('protocol'), plan.get('control_baud'), plan.get('image_baud')) != (
            'N2DMA-v1', 2_000_000, 2_000_000):
        raise ValueError('DMA plan has an unsupported wire contract')
    if any(not callable(getattr(session.t, name, None)) for name in
           ('write_dma', 'drain_dma', 'read_binary', 'set_baud')):
        raise ValueError('transport lacks same-owner DMA operations')

    def body():
        if session.status.mode not in ('unknown', 'loader') or session._pending:
            raise ValueError('DMA requires an externally established idle boot loader')
        session.status.mode = 'loader-identifying'
        try:
            port = DmaPort(session)
            result = n2l_dma_transfer.Transfer(
                port, whole_seconds=plan['whole_seconds']).load(
                    prepared.images, diagnostic_readback=plan['diagnostic_readback'],
                    probe=probe)
        except BaseException:
            session.status.mode = 'unknown'
            session.status.identity = {'kind': 'protocol', 'protocol': 'N2DMA-v1',
                                       'note': 'DMA transaction failed; ' + RECOVERY}
            raise
        if result.get('expected_rejection'):
            session.status.mode = 'unknown'
            session.status.identity = {'kind': 'protocol', 'protocol': 'N2DMA-v1',
                                       'note': 'wrong digest rejected; cold reset required'}
            session.event('dma-probe-rejected', **result)
            return dict(plan, **result, mode='reset-required', entry_sent=False)
        session.status.mode = 'boot-pending'
        session.status.identity = {'kind': 'protocol', 'protocol': 'N2DMA-v1',
                                   'note': 'CPU release sent; runtime boot not yet observed'}
        session.event('dma-boot-pending', **result)
        # Keep reading passively after release: the native driver queue is
        # bounded (COM requests 64 KiB and reports what it got), so an unread
        # boot log can lose its tail and the prompt.
        session._boot_transcript = bytearray()
        prompt = session._boot_observe()
        boot_bytes = len(session._boot_transcript)
        session.event('dma-boot-drain', bytes=boot_bytes, prompt=prompt)
        return dict(plan, **result, mode='boot-pending', entry_sent=True,
                    boot_bytes=boot_bytes, boot_prompt=prompt)

    if prepared.candidate is not None:
        def admission():
            # Under the existing Session ownership lock, before any wire work.
            n2l_dma_candidate.revalidate(prepared, plan)
            prepared.candidate.claim()
        return session._operation(body, admission=admission, invalidate_bridge=True)
    return session._operation(body, invalidate_bridge=True)
