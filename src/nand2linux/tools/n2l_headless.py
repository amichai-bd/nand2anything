"""Headless board actions for agents: boot Linux over boot DMA, type over JTAG.

    python3 -m src.nand2linux.tools.n2l_headless boot --firmware FW --kernel IMAGE --dtb DTB [--run CMD]... [--yes]
    python3 -m src.nand2linux.tools.n2l_headless type 'uname -a' [--yes]

`boot` drives exactly the console's `/dma-load` + `/confirm` path (the same
`n2l_console_dma.read_plan` and `Session.dma_load`), then the Session's Linux
sync and one `exec` per `--run` command. The board must be freshly programmed
and waiting in its loader (LOADER_READY). `type` sends one line through the
product JTAG keyboard with the same transport, Session and scan-code
translation the console's keyboard worker uses.

Without `--yes` each command only validates its inputs, prints the offline
plan and opens nothing. With `--yes` it first refuses while any console
control endpoint (live or unresolved) or native ownership record exists. Both read the serial
port, JTAG cable/device names and Quartus directory from the console Settings
(`workdir/launchers/n2l_tui.json` of the main repository); each can be
overridden on the command line, so the same command serves either board. Neither discovers or guesses a device. Raw logs and a JSON result are
written below this checkout's `workdir/headless/`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
SETTINGS = Path('workdir/launchers/n2l_tui.json')
JTAG_SETTING_KEYS = ('jtag_cable', 'jtag_device', 'jtag_tck_hz', 'jtag_instance', 'jtag_clock_mode',
                     'jtag_cable_index', 'quartus_bin', 'windows_python', 'wsl_distro')


def read_settings(path):
    """Console Settings strings; a missing or unreadable file is no settings."""
    path = Path(path)
    try:
        data = json.loads(path.read_text()) if path.is_file() and not path.is_symlink() else {}
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str)} if isinstance(data, dict) else {}


def default_settings():
    from src.nand2linux.tools import n2l_console as core
    # The owner records' workdir belongs to the main repository, shared by every worktree.
    return read_settings(core.ownership_directory().parents[1] / SETTINGS)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def entries(directory, suffix, *, absent_ok):
    """Names in `directory` ending in `suffix`, from os.lstat/os.scandir only.

    Only FileNotFoundError on the directory itself means "absent", and only
    where `absent_ok`. Every other outcome raises so the caller refuses: a
    permission error on it or any parent, a symlink (including a loop), a
    non-directory, or a missing parent component (NotADirectoryError)."""
    try:
        info = os.lstat(directory)
    except FileNotFoundError:
        if absent_ok:
            return []
        raise
    if not stat.S_ISDIR(info.st_mode):
        raise NotADirectoryError(f'{directory} is not a plain directory')
    with os.scandir(directory) as found:
        return sorted(Path(e.path) for e in found if e.name.endswith(suffix))


def hardware_free(*, runtime=None, owners=None, rpc=None):
    """Fail closed while a console owns, or may own, the board.

    Any console control endpoint in the runtime directory refuses: a live
    console, but equally one that resets, answers malformed data, fails its
    endpoint check or times out, because none of those proves the hardware is
    free. Any native ownership record refuses too, and so does any error while
    looking. Only an endpoint-free runtime directory and no records admit."""
    from src.nand2linux.tools import n2l_console as core, n2l_console_control as control
    rpc = rpc or control.rpc
    try:
        runtime = Path(runtime) if runtime is not None else control.runtime_directory()
        endpoints = entries(runtime, '.sock', absent_ok=False)
        owners = Path(owners) if owners is not None else core.ownership_directory()
        records = [p.name for p in entries(owners, '.json', absent_ok=True)]
    except Exception as exc:   # an unreadable runtime or owner directory proves nothing
        raise ValueError(f'console ownership inconclusive ({type(exc).__name__}: {exc}); nothing opened') from exc
    if endpoints:
        seen = []
        for path in endpoints:
            try:
                reply = rpc(path, {'v': 1, 'id': 1, 'op': 'discover'}, timeout=2)
                result = reply.get('result') if isinstance(reply, dict) and reply.get('ok') else None
                seen.append(f'{result.get("instance", path.name)} live' if isinstance(result, dict)
                            else f'{path.name} unresolved: refused reply')
            except Exception as exc:
                seen.append(f'{path.name} unresolved: {type(exc).__name__}')
        raise ValueError(f'console endpoint(s) present in {runtime} ({"; ".join(seen)}); '
                         'use that console\'s control CLI or close it; nothing opened')
    if records:
        raise ValueError(f'console ownership records remain in {owners} ({", ".join(records)}); '
                         'resolve them first; nothing opened')


def run_directory(base=None, clock=time.strftime):
    out = Path(base or ROOT / 'workdir/headless') / clock('%Y%m%dT%H%M%S')
    out.mkdir(parents=True, exist_ok=False)
    return out


def boot(args, settings, *, open_port=None, session=None, read_plan=None, out=None, guard=hardware_free):
    """Return (exit status, result dict). Without --yes only the offline plan is
    shown. With it, every outcome is recorded in result.json."""
    from src.nand2linux.tools import n2l_console as core, n2l_console_dma as dma
    open_port, session, read_plan = open_port or core.open_port, session or core.Session, read_plan or dma.read_plan
    port = args.port or settings.get('port')
    if not port:
        raise ValueError('no serial port: pass --port or set it in console Settings')
    images = [args.firmware, args.kernel, args.dtb]
    prepared, plan = read_plan([value for path in images for value in (str(path), sha256(path))] + ['LOADER_READY'])
    preview = {'port': port, 'images': {str(p): sha256(p) for p in images}, 'run': args.run,
               'plan': {k: v for k, v in plan.items() if k != 'confirmation'}}
    if not args.yes:
        return 0, dict(preview, dry_run='nothing opened; add --yes to load the board through this port')
    guard()
    out = out or run_directory(args.out)
    (out / 'plan.json').write_text(json.dumps(plan, indent=2, default=str))
    result = {'port': port, 'images': {Path(p).name: sha256(p) for p in images}, 'status': 'error'}
    with (out / 'rx.raw').open('xb') as rx, (out / 'tx.raw').open('xb') as tx, (out / 'events.jsonl').open('xb') as events:
        s = session(open_port(port), rx=rx, tx=tx, events=events)
        try:
            started = time.monotonic()
            loaded = s.dma_load(prepared, plan, confirmation=plan['confirmation'], loader_ready=True)
            result['dma'] = {k: v for k, v in loaded.items() if k != 'segments'}
            result['dma_seconds'] = round(time.monotonic() - started, 3)
            result['sync'] = s.sync_linux()
            result['exec'] = {cmd: s.exec(cmd).decode(errors='replace') for cmd in args.run}
            result['status'] = 'ok'
        except Exception as exc:  # recorded, then reported through the exit status
            result['error'] = f'{type(exc).__name__}: {exc}'
        finally:
            try:
                s.disconnect()
            except Exception as exc:
                result['disconnect'] = f'{type(exc).__name__}: {exc}'
                result['status'] = 'error'
    (out / 'result.json').write_text(json.dumps(result, indent=2, default=str))
    return (0 if result['status'] == 'ok' else 1), dict(result, out=str(out))


def type_line(args, settings, *, jtag=None, translate=None, clock=time.monotonic, sleep=time.sleep, guard=hardware_free):
    """Send one line (plus Enter) as Set-2 scan codes; refuse keys with no scan code.
    Without --yes only the translation and the target cable/device are shown."""
    from src.nand2linux.tools import n2l_hostbridge_client
    from tools.jtag import n2a_jtag_keyboard
    jtag = jtag or n2a_jtag_keyboard
    translate = translate or n2l_hostbridge_client.keys_to_scancodes
    data = {k: settings[k] for k in JTAG_SETTING_KEYS if k in settings}
    for key, value in (('jtag_cable', args.cable), ('jtag_device', args.device), ('quartus_bin', args.quartus_bin)):
        if value is not None:          # an explicit value, even empty, replaces the saved one
            data[key] = value
    codes, unsupported = translate((args.text + ('' if args.no_enter else '\n')).encode())
    if unsupported:
        raise ValueError(f'no scan code for {unsupported!r}; nothing sent')
    if any(key in data and not str(data[key]).strip() for key in ('jtag_cable', 'jtag_device')):
        raise ValueError('JTAG input unavailable: blank cable or device name; nothing sent')
    data = jtag.settings(data)
    if not data['jtag_cable']:
        raise ValueError('JTAG input unavailable: configure exact cable and device names; nothing sent')
    if not args.yes:
        return 0, {'scancodes': len(codes), 'jtag_cable': data.get('jtag_cable', ''),
                   'jtag_device': data.get('jtag_device', ''),
                   'dry_run': 'nothing opened; add --yes to type on the board through this cable'}
    guard()
    transport = jtag.open_transport(data)
    result = {'scancodes': len(codes), 'sent': 0, 'status': 'error'}
    try:
        s = jtag.Session(transport)
        deadline = clock() + args.seconds
        while codes:
            if clock() >= deadline:
                raise jtag.TransferError(f'{len(codes)} scan codes unsent at the {args.seconds} s bound')
            accepted = s.send(codes[:4], deadline=min(deadline, clock() + jtag.BATCH_SECONDS))
            result['sent'] += accepted
            codes = codes[accepted:]   # only the proven refused suffix is resubmitted
            if not accepted:
                sleep(0.01)
        result['status'] = 'ok'
    except Exception as exc:
        result['error'] = f'{type(exc).__name__}: {exc}'
    finally:
        result['close'] = transport.close()
        if result['close'] != 'closed':
            result['status'] = 'error'
    return (0 if result['status'] == 'ok' else 1), result


def parser():
    p = argparse.ArgumentParser(prog='python3 -m src.nand2linux.tools.n2l_headless',
                                description=__doc__.split('\n\n', 1)[0])
    sub = p.add_subparsers(dest='action', required=True)
    b = sub.add_parser('boot', help='load firmware, kernel and DTB over boot DMA, sync Linux, run commands')
    b.add_argument('--firmware', required=True, type=Path, help='OpenSBI fw_jump.bin')
    b.add_argument('--kernel', required=True, type=Path, help='Linux Image')
    b.add_argument('--dtb', required=True, type=Path, help='device tree blob')
    b.add_argument('--run', action='append', default=None, metavar='CMD',
                   help="shell command to run after boot (repeatable; default 'uname -a')")
    b.add_argument('--port', help='serial device (default: console Settings port)')
    b.add_argument('--out', type=Path, help='run directory parent (default: workdir/headless)')
    b.add_argument('--yes', action='store_true', help='act on the board; without it only the offline plan is shown')
    t = sub.add_parser('type', help='type one line on the board console through the JTAG keyboard')
    t.add_argument('text', help='text to type; Enter is appended unless --no-enter')
    t.add_argument('--no-enter', action='store_true')
    t.add_argument('--cable', help="exact JTAG cable name, e.g. 'USB-Blaster [1-1]' (default: Settings)")
    t.add_argument('--device', help='exact JTAG device name from quartus_stp (default: Settings)')
    t.add_argument('--quartus-bin', help='Quartus bin directory holding quartus_stp (default: Settings)')
    t.add_argument('--seconds', type=float, default=20.0, help='whole-line delivery bound (default 20)')
    t.add_argument('--yes', action='store_true', help='act on the board; without it only the translation is shown')
    return p


def main(argv=None, *, settings=None):
    args = parser().parse_args(argv)
    settings = default_settings() if settings is None else settings
    try:
        if args.action == 'boot':
            args.run = args.run or ['uname -a']
            code, result = boot(args, settings)
        else:
            code, result = type_line(args, settings)
    except (ValueError, OSError, RuntimeError) as exc:  # refused before any device effect
        print(f'n2l_headless: {exc}', file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, default=str))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
