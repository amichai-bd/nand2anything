"""Manual release-only recovery of a CLOSED, exited native UART reservation.

Never issues stage/finish permits, opens COM, kills processes or adopts a live
guardian. SQL recovery belongs to the caller's mandatory before_release callback.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace

from . import fpga_program_guardian as guardian, physical_uart as uart


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _native_exited(approved, original):
    from . import fpga_program as fpga
    client = guardian.Client.__new__(guardian.Client)
    client.fpga, client.approved = fpga, approved
    client.output = Path(approved['output'])
    client.lease = SimpleNamespace(record=original)
    client.convert = lambda path: fpga._windows(path, approved['spec'].get('wsl_distro'))
    if client.inspect():
        raise ValueError('native guardian is still alive; manual release is blocked')


def _guard_path(approved):
    return uart.ownership_directory(approved['root']) / (uart.canonical_port(approved['spec']['uart_port']) + '.json')


def preview(approved, descriptor):
    from . import fpga_program as fpga
    if ('native_python' not in approved['spec'] or set(descriptor) !=
            {'plan_sha256', 'output', 'record', 'config_sha256'}
            or descriptor['plan_sha256'] != approved['plan_sha256'] or descriptor['output'] != approved['output']):
        raise ValueError('original native reservation does not match approved plan')
    original = descriptor['record']
    required = {'port', 'token', 'state', 'approval_id', 'owner', 'native_pid_start_token'}
    if (set(original) != required or original['state'] != 'OPEN'
            or original['port'] != uart.canonical_port(approved['spec']['uart_port'])
            or original['owner'] != 'shared-physical-programmer'):
        raise ValueError('original immutable OPEN reservation required')
    uart._identity(original['native_pid_start_token'], original['token'])
    guard_bytes = fpga._regular(_guard_path(approved), 16384)
    current = json.loads(guard_bytes)
    if (current.get('state') not in ('OPEN', 'UNKNOWN') or set(current) - required - {'reason'}
            or any(current.get(key) != value for key, value in original.items() if key != 'state')):
        raise ValueError('current guard no longer matches immutable original ownership')
    config_bytes = fpga._regular(Path(approved['output']) / 'guardian.request.json', 65536)
    config = json.loads(config_bytes)
    if (_hash(config_bytes) != descriptor['config_sha256'] or config.get('token') != original['token']
            or config.get('port') != original['port']):
        raise ValueError('original guardian configuration changed')
    closed_bytes = fpga._regular(Path(approved['output']) / 'guardian.closed.json', 16384)
    closed = json.loads(closed_bytes)
    expected = {key: original[key] for key in ('port', 'token', 'native_pid_start_token')} | dict(state='CLOSED')
    if closed != expected:
        raise ValueError('matching native CLOSED receipt required')
    _native_exited(approved, original)
    return dict(schema_version=1, plan_sha256=approved['plan_sha256'], descriptor_sha256=fpga._hash(descriptor),
                guard_sha256=_hash(guard_bytes), closed_sha256=_hash(closed_bytes),
                config_sha256=_hash(config_bytes), native_identity=original['native_pid_start_token'],
                completion=dict(closed=closed, native_exit_verified=True))


def release(approved, descriptor, expected, *, before_release):
    if not callable(before_release):
        raise ValueError('mandatory durable SQL recovery callback required')
    path = _guard_path(approved)
    uart._no_links(path)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        # Serialize cooperating recovery attempts; never wait for another one.
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        opened = os.fstat(fd)
        if preview(approved, descriptor) != expected:
            raise ValueError('recovery evidence changed before durable audit')
        before_release(expected)
        if preview(approved, descriptor) != expected:
            raise ValueError('recovery evidence changed after durable audit; guard retained')
        current = os.stat(path, follow_symlinks=False)
        if (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino):
            raise ValueError('recovery guard was replaced; retain current ownership')
        path.unlink()  # Final ownership mutation; no SQL calls follow.
        uart._sync(path.parent)
        return expected
    finally:
        os.close(fd)
