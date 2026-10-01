"""Matched N2L1 pure codec: no serial/entrypoint or device ownership.

Promoted from the retained #85 adapter ea94e1e08fd97b9d1cb679fa289dc4ee574ceccad1d2a4e82a2c408059dbac5e.
The caller owns admission, one lock, bounded transport, raw logs and joint poison.
Profile and retained build provenance do not establish live identity or authorization.
"""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import math
import struct
import zlib
import json
import re
import subprocess
from pathlib import Path
from types import MappingProxyType

from src.nand2linux.tools import n2l_boot, linux_software

ROOT = Path(__file__).resolve().parents[3]
CONFIG = ROOT / 'src/nand2linux/cfg/console_loader.json'  # frozen legacy qualification
UART_CONFIG = ROOT / 'src/nand2linux/cfg/console_uart.json'


def current_uart():
    return json.loads(_read(UART_CONFIG, cap=65536))['uart']


def _legacy_source(relative):
    # A pinned git snapshot, never the changed current file or unverified historical prose.
    head = json.loads(_read(UART_CONFIG, cap=65536))['legacy_source_head']
    return _git_source(head, relative)


def _git_source(head, relative):
    _digest(head, 40)
    _under(ROOT, relative)
    result = subprocess.run(['git', '-C', str(ROOT), 'show', f'{head}:{relative}'],
                            capture_output=True, timeout=10)
    if result.returncode or len(result.stdout) > 65536:
        raise ValueError('qualified source snapshot unavailable')
    return result.stdout


# The two admitted payload sets (wiki/tools/n2l-linux/SPEC.md "Loader payload sets"): the roles a
# profile declares in wire order, the roles the ROM's `G <entry> <dtb>` takes (`dtb_role` None sends
# 0, the monitor's contract), and the provenance-only keys that appear in `payloads` but never travel.
# Any other role list, entry or dtb binding is refused; the Linux shape is the default profile's.
PAYLOAD_SETS = MappingProxyType({
    'linux': MappingProxyType({'roles': ('firmware', 'kernel', 'dtb'), 'entry_role': 'firmware', 'dtb_role': 'dtb',
                               'provenance_only': ('rootfs_provenance_only',)}),
    'monitor': MappingProxyType({'roles': ('monitor',), 'entry_role': 'monitor', 'dtb_role': None,
                                 'provenance_only': ()}),
})
# Each role's reservation is one pinned map region; the monitor image lives in the firmware window
# (its TEXT, .bss and stack all sit inside regions.firmware, see sw/monitor/monitor.ld).
ROLE_REGION = MappingProxyType({'firmware': 'firmware', 'kernel': 'kernel', 'dtb': 'dtb', 'monitor': 'firmware'})

# Hardware binding forms (wiki/tools/n2l-linux/SPEC.md "Loader binding forms"). A profile without
# `hardware.binding_form` is the retained-replay form of #102 (snapshot + acceptance record, v2 adds
# the accepted offline replay). `console-synth-v1` binds a bitstream the console's own Synthesize
# flow produced (n2l_console_quartus.synthesize): the whole retained run directory by file digest,
# the console result, the staged snapshot, the boot ROM and the fitter/timing summaries. No replay.
RETAINED_REPLAY = 'retained-replay'
CONSOLE_SYNTH = 'console-synth-v1'
CONSOLE_SYNTH_HARDWARE = ('binding_form', 'source_head', 'stage_manifest_sha256', 'compiled_qsf_sha256',
                          'boot_manifest_sha256', 'rom_hex_sha256', 'rom_mif_sha256', 'rom_bin_sha256',
                          'fit_summary_sha256', 'sta_summary_sha256', 'sof_sha256', 'result_sha256', 'files')
CONSOLE_SYNTH_BINDING = ('result', 'stage')
CONSOLE_RESULT_KEYS = ('status', 'rc', 'seconds', 'sof', 'sof_sha256', 'boot_dir', 'stage_manifest_sha256',
                       'log', 'warnings', 'errors')
# The only lines quartus_sh appends to a staged QSF during `--flow compile` (observed in every retained
# run); a compiled QSF must be the staged QSF followed by nothing but these.
QUARTUS_BOOKKEEPING = re.compile(r'set_global_assignment -name (LAST_QUARTUS_VERSION|RESERVE_ALL_UNUSED_PINS_NO_OUTPUT_GND) "[^"\n]*"')


def _keys(value, expected):
    if not isinstance(value, dict) or set(value) != set(expected):
        raise ValueError('missing/unknown profile fields')


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _digest(value, length=64):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{'+str(length)+'}', value):
        raise ValueError('invalid provenance digest')
    return value


def _read(path, expected=None, cap=64 << 20):
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('symlink evidence/input path')
    if not path.is_file() or path.stat().st_size > cap:
        raise ValueError('missing/oversized evidence or artifact')
    with path.open('rb') as stream:
        data = stream.read(cap+1)
    if len(data) > cap or (expected is not None and _sha(data) != _digest(expected)):
        raise ValueError('evidence/artifact hash or length mismatch')
    return data


def _under(root, relative):
    if not isinstance(relative, str):
        raise ValueError('relative evidence path must be a string')
    p = Path(relative)
    if p.is_absolute() or not p.parts or '..' in p.parts:
        raise ValueError('unsafe relative evidence path')
    return Path(root) / p


def _freeze(value):
    if isinstance(value, dict):
        return MappingProxyType({k: _freeze(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(v) for v in value)
    return value


def load_profile(path=CONFIG, *, approved_sha256=None):
    raw = _read(path, approved_sha256, cap=65536)
    return _load_profile_bytes(raw, approved_sha256=approved_sha256)


def _load_profile_bytes(raw, *, approved_sha256=None):
    if len(raw) > 65536 or (approved_sha256 is not None and _sha(raw) != _digest(approved_sha256)):
        raise ValueError('profile hash or size mismatch')
    value = json.loads(raw)
    replay_binding = value.get('schema') == 'n2l.console-loader.v2'
    if replay_binding and approved_sha256 is None:
        raise ValueError('v2 requires explicit approved profile SHA256')
    _keys(value, ('schema', 'id', 'layout', 'layout_sha256', 'roles', 'entry_role', 'dtb_role',
                  'uart', 'limits', 'hardware', 'payloads', 'provenance',
                  *(('binding',) if replay_binding else ())))
    if value['schema'] not in ('n2l.console-loader.v1', 'n2l.console-loader.v2') or not re.fullmatch(r'[a-z0-9-]{1,64}', value['id']):
        raise ValueError('unknown loader profile schema/id')
    if value['layout'] != n2l_boot.MAP.relative_to(ROOT).as_posix():
        raise ValueError('profile must consume the canonical pinned map')
    regions = n2l_boot.pinned_layout()
    current_layout_sha = _sha(_read(n2l_boot.MAP, cap=65536))
    if value['layout_sha256'] != current_layout_sha:
        # The frozen N2L1 profile names the pre-DMA map. DMA added UART
        # diagnostic register descriptions but did not move its six image and
        # loader regions. Admit only that exact edition and region geometry.
        legacy_layout_sha = '7d225ac94f624fe44bbe8aa66b8305bb56a6d45ef87acb64db8465d013c18c01'
        legacy_regions = {name: regions[name] for name in ('bootrom', 'n2l_data', 'firmware', 'kernel', 'dtb', 'ram')}
        region_sha = _sha(json.dumps(legacy_regions, sort_keys=True, separators=(',', ':')).encode())
        frozen_uart = json.loads(_read(CONFIG, cap=65536))['uart']
        if (value['schema'] != 'n2l.console-loader.v1' or value['uart'] != frozen_uart or
                value['layout_sha256'] != legacy_layout_sha or
                region_sha != '973b3da59e134ef9ae30483e7a636fd12e17c62e83fc8c1b94da8173c8d14909'):
            raise ValueError('profile layout_sha256 differs from the current memory map; v2 needs a reviewed re-pin')
    roles = value['roles']
    payload_set = next((name for name, shape in PAYLOAD_SETS.items()
                        if isinstance(roles, list) and tuple(roles) == shape['roles']), None)
    if (payload_set is None or value['entry_role'] != PAYLOAD_SETS[payload_set]['entry_role'] or
            value['dtb_role'] != PAYLOAD_SETS[payload_set]['dtb_role']):
        raise ValueError('unsupported role/entry binding')
    if payload_set != 'linux' and not replay_binding:
        raise ValueError('the monitor payload set requires an explicitly approved v2 profile')
    reservations = {}
    ram = regions['ram']
    for role in roles:
        start, size = regions[ROLE_REGION[role]]['base'], regions[ROLE_REGION[role]]['size']
        if start % 4 or size % 4 or not ram['base'] <= start < start+size <= ram['base']+ram['size']:
            raise ValueError('unaligned/outside-RAM reservation')
        for excluded in ('bootrom', 'n2l_data'):
            r = regions[excluded]
            if max(start, r['base']) < min(start+size, r['base']+r['size']):
                raise ValueError('reservation overlaps ROM/loader workspace')
        reservations[role] = (start, start+size)
    extents = sorted(reservations.values())
    if any(a[1] > b[0] for a, b in zip(extents, extents[1:])):
        raise ValueError('overlapping reservations')
    uart = value['uart']
    _keys(uart, ('clock_source', 'control_baud', 'fast_baud', 'console_baud', 'guard_seconds'))
    clock_source = _under(ROOT, uart['clock_source'])
    if clock_source != linux_software.CONFIG:
        raise ValueError('UART clock source must be canonical platform facts')
    platform = json.loads(_read(clock_source, cap=65536))
    text = n2l_boot.MAP.read_text()
    match = re.findall(r'^  uart16550:\n(?:(?:    .*|)\n)*?    clock_hz: ([0-9]+)$', text, re.M)
    if len(match) != 1 or int(match[0]) != platform['uart_clock_hz']:
        raise ValueError('UART reference clock mismatch')
    reference = int(match[0])
    legacy = json.loads(_read(CONFIG, cap=65536))
    legacy_wire = uart == legacy['uart']
    if not legacy_wire and (not replay_binding or uart != current_uart()):
        raise ValueError('unsupported UART policy; use frozen legacy or current qualified v2')
    dts_path = 'src/nand2linux/sw/platform/nand2linux.dts'
    dts = (_legacy_source(dts_path) if legacy_wire else _read(ROOT/dts_path, cap=65536)).decode()
    nodes = re.findall(r'uart0:\s*serial@[^\{]+\{(.*?)\n\s*\};', dts, re.S)
    clocks = re.findall(r'clock-frequency\s*=\s*<([0-9]+)>', nodes[0]) if len(nodes) == 1 else []
    if clocks != [str(reference)] or reference != 16*platform['clock_hz']:
        raise ValueError('DTS/platform UART clock mismatch')
    for key in ('control_baud', 'fast_baud', 'console_baud'):
        if type(uart[key]) is not int or not 1 <= uart[key] <= 1000000:
            raise ValueError('invalid profile baud')
    if (f'"serial0:{uart["console_baud"]}n8"' not in dts or
            f'console=ttyS0,{uart["console_baud"]} ' not in dts):
        raise ValueError('console baud does not match declared DTS')
    speeds = re.findall(r'current-speed\s*=\s*<([0-9]+)>', nodes[0])
    if speeds != [str(uart['console_baud'])]:
        raise ValueError('OpenSBI current-speed does not match console baud')
    divisor, remainder = divmod(reference, 16*uart['fast_baud'])
    if remainder or not 1 <= divisor <= 65535 or uart['guard_seconds'] != 0.05:
        raise ValueError('invalid exact divisor or guard')
    # The control-rate divisor the ROM and the monitor program themselves (`n2l_uart16550_divisor`:
    # truncating integer division, 108 on the 200 MHz reference for 115200); `B` with it returns the
    # ROM to the control rate before a monitor `G`, so the host never changes baud after G.
    control_divisor = reference // (16*uart['control_baud'])
    if not 1 <= control_divisor <= 65535:
        raise ValueError('invalid control divisor')
    limits = value['limits']
    _keys(limits, ('chunk_bytes', 'whole_seconds', 'command_seconds'))
    _keys(limits['command_seconds'], 'PBWZRG')
    if type(limits['chunk_bytes']) is not int or not 4 <= limits['chunk_bytes'] <= 65536 or limits['chunk_bytes'] % 4:
        raise ValueError('invalid profile chunk')
    for name, seconds in [('whole', limits['whole_seconds']), *limits['command_seconds'].items()]:
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0 < seconds <= (3600 if name == 'whole' else 60):
            raise ValueError('invalid profile deadline')
    hardware = value['hardware']
    form = hardware.get('binding_form') if isinstance(hardware, dict) else None
    if form in (None, RETAINED_REPLAY):
        _keys(hardware, ('source_head', 'snapshot_sha256', 'record_sha256', 'sof_sha256',
                         'rom_hex_sha256', 'rom_mif_sha256', 'rom_bin_sha256',
                         'boot_manifest_sha256', 'compiled_qsf_sha256',
                         *(('replay_sha256', 'fit_sha256') if replay_binding else ()),
                         *(('binding_form',) if form else ())))
    elif form == CONSOLE_SYNTH:
        if not replay_binding:
            raise ValueError('console-synth-v1 binding requires an explicitly approved v2 profile')
        _keys(hardware, CONSOLE_SYNTH_HARDWARE)
        _console_files(hardware['files'])
    else:
        raise ValueError('unknown hardware binding form')
    for key, digest in hardware.items():
        if key not in ('binding_form', 'files'):
            _digest(digest, 40 if key == 'source_head' else 64)
    _keys(value['payloads'], (*roles, *PAYLOAD_SETS[payload_set]['provenance_only']))
    for digest in value['payloads'].values():
        _digest(digest)
    provenance = value['provenance']
    _keys(provenance, ('codec_prototype_sha256', 'current_protocol', 'qualified_protocol'))
    _digest(provenance['codec_prototype_sha256'])
    current = provenance['current_protocol']
    qualified = provenance['qualified_protocol']
    _keys(current, ('path', 'sha256'))
    _keys(qualified, ('source_head', 'path', 'sha256'))
    if current['path'] != 'src/nand2linux/sw/firmware/boot_loader.c':
        raise ValueError('current protocol must name canonical firmware')
    _digest(qualified['source_head'], 40)
    _digest(qualified['sha256'])
    _under(ROOT, qualified['path'])  # historical manifest key, not a live file
    if qualified['source_head'] != hardware['source_head']:
        raise ValueError('qualified protocol/hardware source head mismatch')
    if legacy_wire:
        raw_protocol = _legacy_source(current['path'])
        if _sha(raw_protocol) != _digest(current['sha256']):
            raise ValueError('frozen legacy protocol source hash mismatch')
    else:
        raw_protocol = _read(_under(ROOT, current['path']), current['sha256'], 65536)
        if qualified['sha256'] != current['sha256']:
            raise ValueError('current UART policy requires the matching qualified ROM source')
    protocol = raw_protocol.decode()
    initial = re.findall(r'^#define\s+LOADER_BAUD\s+([0-9]+)u', protocol, re.M)
    if initial != [str(uart['control_baud'])]:
        raise ValueError('control baud does not match protocol source')
    # Binding a manifest hash is insufficient: the ROM it names must actually
    # initialize the declared rate. Distinct historical source hashes are valid
    # only when their exact source bytes can be authenticated too.
    if qualified['sha256'] == _sha(raw_protocol):
        qualified_bytes = raw_protocol
    else:
        historical = legacy['provenance']['qualified_protocol']
        source_path = qualified['path']
        # v2 retained replay names the canonical path for the same reviewed
        # legacy bytes that originally lived below sw/cached/.
        if (qualified['source_head'], qualified['sha256']) == (historical['source_head'], historical['sha256']):
            source_path = historical['path']
        qualified_bytes = _git_source(qualified['source_head'], source_path)
        if _sha(qualified_bytes) != qualified['sha256']:
            raise ValueError('qualified ROM source hash mismatch')
    qualified_initial = re.findall(rb'^#define\s+LOADER_BAUD\s+([0-9]+)u', qualified_bytes, re.M)
    if qualified_initial != [str(uart['control_baud']).encode()]:
        raise ValueError('qualified ROM baud does not match profile policy')
    if replay_binding:
        if qualified['path'] != current['path']:
            raise ValueError('v2 qualified protocol must name canonical firmware')
        _keys(value['binding'], CONSOLE_SYNTH_BINDING if form == CONSOLE_SYNTH else
              ('project', 'snapshot', 'record', 'replay', 'fit'))
        for relative in value['binding'].values(): _under(ROOT, relative)
        # This version adds provenance admission only, never selectable wire policy. Roles, entry and
        # dtb binding are exactly one PAYLOAD_SETS shape (checked above); the Linux shape is the legacy tuple.
        legacy = json.loads(_read(CONFIG, cap=65536))
        for key in ('layout', 'limits'):
            if value[key] != legacy[key]:
                raise ValueError('v2 must preserve canonical layout and existing wire policy')
        if value['layout_sha256'] != current_layout_sha:
            raise ValueError('v2 must pin the current reviewed memory map')
        if payload_set == 'linux' and any(value[key] != legacy[key] for key in ('roles', 'entry_role', 'dtb_role')):
            raise ValueError('v2 must preserve canonical layout and existing wire policy')
    value.update(reservations=reservations, fast_divisor=divisor, control_divisor=control_divisor,
                 profile_sha256=_sha(raw), payload_set=payload_set)
    return _freeze(value)


PROFILE = load_profile()
RESERVATIONS = PROFILE['reservations']
ORDER = PROFILE['roles']


def verify_binding(root, *, profile=None):
    """Read retained build linkage; no live identity, device grant or board query."""
    root = Path(root)
    profile = PROFILE if profile is None else profile
    hw = profile['hardware']
    if hw.get('binding_form') == CONSOLE_SYNTH:
        return verify_console_synth(root, profile=profile)
    paths = profile.get('binding', {'project':'project', 'snapshot':'project/inputs.json',
                                   'record':'acceptance-run-record.json'})
    project_root = _under(root, paths['project'])
    inputs = json.loads(_read(_under(root, paths['snapshot']), hw['snapshot_sha256'], 1 << 20))
    record = json.loads(_read(_under(root, paths['record']), hw['record_sha256'], 1 << 20))
    if profile['schema'] == 'n2l.console-loader.v2':
        verify_replay(root, paths, hw, record)
    if record['snapshot_manifest_sha256'] != hw['snapshot_sha256'] or record['commit'] != hw['source_head']:
        raise ValueError('compile source/snapshot mismatch')
    if not record['steps'] or record['steps'][0]['phase'] != 'full_compile' or record['steps'][0]['exit_code'] != 0:
        raise ValueError('no successful retained compile phase')
    qsf = inputs['qsf']
    qsf_path = _under(project_root, qsf)
    for name, digest in inputs['files'].items():
        expected = hw['compiled_qsf_sha256'] if name == qsf else digest
        _read(_under(project_root, name), expected)
    if set(record['mutated_files']) != {qsf} or record['mutated_files'][qsf] != {
            'before': inputs['files'][qsf], 'after': hw['compiled_qsf_sha256']}:
        raise ValueError('unrecognized compiled input mutation')
    if len(inputs['rom_images']) != 1:
        raise ValueError('ambiguous selected ROM')
    rom = next(iter(inputs['rom_images'].values()))
    if (rom['hex_sha256'], rom['mif_sha256'], rom['depth'], rom['data_width'], rom['line_count']) != (
            hw['rom_hex_sha256'], hw['rom_mif_sha256'], 256, 128, 256):
        raise ValueError('ROM geometry/hash binding mismatch')
    qsf_text = _read(qsf_path, hw['compiled_qsf_sha256']).decode()
    selection = 'set_parameter -name BOOT_ROM_HEX_NAME "'+rom['mif']+'"'
    if rom['qsf_parameter_line'] != selection or qsf_text.splitlines().count(selection) != 1:
        raise ValueError('QSF does not select the bound MIF')
    _check_rom(profile, _under(qsf_path.parent, rom['mif']), project_root/'boot')
    project = inputs['project']
    if not re.fullmatch('[a-zA-Z0-9_]+', project):
        raise ValueError('unsafe Quartus project name')
    if record['reports'].get(project+'.sof') != hw['sof_sha256']:
        raise ValueError('compile report/SOF mismatch')
    _read(qsf_path.parent/'output_files'/(project+'.sof'), hw['sof_sha256'])
    return dict(hw, profile_sha256=profile['profile_sha256'],
                meaning='retained build/input linkage only; no live identity or authorization')


def verify_replay(root, paths, hw, original):
    """Bind the original failure to its exact accepted offline adjudication."""
    if original.get('status') != 'FAIL' or not isinstance(original.get('error'), str) or not original['error']:
        raise ValueError('v2 requires the retained original failure')
    replay = json.loads(_read(_under(root, paths['replay']), hw['replay_sha256'], 1 << 20))
    fit = json.loads(_read(_under(root, paths['fit']), hw['fit_sha256'], 1 << 20))
    provenance = replay.get('offline_replay_provenance', {})
    if (provenance.get('original_record_sha256') != hw['record_sha256'] or
            provenance.get('source_commit') != hw['source_head'] or
            provenance.get('original_status') != original.get('status') or
            provenance.get('native_rerun') is not False or
            provenance.get('original_error_sha256') != _sha(original.get('error', '').encode())):
        raise ValueError('offline replay/original provenance mismatch')
    for key, length in (('acceptance_commit',40),('acceptance_verifier_sha256',64),('acceptance_config_sha256',64)):
        _digest(provenance.get(key), length)
    # The recorded historical correction changed only the decoded version text.
    expected = dict(original, quartus_version=replay.get('quartus_version'),
                    offline_replay_provenance=provenance)
    if replay != expected or not isinstance(replay.get('quartus_version'), str) or not replay['quartus_version']:
        raise ValueError('replay changed original execution facts')
    if fit.get('status') != 'PASS' or fit.get('failures') != [] or fit.get('blocked') != []:
        raise ValueError('offline fit verdict is not accepted')
    steps = original.get('steps', [])
    if [s.get('phase') for s in steps] != ['full_compile', 'timing_audit'] or original.get('native_remaining') != []:
        raise ValueError('missing compile/timing or native cleanup evidence')
    for step in steps:
        facts = [step.get(key) for key in ('start', 'end', 'timeout_seconds')]
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in facts):
            raise ValueError('missing or nonfinite native timing facts')
        start, end, timeout = facts
        duration = end - start
        if (type(step.get('exit_code')) is not int or step['exit_code'] != 0 or
                step.get('native_remaining') != [] or timeout <= 0 or
                not math.isfinite(duration) or not 0 < duration < timeout):
            raise ValueError('failed, late or uncleared native step')


def _check_rom(profile, mif_path, boot):
    """The ROM facts both binding forms prove: the selected MIF, the boot hex, the boot binary and the
    boot manifest carry the profile's digests; the manifest is the N2L1 producer contract naming the
    qualified protocol source; 256 x 128-bit hex rows equal the MIF word for word and are the packed
    boot binary."""
    hw = profile['hardware']
    mif = _read(mif_path, hw['rom_mif_sha256'], 32768).decode('ascii')
    hex_data = _read(boot/'n2l_boot_rom.hex', hw['rom_hex_sha256'], 16384)
    binary = _read(boot/'boot_loader.bin', hw['rom_bin_sha256'], 4096)
    boot_manifest = json.loads(_read(boot/'manifest.json', hw['boot_manifest_sha256'], 1 << 20))
    qualified = profile['provenance']['qualified_protocol']
    if (qualified['source_head'] != hw['source_head'] or
            boot_manifest.get('protocol') != 'N2L1' or
            boot_manifest.get('inputs', {}).get(qualified['path']) != qualified['sha256']):
        raise ValueError('qualified protocol does not match bound boot manifest')
    if profile['uart'] == current_uart():
        dts_path = 'src/nand2linux/sw/platform/nand2linux.dts'
        if boot_manifest.get('inputs', {}).get(dts_path) != _sha(_read(ROOT/dts_path, cap=65536)):
            raise ValueError('current UART policy requires matching boot DTS source')
        dtb_sha = boot_manifest.get('outputs', {}).get('nand2linux.dtb')
        _read(boot/'nand2linux.dtb', _digest(dtb_sha), 65536)
        if profile.get('dtb_role') and profile['payloads'][profile['dtb_role']] != dtb_sha:
            raise ValueError('current UART policy requires the matching built DTB payload')
    lines = hex_data.decode('ascii').splitlines()
    if len(lines) != 256 or any(not re.fullmatch('[0-9a-fA-F]{32}', line) for line in lines):
        raise ValueError('invalid ROM hex rows')
    mif_rows = re.findall(r'^\s*([0-9a-fA-F]+)\s*:\s*([0-9a-fA-F]{32});\s*$', mif, re.M)
    if (len(mif_rows) != len(lines) or any(int(address, 16) != i or word.lower() != lines[i].lower()
                                          for i, (address, word) in enumerate(mif_rows))):
        raise ValueError('selected MIF does not match ROM hex rows')
    if b''.join(bytes.fromhex(line)[::-1] for line in lines) != binary+bytes(4096-len(binary)):
        raise ValueError('ROM binary/hex mismatch')


def _console_files(files):
    """The console-synth manifest: every regular file of the retained run directory by confined
    relative path and digest."""
    if not isinstance(files, dict) or not files:
        raise ValueError('console-synth binding requires the run directory file manifest')
    for name, digest in files.items():
        _under('/', name)
        _digest(digest)


def _staged_qsf(compiled_text, staged_digest):
    """The compiled QSF must be the staged QSF followed only by Quartus's own bookkeeping lines."""
    # Windows Quartus rewrites line endings; raw compiled bytes remain hash-bound above.
    lines = compiled_text.replace('\r\n', '\n').split('\n')
    for count in range(len(lines), 0, -1):
        if not all(line == '' or QUARTUS_BOOKKEEPING.fullmatch(line) for line in lines[count:]):
            break
        if _sha(('\n'.join(lines[:count])+'\n').encode()) == staged_digest:
            return
    raise ValueError('compiled QSF is not the staged QSF plus Quartus bookkeeping')


def check_fit_summary(text, project):
    """quartus_fit's summary for the bound revision reports success."""
    lines = text.splitlines()
    if not any(re.fullmatch(r'Fitter Status : Successful - .+', line) for line in lines):
        raise ValueError('fit summary does not report a successful fit')
    if f'Revision Name : {project}' not in lines:
        raise ValueError('fit summary names another revision')


def check_sta_summary(text):
    """Every Timing Analyzer summary row is a complete Type/Slack/TNS triple with non-negative slack
    and zero TNS; setup and hold rows must be present; any other line fails closed (an unconstrained
    or N/A row is not proven timing)."""
    lines = [line.rstrip() for line in text.splitlines() if line.strip()]
    rows = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if re.fullmatch('-+', line) or line == 'Timing Analyzer Summary':
            index += 1
            continue
        kind = re.fullmatch(r'Type\s*:\s*(\S.*)', line)
        slack = re.fullmatch(r'Slack\s*:\s*(-?[0-9]+\.[0-9]+)', lines[index+1]) if index+1 < len(lines) else None
        tns = re.fullmatch(r'TNS\s*:\s*(-?[0-9]+\.[0-9]+)', lines[index+2]) if index+2 < len(lines) else None
        if not kind or not slack or not tns:
            raise ValueError('incomplete or unrecognized STA summary row: '+line[:80])
        if float(slack[1]) < 0 or float(tns[1]) != 0:
            raise ValueError('STA summary reports a timing violation: '+kind[1])
        rows.append(kind[1])
        index += 3
    if not any(' Setup ' in row for row in rows) or not any(' Hold ' in row for row in rows):
        raise ValueError('STA summary lacks setup or hold rows')
    return rows


def verify_console_synth(root, *, profile):
    """Console-built bitstream (`hardware.binding_form` console-synth-v1): the retained run directory
    of n2l_console_quartus.synthesize. Proves: every file of the directory carries its recorded
    digest and nothing was added (byte-identity with the approved profile); the console result is a
    clean success naming the bound SOF and stage manifest; the staged snapshot is the recorded input
    closure with the compiled QSF differing only by Quartus bookkeeping; the one ROM selection,
    MIF/hex/binary and the N2L1 boot manifest agree with the profile; the fitter succeeded and every
    timing summary row has non-negative slack and zero TNS; the SOF bytes hash to the bound digest.
    Does not prove: any replay or independent re-run; that the directory is the original run's
    output rather than an assembly of the same files (the reviewer establishes that when approving
    the profile SHA256); the source head (recorded provenance only); a live device state."""
    root = Path(root).absolute()
    if any(p.is_symlink() for p in (root, *root.parents)) or not root.is_dir():
        raise ValueError('console output directory missing or behind a symlink')
    hw = profile['hardware']
    paths = profile['binding']
    present = set()
    for path in root.rglob('*'):
        relative = path.relative_to(root).as_posix()
        if path.is_symlink():
            raise ValueError('symlink inside the console output directory: '+relative)
        if path.is_file():
            present.add(relative)
    recorded = hw['files']
    if present != set(recorded):
        missing = sorted(set(recorded)-present)[:5]
        extra = sorted(present-set(recorded))[:5]
        raise ValueError(f'console output directory differs from its recorded manifest: missing={missing} extra={extra}')
    for name, digest in recorded.items():
        _read(_under(root, name), digest, cap=1 << 30)
    result = json.loads(_read(_under(root, paths['result']), hw['result_sha256'], 1 << 20))
    _keys(result, CONSOLE_RESULT_KEYS)
    if (result['status'] != 'ok' or type(result['rc']) is not int or result['rc'] != 0 or
            type(result['errors']) is not int or result['errors'] != 0):
        raise ValueError('console synthesis result is not a clean success')
    if result['sof_sha256'] != hw['sof_sha256'] or result['stage_manifest_sha256'] != hw['stage_manifest_sha256']:
        raise ValueError('console result does not name the bound SOF/stage manifest')
    stage = _under(root, paths['stage'])
    inputs = json.loads(_read(stage/'inputs.json', hw['stage_manifest_sha256'], 1 << 20))
    project, qsf = inputs.get('project'), inputs.get('qsf')
    if inputs.get('profile') != 'cached' or not isinstance(project, str) or not re.fullmatch('[a-zA-Z0-9_]+', project):
        raise ValueError('unrecognized staged snapshot')
    if not isinstance(result['sof'], str) or Path(result['sof']).name != project+'.sof':
        raise ValueError('console result names another bitstream')
    qsf_path = _under(stage, qsf)
    files = inputs['files']
    if qsf not in files:
        raise ValueError('staged snapshot does not record its QSF')
    for name, digest in files.items():
        if name != qsf:
            _read(_under(stage, name), digest)
    qsf_text = _read(qsf_path, hw['compiled_qsf_sha256']).decode()
    _staged_qsf(qsf_text, files[qsf])
    if len(inputs['rom_images']) != 1:
        raise ValueError('ambiguous selected ROM')
    rom = next(iter(inputs['rom_images'].values()))
    if (rom['hex_sha256'], rom['mif_sha256'], rom['depth'], rom['data_width'], rom['line_count']) != (
            hw['rom_hex_sha256'], hw['rom_mif_sha256'], 256, 128, 256):
        raise ValueError('ROM geometry/hash binding mismatch')
    selection = 'set_parameter -name BOOT_ROM_HEX_NAME "'+rom['mif']+'"'
    qsf_lines = qsf_text.splitlines()
    if (rom['qsf_parameter_line'] != selection or qsf_lines.count(selection) != 1 or
            any(line.startswith('set_parameter -name BOOT_ROM_HEX_NAME ') and line != selection for line in qsf_lines)):
        raise ValueError('QSF does not select the bound MIF')
    if rom.get('hex') != 'n2l_boot_rom.hex' or files.get('boot/n2l_boot_rom.hex') != hw['rom_hex_sha256']:
        raise ValueError('staged snapshot does not carry the bound ROM hex')
    _check_rom(profile, _under(qsf_path.parent, rom['mif']), stage/'boot')
    outputs = qsf_path.parent/'output_files'
    _read(outputs/(project+'.sof'), hw['sof_sha256'])
    check_fit_summary(_read(outputs/(project+'.fit.summary'), hw['fit_summary_sha256'], 65536).decode(), project)
    check_sta_summary(_read(outputs/(project+'.sta.summary'), hw['sta_summary_sha256'], 1 << 20).decode())
    summary = {key: value for key, value in hw.items() if key != 'files'}
    summary['files_sha256'] = _sha(json.dumps(dict(recorded), sort_keys=True, separators=(',', ':')).encode())
    return dict(summary, profile_sha256=profile['profile_sha256'],
                meaning='retained console synthesis linkage only; no replay, live identity or authorization')


def prepare_hardware_image(paths, binding_root, *, profile=None):
    """Exact matched raw inputs of the profile's payload set (Linux: firmware/kernel/dtb plus rootfs
    provenance; monitor: the one monitor image); never a general ELF load."""
    profile = PROFILE if profile is None else profile
    if not isinstance(paths, dict) or set(paths) != set(profile['payloads']):
        raise ValueError('exact ' + '/'.join(profile['payloads']) + ' paths required')
    binding = verify_binding(binding_root, profile=profile)
    reservations = profile['reservations']
    segments = []
    provenance = {}
    for role, digest in profile['payloads'].items():
        cap = reservations[role][1]-reservations[role][0] if role in reservations else 64 << 20
        data = _read(paths[role], digest, cap)
        provenance[role] = {'sha256': digest, 'bytes': len(data)}
        if role in reservations:
            segments.append(Segment(role, reservations[role][0], data, digest))
    return prepare_image(segments, profile=profile), {'binding': binding, 'artifacts': provenance}




class Error(RuntimeError):
    """Operation failed; poison means target continuity is unknown."""


@dataclass(frozen=True)
class Segment:
    role: str
    address: int
    data: bytes
    sha256: str


@dataclass(frozen=True)
class Image:
    segments: tuple

    @property
    def padded_bytes(self):
        return sum((len(s.data) + 3) & ~3 for s in self.segments)


def prepare_image(segments, *, profile=None):
    """Validate caller-hashed segments against the profile's payload set (the default profile's
    firmware/kernel/dtb unless an explicitly loaded profile is given): exactly its roles, each at its
    reservation start, nonempty, inside its reservation, hash-exact, padded extents disjoint."""
    profile = PROFILE if profile is None else profile
    reservations, order = profile['reservations'], tuple(profile['roles'])
    rows = tuple(segments)
    if len(rows) != len(order):
        raise ValueError('exactly ' + ', '.join(order) + ' required')
    found = {}
    for row in rows:
        if not isinstance(row, Segment) or row.role not in reservations or row.role in found:
            raise ValueError('invalid/duplicate image role')
        start, end = reservations[row.role]
        if type(row.address) is not int or row.address != start:
            raise ValueError('wrong reservation start; loader workspace is excluded')
        if not isinstance(row.data, (bytes, bytearray, memoryview)):
            raise ValueError('artifact must be bytes-like')
        data = bytes(row.data)
        padded = (len(data) + 3) & ~3
        if not data or start % 4 or padded > end - start:
            raise ValueError('empty/oversized or unaligned artifact extent')
        if not isinstance(row.sha256, str) or hashlib.sha256(data).hexdigest() != row.sha256:
            raise ValueError('artifact SHA256 mismatch')
        found[row.role] = Segment(row.role, start, data, row.sha256)
    ordered = tuple(found[role] for role in order)
    for left, right in zip(ordered, ordered[1:]):
        if left.address + ((len(left.data) + 3) & ~3) > right.address:
            raise ValueError('padded extents overlap')
    return Image(ordered)


def _seconds(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError('finite positive budget required')
    return float(value)


class N2L1:
    def __init__(self, image, transport, *, clock, deadline, command_seconds=None, chunk_size=None, profile=None):
        if not isinstance(image, Image):
            raise ValueError('prepare_image result required')
        # The profile fixes the payload set (roles, reservations, entry/dtb) and the wire policy;
        # revalidate even a caller-constructed Image against it before storing any transport.
        self._profile = PROFILE if profile is None else profile
        self._image = prepare_image(image.segments, profile=self._profile)
        if command_seconds is None:
            command_seconds = self._profile['limits']['command_seconds']
        if chunk_size is None:
            chunk_size = self._profile['limits']['chunk_bytes']
        if type(chunk_size) is not int or chunk_size < 4 or chunk_size > 65536 or chunk_size % 4:
            raise ValueError('chunk_size must be aligned4..65536')
        if set(command_seconds) != set('PBWZRG'):
            raise ValueError('explicit P/B/W/Z/R/G command budgets required')
        self._budgets = {key: _seconds(value) for key, value in command_seconds.items()}
        if any(seconds > 60 for seconds in self._budgets.values()):
            raise ValueError('command budget exceeds60 seconds')
        self._deadline = _seconds(deadline)
        self._clock = clock
        self._last_time = self._clock_value()
        if self._last_time >= self._deadline:
            raise ValueError('whole deadline already expired')
        if self._deadline-self._last_time > self._profile['limits']['whole_seconds']:
            raise ValueError('whole budget exceeds profile ceiling')
        self._transport = transport
        self._chunk = chunk_size
        self._state = 'new'
        self._busy = False
        self._poisoned = False
        self._verified = 0
        self._commands = {key: 0 for key in 'PBWZRG'}

    @property
    def image(self):
        return self._image

    @property
    def poisoned(self):
        return self._poisoned

    @property
    def state(self):
        return self._state

    @property
    def verified_bytes(self):
        """Diagnostic prefix only; never a partial successful image."""
        return self._verified

    def _clock_value(self):
        now = self._clock()
        if isinstance(now, bool) or not isinstance(now, (float, int)) or not math.isfinite(now):
            raise Error('invalid monotonic clock')
        return float(now)

    def _check(self, end):
        if self._poisoned:
            raise Error('caller invalidated target continuity')
        now = self._clock_value()
        if now < self._last_time or now >= min(end, self._deadline):
            raise Error('clock regression or deadline exceeded')
        self._last_time = now
        return now

    @contextmanager
    def _operation(self, states):
        if self._poisoned or self._state not in states or self._busy:
            raise Error('operation forbidden in current session state')
        self._busy = True
        try:
            self._check(self._deadline)
            yield
            self._check(self._deadline)
        except BaseException:
            self._poisoned = True
            self._state = 'poisoned'
            raise
        finally:
            self._busy = False

    def _end(self, op):
        return min(self._deadline, self._check(self._deadline) + self._budgets[op])

    def _write(self, data, end):
        offset = 0
        while offset < len(data):
            self._check(end)
            count = self._transport.write(data[offset:], deadline=end)
            self._check(end)
            if type(count) is not int or not 0 < count <= len(data) - offset:
                raise Error('invalid/zero short-write progress; target uncertain')
            offset += count

    def _read(self, count, end):
        result = bytearray()
        while len(result) < count:
            self._check(end)
            data = self._transport.read(count - len(result), deadline=end)
            self._check(end)
            if not isinstance(data, bytes) or not 0 < len(data) <= count - len(result):
                raise Error('empty/invalid/truncated read progress')
            result.extend(data)
        return bytes(result)

    def _send(self, op, payload, end):
        self._commands[op] += 1
        self._write(op.encode('ascii') + payload, end)

    def _ack(self, end):
        ack = self._read(1, end)
        if ack != b'\x06':
            raise Error('NAK or unexpected ACK; no rollback or resynchronization')

    def _ping(self, end):
        self._send('P', b'', end)
        self._ack(end)
        if self._read(4, end) != b'N2L1':
            raise Error('wrong loader identity')
        self._check(end)

    def ping(self):
        with self._operation({'new', 'identified', 'fast', 'verified'}):
            self._ping(self._end('P'))
            if self._state == 'new':
                self._state = 'identified'

    def identify(self, current_baud):
        """Caller must establish external loader admission before this P."""
        uart = self._profile['uart']
        if current_baud not in (uart['control_baud'], uart['fast_baud']):
            raise ValueError('unsupported admitted baud')
        with self._operation({'new'}):
            self._ping(self._end('P'))
            self._state = 'fast' if current_baud == uart['fast_baud'] else 'identified'

    def poison(self):
        """Caller propagates transport/cancel/continuity loss; cannot be cleared."""
        self._poisoned = True
        self._state = 'poisoned'

    def switch_to_500k(self, *, set_baud, sleep):
        with self._operation({'identified'}):
            end = self._end('B')
            self._send('B', struct.pack('<H', self._profile['fast_divisor']), end)
            self._ack(end)
            self._guard(sleep, end)
            set_baud(self._profile['uart']['fast_baud'], deadline=end)
            self._check(end)
            self._guard(sleep, end)
            self._ping(end)
            self._state = 'fast'

    def switch_to_control(self, *, set_baud, sleep):
        """Return the ROM to the control baud after verification, before G (the monitor payload set):
        `B <control divisor>` at the fast rate, ACK, drain guard, host baud change, guard, P. The image
        stays verified; the following G, its ACK and the entered image's first bytes are all at the
        control rate, so no host baud change is needed after G."""
        with self._operation({'verified'}):
            end = self._end('B')
            self._send('B', struct.pack('<H', self._profile['control_divisor']), end)
            self._ack(end)
            self._guard(sleep, end)
            set_baud(self._profile['uart']['control_baud'], deadline=end)
            self._check(end)
            self._guard(sleep, end)
            self._ping(end)

    def _guard(self, sleep, end):
        guard = self._profile['uart']['guard_seconds']
        target = self._check(end) + guard
        if target >= end:
            raise Error('insufficient budget for baud drain guard')
        sleep(guard, deadline=end)
        if self._check(end) < target:
            raise Error('baud drain guard returned early')

    def _readback(self, address, data):
        end = self._end('R')
        self._send('R', struct.pack('<II', address, len(data)), end)
        self._ack(end)
        actual = self._read(len(data), end)
        crc = struct.unpack('<I', self._read(4, end))[0]
        if zlib.crc32(actual) != crc or actual != data:
            raise Error('readback CRC/bytes mismatch; no accepted partial image')
        self._check(end)

    def load_verified(self):
        with self._operation({'fast'}):
            self._state = 'loading'
            for segment in self.image.segments:
                padded = segment.data + bytes((-len(segment.data)) % 4)
                for offset in range(0, len(padded), self._chunk):
                    data = padded[offset:offset+self._chunk]
                    address = segment.address + offset
                    op = 'Z' if not any(data) else 'W'
                    end = self._end(op)
                    header = struct.pack('<II', address, len(data))
                    crc = zlib.crc32(data)
                    self._send(op, header if op == 'Z' else header + data + struct.pack('<I', crc), end)
                    self._ack(end)
                    if op == 'W' and struct.unpack('<I', self._read(4, end))[0] != crc:
                        raise Error('write CRC echo mismatch; mutation may have occurred')
                    self._check(end)
                    self._readback(address, data)
                    self._verified += len(data)
            if self._verified != self.image.padded_bytes:
                raise Error('incomplete declared image')
            self._state = 'verified'
        return {'verified_bytes': self._verified, 'commands': dict(self._commands),
                'meaning': 'CPU/cache-visible readback, not backing-SDRAM persistence'}

    def verify_existing(self):
        """No W/Z: rebuild entry authority from full current-image R comparison."""
        with self._operation({'fast'}):
            self._state = 'verifying'
            for segment in self.image.segments:
                padded = segment.data + bytes((-len(segment.data)) % 4)
                for offset in range(0, len(padded), self._chunk):
                    data = padded[offset:offset+self._chunk]
                    self._readback(segment.address+offset, data)
                    self._verified += len(data)
            if self._verified != self.image.padded_bytes:
                raise Error('incomplete existing image')
            self._state = 'verified'
        return {'verified_bytes': self._verified, 'commands': dict(self._commands),
                'meaning': 'CPU/cache-visible readback, not backing-SDRAM persistence'}

    def go(self):
        with self._operation({'verified'}):
            if self._verified != self.image.padded_bytes:
                raise Error('G requires entire predeclared image')
            end = self._end('G')
            self._state = 'go-attempted'
            # `G <entry> <dtb>`: the profile's entry reservation; a payload set without a dtb role
            # (the monitor) passes 0, which the image ignores (monitor/HAS.md "Placement and entry").
            profile = self._profile
            entry = profile['reservations'][profile['entry_role']][0]
            dtb = profile['reservations'][profile['dtb_role']][0] if profile['dtb_role'] else 0
            self._send('G', struct.pack('<II', entry, dtb), end)
            self._ack(end)
            self._check(end)
            self._state = 'boot-pending'
