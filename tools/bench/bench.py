#!/usr/bin/env python3
"""Board bench daemon: serve the LAN GUI and the owner-only local socket.

Setup (once per machine): `bin/bench --set-password`, `bin/bench --make-cert`,
then register the boards' device identities in the local `bench.json`.
`bin/bench --status` prints one read-only presence probe without serving.
"""
import argparse
import asyncio
import getpass
import importlib.metadata
import json
import os
import re
import ssl
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import registry  # noqa: E402
from auth import hash_password, write_private  # noqa: E402
from presence import Presence  # noqa: E402

VENV = 'workdir/bench/venv/bin/python'
AIOHTTP_MINIMUM = (3, 14)   # web.RequestKey; tools/bench/requirements.txt pins the tested release


def aiohttp_release():
    """The installed aiohttp release as a tuple, () when absent or unreadable; never imports it."""
    try:
        version = importlib.metadata.version('aiohttp')
    except importlib.metadata.PackageNotFoundError:
        return ()
    match = re.match(r'\d+(?:\.\d+)*', version)
    return tuple(int(part) for part in match.group(0).split('.')) if match else ()


def dependency_fallback():
    """Exec once into the bench venv unless this Python has aiohttp >= AIOHTTP_MINIMUM; never install."""
    have = aiohttp_release()
    if have >= AIOHTTP_MINIMUM:
        return
    if not os.environ.get('N2A_BENCH_REEXEC'):
        roots = [registry.ROOT]
        try:
            common = subprocess.run(['git', '-C', str(registry.ROOT), 'rev-parse', '--path-format=absolute',
                                     '--git-common-dir'], capture_output=True, text=True, timeout=10, check=True)
            roots.append(Path(common.stdout.strip()).parent)
        except (OSError, subprocess.SubprocessError):
            pass
        for root in dict.fromkeys(roots):
            python = root / VENV
            if python.is_file() and os.access(python, os.X_OK):
                env = dict(os.environ, N2A_BENCH_REEXEC='1')
                os.execve(str(python), [str(python), '-B', str(Path(__file__).resolve()), *sys.argv[1:]], env)
    found = 'aiohttp is not installed' if not have else f'aiohttp {".".join(map(str, have))} is too old'
    wanted = '.'.join(map(str, AIOHTTP_MINIMUM))
    raise SystemExit(f'bench needs aiohttp >= {wanted}, and {found} for {sys.executable}: create {VENV} '
                     'and install tools/bench/requirements.txt in it')


def ensure_dir(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    registry.check_private(directory, 'dir')


def set_password(directory):
    ensure_dir(directory)
    first = getpass.getpass('New bench password: ')
    if first != getpass.getpass('Repeat password: '):
        raise SystemExit('passwords differ; nothing changed')
    try:
        encoded = hash_password(first)
    except ValueError as exc:
        raise SystemExit(f'{exc}; nothing changed') from None
    write_private(directory / registry.PASSWORD_FILE, encoded + '\n')
    print(f'password hash written to {directory / registry.PASSWORD_FILE}')


def make_cert(directory, reg):
    """Self-signed P-256 certificate for the bind address and any configured origin hosts."""
    ensure_dir(directory)
    names = [f'IP:{reg.bind}'] + [f'DNS:{o.split("//", 1)[1].split(":")[0]}' for o in reg.origins]
    for name in (registry.CERT_FILE, registry.KEY_FILE):
        if (directory / name).exists():
            raise SystemExit(f'{directory / name} exists; remove it first to replace the certificate')
    previous = os.umask(0o077)
    try:
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt', 'ec_paramgen_curve:P-256',
                        '-nodes', '-days', '825', '-subj', '/CN=nand2anything bench',
                        '-addext', 'subjectAltName=' + ','.join(names),
                        '-keyout', str(directory / registry.KEY_FILE), '-out', str(directory / registry.CERT_FILE)],
                       check=True, timeout=60, stdout=subprocess.DEVNULL)
    finally:
        os.umask(previous)
    registry.check_private(directory / registry.KEY_FILE, 'file')
    print(f'certificate for {", ".join(names)} written to {directory}')


def status(reg):
    snapshot = asyncio.run(Presence(reg).probe())
    print(json.dumps(dict(boards={bid: dict(reg.boards[bid].public(), status=snapshot[bid]) for bid in snapshot},
                          warnings=list(reg.warnings)), indent=2))
    return 0


def serve(reg, diagnostics_dir=None, sof_library=None):
    missing = registry.missing_setup(reg.local_dir)
    if missing:
        print('bench is not set up; run: ' + ' && '.join(missing), file=sys.stderr)
        return 2
    dependency_fallback()
    from server import Bench, serve as run
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(reg.local_dir / registry.CERT_FILE, reg.local_dir / registry.KEY_FILE)
    password_hash = (reg.local_dir / registry.PASSWORD_FILE).read_text().strip()

    async def main():
        await run(Bench(reg, password_hash, loader_diagnostics_dir=diagnostics_dir, sof_library=sof_library), context, reg.local_dir / registry.SOCKET_FILE)
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    return 0


def parser():
    result = argparse.ArgumentParser(prog='bin/bench', description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    result.add_argument('--config-dir', help='local bench directory (default $N2A_BENCH_CONFIG or '
                                             '~/.config/nand2anything/bench)')
    result.add_argument('--loader-diagnostics-dir', help='existing private directory below workdir for bounded held-load failure records')
    result.add_argument('--sof-library', help='persistent SOF library (default ~/sof/nand2anything)')
    mode = result.add_mutually_exclusive_group()
    mode.add_argument('--set-password', action='store_true', help='store a new scrypt password hash')
    mode.add_argument('--make-cert', action='store_true', help='create a self-signed TLS certificate')
    mode.add_argument('--status', action='store_true', help='print one read-only presence probe and exit')
    return result


def main(argv=None):
    options = parser().parse_args(argv)
    try:
        if options.set_password:
            set_password(registry.local_dir(options.config_dir))
            return 0
        reg = registry.load(directory=options.config_dir)
        if options.make_cert:
            make_cert(reg.local_dir, reg)
            return 0
        if options.status:
            return status(reg)
        return serve(reg, options.loader_diagnostics_dir, options.sof_library)
    except (registry.RegistryError, ValueError, OSError, json.JSONDecodeError, subprocess.SubprocessError) as exc:
        print(f'bench: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
