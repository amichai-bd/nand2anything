"""Shared, explicitly authorized SOF SRAM programmer for dashboard and TUI.

No public execution CLI. The caller owns campaign approval, resource locks and
mandatory history. Both authorization and recording callbacks are required.
Vendor argv: docs.altera.com/r/docs/864466/current/usb-blaster-iii-fpga-development-cable-user-guide/command-line-programming-your-fpga-with-the-usb-blaster-iii-fpga-development-cable
JTAG discovery: docs.altera.com/r/docs/683528/18.1/intel-quartus-prime-standard-edition-user-guide-programmer/the-jtagconfig-debugging-tool
"""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
import uuid

from . import fpga_program_native as native
from . import fpga_program_guardian as guardian, physical_uart

HELPER = Path(native.__file__).resolve()
MAX_SOF_BYTES = 64 * 1024 * 1024
_UNRESOLVED = []  # Keep native helper handles; timeout never means termination.
NativeBusy = guardian.NativeBusy


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _regular(path, maximum):
    path = Path(path).absolute()
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError('linked input/output paths are unsupported')
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum:
            raise ValueError('input must be a bounded nonempty regular file')
        data = stream.read(maximum + 1)
    if len(data) != info.st_size:
        raise ValueError('input changed during read')
    return data


def _tool(value):
    if not isinstance(value, dict) or set(value) != {'path', 'sha256'}:
        raise ValueError('explicit tool path/hash required')
    path = Path(value['path'])
    if not path.is_absolute() or not re.fullmatch('[0-9a-f]{64}', value['sha256']):
        raise ValueError('absolute pinned tool required')
    if hashlib.sha256(_regular(path, 512*1024*1024)).hexdigest() != value['sha256']:
        raise ValueError('tool identity changed')
    return dict(path=str(path), sha256=value['sha256'])


def _windows(path, distro):
    path = Path(path)
    if len(path.parts) >= 4 and path.parts[1] == 'mnt' and re.fullmatch('[a-zA-Z]', path.parts[2]):
        return path.parts[2].upper() + ':\\' + '\\'.join(path.parts[3:])
    if not re.fullmatch('[A-Za-z0-9_.-]{1,80}', distro or ''):
        raise ValueError('explicit WSL distribution required for Windows-accessible paths')
    return '\\\\wsl.localhost\\' + distro + str(path).replace('/', '\\')


def parse_chain(text):
    """Plain jtagconfig output only; malformed, ambiguous and diagnostic lines fail."""
    if not isinstance(text, str) or not text or len(text) > 65536:
        raise ValueError('missing or oversized JTAG identity')
    result = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        cable = re.fullmatch(r'([1-9][0-9]*)\) ([A-Za-z0-9 _.:/+()\[\]\\-]{1,160})', raw)
        if cable:
            result.append(dict(index=int(cable[1]), cable=cable[2], chain=[]))
            continue
        device = re.fullmatch(r'\s+([0-9A-Fa-f]{8})\s+([A-Za-z0-9_().|/+ -]{1,160})', raw)
        if device and result and device[1].upper() not in ('00000000', 'FFFFFFFF'):
            result[-1]['chain'].append(dict(idcode=device[1].upper(), name=device[2].strip()))
            continue
        raise ValueError('unrecognized JTAG identity line')
    if (not result or any(not item['chain'] or len(item['chain']) > 32 for item in result)
            or len({item['index'] for item in result}) != len(result)
            or len({item['cable'] for item in result}) != len(result)):
        raise ValueError('ambiguous or empty JTAG chain')
    return result


def plan(root, spec, output):
    """Read pinned local files only; no directory creation or device discovery."""
    return _plan(root, spec, output)


def _plan(root, spec, output, *, reserved=False):
    root = Path(root).resolve(strict=True)
    output = Path(output).absolute()
    required = {'programmer', 'jtagconfig', 'cable', 'chain', 'device_position', 'device',
                'sof', 'timeout_seconds', 'discovery_timeout_seconds'}
    if not isinstance(spec, dict) or not required <= set(spec) or set(spec) - required - {'native_python', 'wsl_distro', 'uart_port'}:
        raise ValueError('invalid programmer specification')
    if ('..' in output.parts or not output.is_relative_to(root / 'workdir') or output == root / 'workdir'
            or (output.exists() and not reserved) or any(p.is_symlink() for p in (output, *output.parents))
            or any(c in str(output) for c in ';@\r\n\x00')):
        raise ValueError('fresh confined workdir output required')
    spec = json.loads(json.dumps(spec))
    for name in ('programmer', 'jtagconfig'):
        spec[name] = _tool(spec[name])
    for name in ('timeout_seconds', 'discovery_timeout_seconds'):
        value = spec[name]
        if type(value) not in (float, int) or not math.isfinite(value) or not 0 < value <= 3600:
            raise ValueError('finite positive deadline up to 3600 seconds required')
    if not isinstance(spec['device'], str) or not re.fullmatch('[A-Za-z0-9_-]{1,80}', spec['device']):
        raise ValueError('exact project device binding required')
    if not isinstance(spec['chain'], list) or not spec['chain']:
        raise ValueError('approved ordered chain required')
    rendered = '1) ' + spec['cable'] + '\n'
    for row in spec['chain']:
        if not isinstance(row, dict) or set(row) != {'idcode', 'name'}:
            raise ValueError('exact chain row required')
        rendered += '  ' + row['idcode'] + ' ' + row['name'] + '\n'
    canonical = parse_chain(rendered)[0]
    if canonical['chain'] != spec['chain'] or type(spec['device_position']) is not int or not 1 <= spec['device_position'] <= len(spec['chain']):
        raise ValueError('canonical chain and selected device position required')
    if not isinstance(spec['sof'], dict) or set(spec['sof']) != {'path', 'sha256'}:
        raise ValueError('pinned SOF path/hash required')
    image = Path(spec['sof']['path'])
    if not image.is_absolute() or image.suffix.lower() != '.sof':
        raise ValueError('only absolute .sof SRAM image is supported')
    data = _regular(image, MAX_SOF_BYTES)
    if hashlib.sha256(data).hexdigest() != spec['sof']['sha256']:
        raise ValueError('approved SOF bytes changed')
    windows = 'native_python' in spec
    if windows:
        spec['native_python'] = _tool(spec['native_python'])
        if physical_uart.canonical_port(spec.get('uart_port')) != spec['uart_port']:
            raise ValueError('canonical native UART binding required')
    elif any(spec[name]['path'].lower().endswith('.exe') for name in ('programmer', 'jtagconfig')):
        raise ValueError('Windows tools require pinned native Python receipt helper')
    convert = (lambda path: _windows(path, spec.get('wsl_distro'))) if windows else str
    snapshot = output / 'approved.sof'
    helper_sha = native.digest(HELPER)
    result = dict(schema_version=1, root=str(root), output=str(output), spec=spec,
                  sof_bytes=len(data), snapshot=str(snapshot), helper_sha256=helper_sha,
                  cancellation='finish-active; never kill programmer; deadline leaves UNKNOWN resource hold',
                  identify_argv=[convert(spec['jtagconfig']['path'])],
                  program_argv=[convert(spec['programmer']['path']), '-c', spec['cable'], '-m', 'jtag',
                                '-o', f"p;{convert(snapshot)}@{spec['device_position']}"])
    if windows:
        result.update(guardian_sha256=native.digest(guardian.__file__),
                      uart_sha256=native.digest(physical_uart.__file__))
    result['plan_sha256'] = _hash(result)
    return result


def _read_receipt(path):
    return json.loads(_regular(path, 65536))


def acquire(approved, *, authorization, authorize, event):
    """Reserve native COM at explicit launch; return server-owned queued descriptor.

    The caller must durably store this descriptor. Failure storing it does not
    permit releasing or reconstructing the reservation automatically.
    """
    if 'native_python' not in approved['spec']:
        raise ValueError('native Windows UART reservation required')
    if not authorization or not callable(authorize) or not callable(event):
        raise ValueError('server approval and recorder required')
    if plan(approved['root'], approved['spec'], approved['output']) != approved:
        raise ValueError('approved plan changed')
    authorize(authorization, approved)
    event(dict(kind='programmer-approved', plan_sha256=approved['plan_sha256']))
    _snapshot(approved)
    spec = approved['spec']
    convert = lambda path: _windows(path, spec.get('wsl_distro'))
    session = guardian.Client(approved, authorization, authorize, event, convert)
    try:
        proof = session.wait_open(spec['discovery_timeout_seconds'])
        event(dict(kind='uart-open', **proof))
        return session.descriptor()
    finally:
        if session.helper is not None and session.helper.poll() is None:
            _UNRESOLVED.append(session.helper)


def validate_reserved(approved, reservation):
    """Passive exact-reservation revalidation; no native process or device probe.

    Server approval identity/state validation remains the caller's obligation.
    This does not authorize attaching an interrupted campaign.
    """
    guardian.validate_descriptor(approved, reservation, reservation['record']['approval_id'])
    fresh = _plan(approved['root'], approved['spec'], approved['output'], reserved=True)
    if fresh != approved or native.digest(approved['snapshot']) != approved['spec']['sof']['sha256']:
        raise ValueError('reserved approved inputs changed')
    return fresh


def _snapshot(approved):
    output = Path(approved['output'])
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    data = _regular(approved['spec']['sof']['path'], MAX_SOF_BYTES)
    if hashlib.sha256(data).hexdigest() != approved['spec']['sof']['sha256']:
        raise ValueError('SOF changed before snapshot')
    with Path(approved['snapshot']).open('xb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(approved['snapshot'], 0o400)


def close_native(approved, reservation, *, authorization, authorize, event):
    """After durable terminal history, close COM but retain the shared guard."""
    authorize(authorization, approved)
    event(dict(kind='uart-close-authorized', plan_sha256=approved['plan_sha256']))
    convert = lambda path: _windows(path, approved['spec'].get('wsl_distro'))
    session = guardian.Client.attach(approved, reservation, authorization, convert, completing=True)
    return session.close_native()


def abort_reserved(approved, reservation, *, authorization, authorize, event):
    """Cancel only an untouched queued reservation, without executing tools.

    The server must hold its admission lock and authorize the original QUEUED
    campaign. Any action/attachment evidence requires manual recovery instead.
    Source drift never makes this an authorization to identify or program.
    """
    if not isinstance(authorization, str) or not authorization or not callable(authorize) or not callable(event):
        raise ValueError('server approval and mandatory recorder required')
    authorize(authorization, approved)
    guardian.validate_descriptor(approved, reservation, authorization)
    output = Path(approved['output'])
    def untouched():
        for stage in ('identify', 'program'):
            for suffix in ('permit.json', 'request.json', 'intent.json', 'owner.json', 'result.json', 'unknown.json'):
                if os.path.lexists(output / (stage + '.' + suffix)):
                    raise ValueError('reservation has stage evidence; manual recovery required')
        for name in ('result.json', 'guardian.finish.json', 'guardian.closed.json', 'guardian.unknown.json'):
            if os.path.lexists(output / name):
                raise ValueError('reservation already terminal or uncertain; manual recovery required')
    untouched()
    event(dict(kind='reserved-cancellation-authorized', plan_sha256=approved['plan_sha256']))
    convert = lambda path: _windows(path, approved['spec'].get('wsl_distro'))
    session = guardian.Client.attach(approved, reservation, authorization, convert)
    untouched()
    result = dict(status='CANCELLED', actual_program_result='NOT_STARTED', hold=True,
                  cancellation_requested=True, release_deferred=True, process_identity=None,
                  uart_open=dict(port=session.lease.port, token=session.lease.token, state='OPEN',
                                 native_pid_start_token=session.lease.record['native_pid_start_token']),
                  logs=[], receipt=str(output / 'result.json'))
    native.receipt(output / 'result.json', result)
    try:
        event(dict(kind='programmer-result', **result))
    except Exception as error:
        result.update(status='UNKNOWN', recording_error=str(error), reason='mandatory cancellation recording failed')
        native.receipt(output / 'result.json', result)
    return result


def release_guard(approved, reservation, completion, *, authorization, authorize, event):
    """After durable CLOSED/exit history, remove only the exact native guard."""
    authorize(authorization, approved)
    event(dict(kind='uart-guard-release-authorized', plan_sha256=approved['plan_sha256'], completion=completion))
    guardian.validate_descriptor(approved, reservation, authorization)
    session = guardian.Client.__new__(guardian.Client)
    session.fpga = sys.modules[__name__]
    session.approved = approved
    session.output = Path(approved['output'])
    session.convert = lambda path: _windows(path, approved['spec'].get('wsl_distro'))
    session.lease = physical_uart.Lease.attach(approved['root'], approved['spec']['uart_port'], reservation['record'])
    return session.release_guard(completion)


def recovery_preview(approved_native, original_descriptor):
    """Manual release-only proof; no COM opening, finish permit or tool action."""
    from . import physical_uart_recovery
    return physical_uart_recovery.preview(approved_native, original_descriptor)


def release_recovered(approved_native, original_descriptor, expected_proof, *, before_release):
    """Fresh-verify, record mandatory recovery audit, then remove exact guard."""
    from . import physical_uart_recovery
    return physical_uart_recovery.release(approved_native, original_descriptor, expected_proof,
                                         before_release=before_release)


def execute(approved, *, authorization, authorize, event, cancel_requested=lambda: False, reservation=None,
            defer_release=False):
    """Execute under caller-owned approval/resources; retain UNKNOWN on any doubt."""
    if not isinstance(authorization, str) or not authorization or not callable(authorize) or not callable(event):
        raise ValueError('server authorization token and recording callbacks required')
    if defer_release and reservation is None:
        raise ValueError('deferred completion requires server-owned reservation descriptor')
    if reservation is not None:
        guardian.validate_descriptor(approved, reservation, authorization)
    fresh = _plan(approved['root'], approved['spec'], approved['output'], reserved=reservation is not None)
    if fresh != approved:
        raise ValueError('approved plan changed; fresh campaign confirmation required')
    authorize(authorization, approved)
    event(dict(kind='programmer-approved', plan_sha256=approved['plan_sha256']))
    if cancel_requested() and reservation is None:
        return dict(status='CANCELLED', actual_program_result='NOT_STARTED', hold=False,
                    cancellation_requested=True, logs=[], receipt=None, process_identity=None)
    output = Path(approved['output'])
    if reservation is None:
        _snapshot(approved)
    elif native.digest(approved['snapshot']) != approved['spec']['sof']['sha256']:
        raise ValueError('reserved image snapshot changed')
    spec = approved['spec']
    windows = 'native_python' in spec
    convert = (lambda path: _windows(path, spec.get('wsl_distro'))) if windows else str
    result = dict(status='FAIL', actual_program_result='NOT_STARTED', hold=False,
                  cancellation_requested=False, process_identity=None, logs=[], receipt=str(output / 'result.json'))
    session = None
    if windows:
        try:
            session = (guardian.Client.attach(approved, reservation, authorization, convert) if reservation is not None
                       else guardian.Client(approved, authorization, authorize, event, convert))
            result['uart_open'] = (dict(port=session.lease.port, token=session.lease.token, state='OPEN',
                native_pid_start_token=session.lease.record['native_pid_start_token']) if reservation is not None
                else session.wait_open(spec['discovery_timeout_seconds']))
            event(dict(kind='uart-open', **result['uart_open']))
        except Exception as error:
            result.update(status='UNKNOWN', hold=True, reason=str(error))
            if session and session.helper and session.helper.poll() is None:
                _UNRESOLVED.append(session.helper)
            native.receipt(output / 'result.json', result)
            return result
    for stage in ('identify', 'program'):
        if cancel_requested():
            result.update(status='CANCELLED', cancellation_requested=True)
            break
        authorize(authorization, approved)
        _tool(spec['jtagconfig' if stage == 'identify' else 'programmer'])
        if native.digest(HELPER) != approved['helper_sha256'] or native.digest(approved['snapshot']) != spec['sof']['sha256']:
            raise ValueError('staged image/helper identity changed')
        event(dict(kind='stage-start', stage=stage, argv=approved[stage + '_argv']))
        token = uuid.uuid4().hex
        tool = spec['jtagconfig' if stage == 'identify' else 'programmer']
        request = dict(stage=stage, tool=convert(tool['path']), tool_sha256=tool['sha256'],
                       cable=spec['cable'], device_position=spec['device_position'],
                       sof=convert(approved['snapshot']), sof_sha256=spec['sof']['sha256'],
                       token=token, helper_sha256=approved['helper_sha256'], output=convert(output))
        request_path = output / (stage + '.request.json')
        if session:
            request = session.requests[stage]
            token = request['token']
        else:
            native.receipt(request_path, request)
        launcher = spec['native_python']['path'] if windows else sys.executable
        if windows:
            _tool(spec['native_python'])
        if cancel_requested():
            result.update(status='CANCELLED', cancellation_requested=True)
            break
        if session:
            session.permit(stage)
            helper = session.helper
        else:
            with (output / (stage + '.helper.log')).open('xb') as log:
                helper = subprocess.Popen([launcher, '-I', '-B', convert(HELPER), convert(request_path)],
                                          stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                          start_new_session=True)
        result['logs'].append(str(output / (stage + '.log')))
        deadline = time.monotonic() + spec['discovery_timeout_seconds' if stage == 'identify' else 'timeout_seconds']
        terminal = None
        try:
            while time.monotonic() < deadline:
                if cancel_requested() and not result['cancellation_requested']:
                    result['cancellation_requested'] = True
                    event(dict(kind='cancellation-requested', stage=stage, behavior='finish-active'))
                owner_path = output / (stage + '.owner.json')
                if owner_path.exists():
                    owner = _read_receipt(owner_path)
                    if owner['token'] != token:
                        raise ValueError('native process receipt identity mismatch')
                    result['process_identity'] = owner['identity']
                unknown_path = output / (stage + '.unknown.json')
                if unknown_path.exists():
                    unknown = _read_receipt(unknown_path)
                    if unknown['token'] != token:
                        raise ValueError('native uncertainty receipt identity mismatch')
                    result['process_identity'] = unknown['identity']
                    raise ValueError('native helper failed recording; inspect retained ownership evidence')
                terminal_path = output / (stage + '.result.json')
                if terminal_path.exists():
                    terminal = _read_receipt(terminal_path)
                    if (terminal['token'] != token or terminal['identity'] != result['process_identity']
                            or terminal['argv'] != approved[stage + '_argv']
                            or type(terminal['returncode']) is not int
                            or terminal.get('tree_terminal') is not True
                            or terminal['actual_result'] != ('PASS' if terminal['returncode'] == 0 else 'FAIL')):
                        raise ValueError('invalid native completion receipt')
                    if stage == 'program':
                        result['actual_program_result'] = terminal['actual_result']
                    if (session and session.exited()) or (not session and helper.wait(timeout=2) != 0):
                        raise ValueError('native helper exited abnormally after completion receipt')
                    break
                if helper is not None and helper.poll() is not None:
                    break
                time.sleep(.02)
            if terminal is None:
                raise ValueError('native completion unavailable by deadline; manual ownership recovery required')
            if stage == 'program':
                result['actual_program_result'] = terminal['actual_result']
            event(dict(kind='stage-finish', **terminal))
            if terminal['actual_result'] != 'PASS':
                result.update(status='FAIL', hold=stage == 'program')
                break
            if stage == 'identify':
                chains = parse_chain(_regular(output / 'identify.log', 65536).decode('ascii'))
                matches = [item for item in chains if item['cable'] == spec['cable']]
                if len(matches) != 1 or matches[0]['chain'] != spec['chain']:
                    raise ValueError('fresh cable/device identity differs from campaign approval')
                event(dict(kind='device-verified', cable=spec['cable'], chain=matches[0]['chain']))
            else:
                result['status'] = 'PASS'
        except Exception as error:
            if helper is not None and helper.poll() is None:
                _UNRESOLVED.append(helper)
            result.update(status='UNKNOWN', hold=True, reason=str(error))
            if stage == 'program' and terminal is None:
                result['actual_program_result'] = 'UNKNOWN'
            break
    release_ready = bool(session and not result['hold'])
    if release_ready:
        result['hold'] = True  # UART is still open until recorded finish permission.
        if defer_release:
            result['release_deferred'] = True
    native.receipt(output / 'result.json', result)
    try:
        event(dict(kind='programmer-result', **result))
    except Exception as error:
        result.update(status='UNKNOWN', hold=True, recording_error=str(error),
                      reason='mandatory programmer-result recording failed')
        native.receipt(output / 'result.json', result)
    if release_ready and not result.get('recording_error') and not defer_release:
        try:
            result['uart_completion'] = session.finish()
            result['hold'] = False
            native.receipt(output / 'result.json', result)
        except Exception as error:
            result.update(status='UNKNOWN', hold=True, reason=str(error))
            native.receipt(output / 'result.json', result)
    if session and session.helper is not None and result['hold'] and session.helper.poll() is None and session.helper not in _UNRESOLVED:
        _UNRESOLVED.append(session.helper)
    return result
