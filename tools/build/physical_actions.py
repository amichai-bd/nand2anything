"""Finite physical action catalog and passive, hash-bound dashboard previews.

Bindings are machine-local data, not command recipes. Reading a binding never
enumerates devices, opens a serial port or starts a process. Admission/execution
belongs to the shared campaign supervisor, not this catalog.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid

from . import fpga_program, physical_contract, physical_uart

PROGRAM = 'physical:program-sram'
EFFECTS = ('Replace the running FPGA SRAM image.',
           'Lose the current Linux session and volatile RAM files.',
           'Opening or closing the exclusive UART handle may restore driver line settings.',
           'No flash programming, power cycle, file transfer or automatic Linux reload.')
NATIVE_REQUIRED = 'A pinned native Windows Python guardian is required for exclusive UART ownership.'
BENCH_POLICY = ('Launch confirmation declares an exclusive bench session: no other '
                'JTAG tools are running or will be started during this campaign. '
                'Shared dashboard/TUI ownership and an exclusive native UART handle '
                'are required. Arbitrary JTAG clients are not software-excluded; '
                'Quartus may wait if an external client appears.')


def actions():
    """Unsupported actions stay visible; no arbitrary command entry point."""
    return [dict(id=PROGRAM, name='Program approved SRAM image', owner='shared',
                 available=True, reason='Requires exact local binding and explicit exclusive-bench launch approval.', effects=list(EFFECTS),
                 safe_cancel='finish-active'),
            dict(id='physical:warm-reset', name='Warm reset', owner='project',
                 available=False, reason='No qualified reset adapter registered.',
                 effects=['Reset policy and effects require a project-owned adapter.'],
                 safe_cancel='unsupported')]


def _uart_observation(root, port, reservation):
    """Known cooperative owners can reject; absence never proves native freedom."""
    directory = physical_uart.ownership_directory(root)
    guest = directory / ('guest-' + hashlib.sha256(os.fsencode(port)).hexdigest() + '.json')
    if os.path.lexists(guest):
        return 'unknown'
    path = directory / (port + '.json')
    if not os.path.lexists(path):
        return 'unobserved'
    try:
        record = physical_uart._read(path)
    except (OSError, ValueError):
        return 'unknown'
    if not isinstance(record, dict):
        return 'unknown'
    if reservation is not None and record == reservation.get('record'):
        # Repreview of our own queued reservation is not a new owner. Native
        # attachment still checks identity before any tool permit.
        return 'unobserved'
    return 'busy' if record.get('state') in ('OPEN', 'STARTING') else 'unknown'


def preview(root, action_id, binding_path, *, campaign_id=None, reservation=None, native_plan=None):
    if action_id != PROGRAM:
        raise ValueError('unsupported physical action; no command recipe accepted')
    root = Path(root).resolve(strict=True)
    cid = campaign_id or uuid.uuid4().hex
    if not isinstance(cid, str) or re.fullmatch('[0-9a-f]{32}', cid) is None:
        raise ValueError('invalid campaign identity')
    path = Path(binding_path).absolute()
    raw = fpga_program._regular(path, 65536)
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('duplicate binding key')
            result[key] = value
        return result
    binding = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(binding, dict) or set(binding) != {'programmer', 'uart'}:
        raise ValueError('binding requires exactly programmer and uart')
    port = binding['uart']
    if not isinstance(port, str) or re.fullmatch('COM[1-9][0-9]{0,3}', port) is None:
        raise ValueError('canonical Windows COM port binding required')
    output = root / 'workdir/campaigns' / cid / hashlib.sha256(PROGRAM.encode()).hexdigest()[:20]
    # Launch-time native acquisition may precede queued executor dispatch. Its
    # receipts must not pre-create the executor's once-only campaign directory.
    reservation_output = root / 'workdir/physical-reservations' / cid
    native_spec = dict(binding['programmer'])
    if 'native_python' in native_spec:
        if native_spec.get('uart_port', port) != port:
            raise ValueError('native and binding UART identities differ')
        native_spec['uart_port'] = port
    if reservation is None:
        native = fpga_program.plan(root, native_spec, reservation_output)
    else:
        if (not isinstance(native_plan, dict) or native_plan['spec'] != native_spec
                or native_plan['root'] != str(root) or native_plan['output'] != str(reservation_output)):
            raise ValueError('reserved plan no longer matches the local binding')
        native = fpga_program.validate_reserved(native_plan, reservation)
    spec = native['spec']
    missing = [] if 'native_python' in spec else [NATIVE_REQUIRED]
    # Physical identity is shared across worktrees; display strings are not paths.
    cable_key = hashlib.sha256(spec['cable'].encode()).hexdigest()
    resources = (f'fpga:jtag:{cable_key}', f'uart:{port}')
    ownership = {resource: 'unobserved' for resource in resources}
    ownership[f'uart:{port}'] = _uart_observation(root, port, reservation)
    if ownership[f'uart:{port}'] in ('busy', 'unknown'):
        missing.append('UART has a recorded owner or unresolved quarantine; release/recover it before a new launch.')
    tools = {spec[key]['path']: spec[key]['sha256']
             for key in ('programmer', 'jtagconfig', 'native_python') if key in spec}
    # argv uses native Windows syntax; bind that exact executable identity too.
    tools[native['program_argv'][0]] = spec['programmer']['sha256']
    python = str(Path(sys.executable).resolve(strict=True))
    tools[python] = hashlib.sha256(fpga_program._regular(python, 512 * 1024 * 1024)).hexdigest()
    inputs = {str(path): hashlib.sha256(raw).hexdigest(),
              str(fpga_program.HELPER): native['helper_sha256'],
              'policy:exclusive-bench-session': hashlib.sha256(BENCH_POLICY.encode()).hexdigest()}
    images = {spec['sof']['path']: spec['sof']['sha256']}
    action = physical_contract.Action(
        PROGRAM, 'shared', 'wiki/tools/build/SPEC.md', tuple(native['program_argv']),
        resources, EFFECTS, spec['timeout_seconds'], 'finish-active',
        tuple(images), tuple(inputs), tuple(tools))
    contract = physical_contract.preview(
        {PROGRAM: action}, [PROGRAM], campaign_id=cid,
        device=dict(device=spec['device'], cable=spec['cable'],
                    chain=json.dumps(spec['chain'], sort_keys=True, separators=(',', ':'))),
        images=images, tools=tools, inputs=inputs,
        ownership=ownership)
    # Local-file identity is observed; live identity/ownership is deliberately
    # unobserved. Absence of a cooperative record never means a device is free.
    return dict(kind='physical', root=str(root), campaign_id=cid,
                python=python, environment={key: os.environ[key] for key in
                    ('PATH', 'HOME', 'LANG', 'LC_ALL', 'TZ', 'WSL_DISTRO_NAME', 'WSLENV') if key in os.environ},
                id=contract['digest'], resources=list(resources),
                physical_plan=contract, programmer_plan=native,
                binding_path=str(path), available=not missing, reason='; '.join(missing),
                approval_note='This preview performs no device access. ' + BENCH_POLICY,
                jobs=[dict(id=PROGRAM, argv=native['program_argv'],
                           timeout=spec['timeout_seconds'], workers=1, heavy=False,
                           dependencies=[], output=str(output), typical_seconds=None,
                           missing_prerequisites=missing,
                           stages=[dict(name=name, status='unavailable', elapsed=None)
                                   for name in ('identify', 'program')])])
