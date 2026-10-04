#!/usr/bin/env python3
"""Repository-local entrypoints: safe guided setup or unchanged explicit argv."""
import json
import os
from pathlib import Path
import sys

from catalog import ALIASES, TOOLS

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = Path('workdir/launchers/n2l_tui.json')


def checked_path(value, kind, root=ROOT):
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = root / path
    path = path.absolute()
    if kind in ('output', 'work-output'):
        if not path.resolve().is_relative_to(root / 'workdir') or path.resolve() == root / 'workdir':
            raise ValueError('Output must be below this checkout workdir/')
        if path.exists() and kind == 'output':
            raise ValueError('Choose a new output path')
        if path.exists() and not path.is_dir():
            raise ValueError('Output must be a directory')
        for parent in (path, *path.parents):
            if parent == root:
                break
            if parent.is_symlink():
                raise ValueError('Output cannot contain symlinks')
    elif kind == 'directory':
        if not path.is_dir():
            raise ValueError('Existing directory required')
    elif not path.is_file():
        raise ValueError('Existing regular file required')
    if kind == 'executable' and not os.access(path, os.X_OK):
        raise ValueError('Executable file required')
    return str(path)


def read_settings(root=ROOT):
    path = root / SETTINGS
    if any(p.is_symlink() for p in (root / 'workdir', path.parent, path)):
        raise ValueError('Launcher settings cannot use symlinks')
    if not path.exists():
        return {}
    if not path.is_file() or path.stat().st_size > 16384:
        raise ValueError('Invalid launcher settings file; remove or repair workdir/launchers/n2l_tui.json')
    data = json.loads(path.read_text())
    # serial_backend is an obsolete key (the D2XX backend does not exist): read so an older
    # file still loads; the console app drops it once on start.
    keys = {'jtag_clock_mode', 'jtag_cable_index', 'jtag_cable', 'jtag_device', 'jtag_tck_hz', 'jtag_instance', 'port', 'transport', 'windows_python', 'host_directory', 'sdk_manifest', 'prompt', 'helper', 'console_input', 'files_backend',
            'serial_backend', 'quartus_bin', 'wsl_distro', 'boot_dir', 'board', 'loader_profile', 'loader_profile_sha256', 'loader_binding', 'doctor_harness'}
    if not isinstance(data, dict) or set(data) - keys or any(not isinstance(v, str) for v in data.values()):
        raise ValueError('Invalid launcher settings schema')
    return data


def save_settings(data, root=ROOT):
    path = root / SETTINGS
    for parent in (root / 'workdir', path.parent, path):
        if parent.is_symlink():
            raise ValueError('Launcher settings cannot use symlinks')
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(data, stream, indent=2)
        stream.write('\n')


def input_path(ui, title, kind='file', default='', optional=False, root=ROOT, help=None):
    rejected = None
    while True:
        value = ui.text(title, default, optional, help=help)
        if not value and optional:
            return ''
        try:
            return checked_path(value, kind, root)
        except (ValueError, OSError) as exc:
            if value == rejected:  # the same answer twice: nothing will change, fail closed instead of looping
                raise ValueError(f'{exc}; setup cancelled') from None
            rejected = value
            title = f'{exc}. {title.split(". ")[-1]}'
            default = value


def dispatch(name, args, root=ROOT):
    name = ALIASES.get(name, name)  # bin/n2l_tui and bin/dashboard are aliases
    script = root / TOOLS[name][0]
    if not script.is_file():
        raise ValueError('Tool implementation unavailable in this checkout: ' + TOOLS[name][0])
    # Absolute script path binds this checkout. Explicit argv and caller CWD
    # retain the underlying CLI's relative-path semantics. No shell parsing.
    os.execv(sys.executable, [sys.executable, '-B', str(script), *args])


def main(name, args=None):
    args = list(sys.argv[1:] if args is None else args)
    name = ALIASES.get(name, name)
    try:
        if name == 'tools' and args:
            if args in (['--help'], ['--list']):
                print('bin/tools [TOOL [ARGS...]] — no arguments: interactive catalog\n')
                for key, (_, description) in TOOLS.items():
                    print(f'{key:24} {description}')
                for alias, target in ALIASES.items():
                    print(f'{alias:<24} Alias of {target}')
                return 0
            name, args = ALIASES.get(args[0], args[0]), args[1:]
        if name != 'tools' and name not in TOOLS:
            raise ValueError('Unknown tool; use bin/tools --list')
        if args:
            dispatch(name, args)
            return 0
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise ValueError('No-argument setup requires a terminal; use --help or explicit CLI arguments')
        if name == 'n2l_app':
            dispatch(name, ['--interactive'])  # the app shows its own prefilled setup form
            return 0
        try:
            import curses
        except ImportError:
            raise ValueError('Interactive setup requires Python curses; use explicit CLI arguments') from None
        from menu import Cancelled, Menu
        from guided import prepare
        def setup(screen):
            ui = Menu(screen)
            selected = name
            if selected == 'tools':
                labels = [f'{key}: {value[1]}' for key, value in TOOLS.items()]
                selected = ui.choose('Repository tools — guided safe entry', labels).split(':', 1)[0]
            # The console owns its own setup form (Textual); the launcher only starts it.
            argv = ['--interactive'] if selected == 'n2l_app' else prepare(selected, ui, ROOT)
            return selected, argv
        try:
            selected, argv = curses.wrapper(setup)
        except Cancelled:
            print('Cancelled; no tool launched.')
            return 130
        except curses.error:
            raise ValueError('Terminal setup failed; check TERM and terminal size, or use explicit CLI arguments') from None
        if argv is not None:
            dispatch(selected, argv)
        return 0
    except (ValueError, OSError, json.JSONDecodeError) as exc:
        print(f'Launcher: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main(Path(sys.argv.pop(1)).name))
