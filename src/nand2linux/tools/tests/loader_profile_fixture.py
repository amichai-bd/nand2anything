"""A synthetic current n2l.console-loader.v2 profile for loader tests; never hardware evidence.

There is no default loader profile, so tests build one from the current facts: the pinned map,
the wire contract (`console_uart.json`), the canonical ROM source and placeholder retained-replay
digests. `value()` is a fresh mutable copy; `PROFILE` is the admitted, frozen form.
"""
import copy
import hashlib
import json

from src.nand2linux.tools import n2l1 as n

SOURCE_HEAD = 'a' * 40
PROTOCOL = 'src/nand2linux/sw/firmware/boot_loader.c'
BINDING = dict(project='project', snapshot='project/inputs.json', record='acceptance-run-record.json',
               replay='replay.json', fit='fit.json')
HARDWARE_KEYS = ('snapshot_sha256', 'record_sha256', 'sof_sha256', 'rom_hex_sha256', 'rom_mif_sha256',
                 'rom_bin_sha256', 'boot_manifest_sha256', 'compiled_qsf_sha256', 'replay_sha256', 'fit_sha256')


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def value(payload_set='linux'):
    shape = n.PAYLOAD_SETS[payload_set]
    protocol = hashlib.sha256((n.ROOT / PROTOCOL).read_bytes()).hexdigest()
    return copy.deepcopy({
        'schema': n.SCHEMA, 'id': f'synthetic-{payload_set}',
        'layout': n.n2l_boot.MAP.relative_to(n.ROOT).as_posix(),
        'layout_sha256': hashlib.sha256(n.n2l_boot.MAP.read_bytes()).hexdigest(),
        'roles': list(shape['roles']), 'entry_role': shape['entry_role'], 'dtb_role': shape['dtb_role'],
        'uart': n.current_uart(), 'limits': n.current_limits(),
        'hardware': dict({key: _digest(key) for key in HARDWARE_KEYS}, source_head=SOURCE_HEAD),
        'payloads': {role: _digest(role) for role in (*shape['roles'], *shape['provenance_only'])},
        'provenance': {'codec_prototype_sha256': n.current_codec_prototype(),
                       'current_protocol': {'path': PROTOCOL, 'sha256': protocol},
                       'qualified_protocol': {'source_head': SOURCE_HEAD, 'path': PROTOCOL, 'sha256': protocol}},
        'binding': dict(BINDING),
    })


def admit(profile_value):
    raw = json.dumps(profile_value).encode()
    return n._load_profile_bytes(raw, approved_sha256=hashlib.sha256(raw).hexdigest())


PROFILE = admit(value())
RESERVATIONS = PROFILE['reservations']
