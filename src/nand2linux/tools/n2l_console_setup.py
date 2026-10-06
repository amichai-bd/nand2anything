"""Console bring-up settings: one place for the form's fields, hints, validation and persistence.

Shared by the Textual app's setup/Settings form. Persistence reuses the launcher's settings file
(`workdir/launchers/n2l_tui.json`, mode 0600, no symlinks) through `tools/launchers/launch.py`, so
`bin/n2l_app`, `bin/n2l_tui` and the app agree on one file. Nothing here opens a port, runs an
interpreter or connects: the only filesystem checks are existence/executable/regular-file checks.
"""
from __future__ import annotations
import glob
import json
import os
import re
import sys
from pathlib import Path

from tools.jtag.n2a_jtag_keyboard import JTAG_KEYS, settings as jtag_settings

CHECKOUT = Path(__file__).resolve().parents[3]   # where tools/launchers lives
ROOT = CHECKOUT                                    # where the settings file and defaults live (tests point it elsewhere)

# label -> one hint line (short label + one hint, as the owner asked)
TRANSPORTS = {
    'Native Windows Python (COM port)': 'On WSL: a Windows python.exe with pyserial owns COMn. Recommended.',
    'Direct serial (/dev/tty...)': 'A serial device this Linux Python opens itself, e.g. /dev/ttyUSB0 on native Linux.',
    'Start disconnected': 'Open the console without a port; Connect asks later.',
}
LEGACY_TRANSPORTS = {'Configure later': 'Start disconnected', 'Direct serial': 'Direct serial (/dev/tty...)',
                     'Native Windows Python': 'Native Windows Python (COM port)'}
HINTS = {
    'jtag_cable': 'Exact JTAG cable name; blank disables bridge keyboard without disabling VGA.',
    'jtag_device': 'Exact device name on that cable; never discovered automatically.',
    'jtag_tck_hz': 'TCK Hz:6000000 for original fixed USB-Blaster; adjustable adapters at most10000000.',
    'jtag_clock_mode': 'fixed-original-6mhz (no clock command) or adjustable (set/get verified).',
    'jtag_cable_index': 'Adjustable mode only: explicit positive jtagconfig index, checked against exact cable name.',
    'jtag_instance': 'Product Virtual JTAG instance:0 only.',
    'port': 'COM7 on Windows; /dev/ttyUSB0 for direct serial. Remembered only; not opened or probed now.',
    'windows_python': 'WSL path of a Windows python.exe with pyserial. Checked to exist; never run before Connect.',
    'host_directory': 'Fixed: the drop box src/nand2linux/sw/dropbox the Host files section lists; --host-directory overrides it.',
    'sdk_manifest': 'Optional RISC-V toolchain manifest for the Build tab; blank leaves Build unavailable.',
    'prompt': 'The exact Linux shell prompt, spaces included (declaration, not proof).',
    'helper': 'Optional already deployed /tmp/NAME/vga_text_read; blank means /readtext is unavailable.',
    'files_backend': 'Mailbox: bridge and Files daemon. Relay: explicit older-image compatibility. No automatic fallback.',
    'console_input': 'Relay keyboard contract on the guest: legacy (default, always works) or persistent-v1 (console daemon).',
    'quartus_bin': 'Quartus bin directory with jtagconfig, quartus_sh, quartus_pgm (.exe under WSL); blank = machine default. Existence checked only.',
    'wsl_distro': 'WSL distribution name for the Windows tools\' \\\\wsl.localhost paths (Ubuntu).',
    'boot_dir': 'Boot ROM directory that Synthesize stages; blank = build it from the current sources (n2l_boot_build).',
    'board': 'auto = the detected FPGA, which must be the DE2-115 (020F70DD), the only nand2linux board; or fix de2_115. N2L_BOARD overrides. Programming refuses a mismatched device.',
    'loader_profile': 'Qualified Linux v2 loader profile JSON of the programmed bitstream; Monitor derives its profile from it.',
    'loader_profile_sha256': 'The reviewed SHA256 of that profile file (64 hex digits); never discovered from a device.',
    'loader_binding': 'Binding root holding the retained compile evidence the profile names. Existence checked only.',
    'doctor_harness': 'Crewmate the Doctor (Ctrl-D) launches in its Herdr tab: codex (--yolo) or claude (Opus 5.5, auto mode).',
}
FILES_BACKENDS = ('mailbox', 'relay')
# Not a setting (there is no D2XX backend): the launcher still reads it from an older
# file; retire_serial_backend() drops it once.
LEGACY_SERIAL_BACKEND = 'serial_backend'
CONSOLE_INPUTS = ('legacy', 'persistent-v1')
BOARDS = ('auto', 'de2_115')   # n2l_console_quartus.BOARD_SETTINGS
DOCTOR_HARNESSES = ('codex', 'claude')
KEYS = (*JTAG_KEYS, 'port', 'transport', 'windows_python', 'host_directory', 'sdk_manifest', 'prompt', 'helper', 'console_input', 'files_backend',
        'quartus_bin', 'wsl_distro', 'boot_dir', 'board', 'loader_profile', 'loader_profile_sha256', 'loader_binding',
        'doctor_harness')   # the launcher's settings schema (tools/launchers/launch.py)
DEFAULTS = {'jtag_cable': '', 'jtag_device': '', 'jtag_tck_hz': '6000000', 'jtag_clock_mode': 'fixed-original-6mhz', 'jtag_cable_index': '', 'jtag_instance': '0', 'transport': 'Native Windows Python (COM port)', 'port': 'COM7', 'windows_python': '',
            'host_directory': '', 'sdk_manifest': '', 'prompt': '# ', 'helper': '', 'console_input': 'legacy', 'files_backend': 'mailbox',
            'quartus_bin': '', 'wsl_distro': 'Ubuntu', 'boot_dir': '',   # '' = the checkout root / machine default
            'board': 'auto',
            'loader_profile': '', 'loader_profile_sha256': '', 'loader_binding': '',   # '' = the Monitor action asks for them
            'doctor_harness': 'codex'}
LOADER_KEYS = ('loader_profile', 'loader_profile_sha256', 'loader_binding')
DROPBOX = 'src/nand2linux/sw/dropbox'   # the one host directory the console lists (README there); repo-relative


def dropbox(root=None):
    """The checked-in drop box below this checkout (or the given settings root)."""
    return (root or ROOT) / DROPBOX


def default_host_directory(root=None):
    """The drop box when it exists below the root; a root without one (private test roots) falls back
    to the root itself so the form still validates."""
    root = root or ROOT
    path = dropbox(root)
    return str(path if path.is_dir() else root)


def _launcher():
    """The launcher module owns the settings file rules; import it by path (it is not a package)."""
    path = CHECKOUT / 'tools/launchers'
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
    import launch
    return launch


def load(root=None):
    """Saved settings merged over the defaults; legacy transport labels keep their meaning."""
    root = root or ROOT  # resolved at call time so tests can point ROOT at a private settings root
    saved = _launcher().read_settings(root)
    # The listing directory is never taken from the file: a legacy saved host_directory is ignored here
    # and dropped by the next save(), so the TUI always shows the drop box (the CLI override is make()'s).
    data = {**DEFAULTS, **saved, 'host_directory': default_host_directory(root)}
    data.pop(LEGACY_SERIAL_BACKEND, None)
    if saved and 'files_backend' not in saved:
        data['files_backend'] = 'relay'  # preserve an imported deployment until explicit upgrade
    data['transport'] = LEGACY_TRANSPORTS.get(data['transport'], data['transport'])
    if data['transport'] not in TRANSPORTS:
        data['transport'] = DEFAULTS['transport']
    if not data['windows_python'] and data['transport'].startswith('Native'):
        data['windows_python'] = guess_windows_python() or ''
    if not data['sdk_manifest']:
        from src.nand2linux.tools.n2l_console_sdk import default_manifest
        found = default_manifest()
        data['sdk_manifest'] = str(found) if found else ''
    if data.get('files_backend') not in FILES_BACKENDS:
        raise ValueError('files_backend: mailbox or relay required')
    if data.get('console_input') not in CONSOLE_INPUTS:
        data['console_input'] = 'legacy'
    if data.get('doctor_harness') not in DOCTOR_HARNESSES:
        data['doctor_harness'] = 'codex'
    return data


def save(data, root=None):
    """Persist only the known keys, all as strings (the launcher schema)."""
    root = root or ROOT
    _launcher().save_settings({k: str(data.get(k, '')) for k in KEYS if k != 'host_directory' and data.get(k, '') != ''}, root)


def retire_serial_backend(root=None):
    """Drop the removed `serial_backend` key from the saved file, once. Returns the owner note for a saved
    d2xx/auto (or any value but com), else None. Only that key changes; every other saved value is kept."""
    root = root or ROOT
    launcher = _launcher()
    saved = launcher.read_settings(root)
    if LEGACY_SERIAL_BACKEND not in saved:
        return None
    old = saved.pop(LEGACY_SERIAL_BACKEND)
    launcher.save_settings(saved, root)
    if old == 'com':
        return None
    return (f"Settings: the saved serial link '{old}' was removed with the D2XX backend; "
            'the console uses the COM port, which needs the FTDI '
            'LatencyTimer at 1 ms. The saved settings were updated; this note is shown once.')


def guess_windows_python():
    """Prefill only: the usual per-user install location on WSL. A file-exists check, exactly one
    match required, nothing executed."""
    hits = [p for p in glob.glob('/mnt/c/Users/*/AppData/Local/Programs/Python/Python3*/python.exe')
            if Path(p).is_file() and os.access(p, os.X_OK)]
    return hits[0] if len(hits) == 1 else None


def validate(data, root=None):
    """Return the checked settings or raise ValueError('<field>: <reason>') for the first bad one."""
    root = root or ROOT
    out = dict(data)
    transport = LEGACY_TRANSPORTS.get(out.get('transport', ''), out.get('transport', ''))
    if transport not in TRANSPORTS:
        raise ValueError('transport: choose one of ' + ', '.join(TRANSPORTS))
    out['transport'] = transport
    if transport != 'Start disconnected':
        port = out.get('port', '').strip()
        if not port or not port.isprintable():
            raise ValueError('port: a printable identifier such as COM7 or /dev/ttyUSB0 is required')
        out['port'] = port
    if transport.startswith('Native'):
        python = out.get('windows_python', '').strip()
        if not (python and Path(python).is_file() and os.access(python, os.X_OK)):
            raise ValueError('windows_python: an executable python.exe at that WSL path is required')
        out['windows_python'] = python
    # host_directory is display-only in the form: whatever the (disabled) field or a legacy file carries is
    # replaced by the drop box, so no UI path can point the listing elsewhere.
    out['host_directory'] = str(Path(default_host_directory(root)).absolute())
    sdk = out.get('sdk_manifest', '').strip()
    if sdk:
        manifest = Path(sdk).expanduser()
        manifest = manifest if manifest.is_absolute() else root / manifest
        if not manifest.is_file():
            raise ValueError('sdk_manifest: an existing regular file is required (or leave it blank)')
        if manifest.stat().st_size > 4 * 1024 * 1024:
            raise ValueError('sdk_manifest: exceeds the size limit')
        try:
            spec = json.loads(manifest.read_text())
        except ValueError:
            raise ValueError('sdk_manifest: not valid JSON') from None
        if not isinstance(spec, dict) or type(spec.get('schema')) is not int or spec['schema'] not in (1, 2):
            raise ValueError('sdk_manifest: unsupported schema')
        if not isinstance(spec.get('root'), str):
            raise ValueError('sdk_manifest: requires an absolute root')
        sdk_root = Path(spec['root'])
        if not sdk_root.is_absolute() or not sdk_root.is_dir() or sdk_root.resolve() != sdk_root:
            raise ValueError('sdk_manifest: root is stale or noncanonical; no relocation is attempted')
        out['sdk_manifest'] = str(manifest.absolute())
    else:
        out['sdk_manifest'] = ''
    prompt = out.get('prompt', '# ')
    if not 1 <= len(prompt) < 80 or not prompt.isascii() or any(not 32 <= ord(c) <= 126 for c in prompt):
        raise ValueError('prompt: 1..79 printable ASCII characters; spaces are preserved')
    helper = out.get('helper', '').strip()
    if helper and not re.fullmatch(r'/tmp/[A-Za-z0-9_-]+/vga_text_read', helper):
        raise ValueError('helper: must be /tmp/NAME/vga_text_read (a guest path; nothing is deployed)')
    out['helper'] = helper
    if out.get('files_backend', 'mailbox') not in FILES_BACKENDS:
        raise ValueError('files_backend: mailbox or relay required')
    out['files_backend'] = out.get('files_backend', 'mailbox')
    if out.get('console_input', 'legacy') not in CONSOLE_INPUTS:
        raise ValueError('console_input: legacy or persistent-v1')
    out['console_input'] = out.get('console_input', 'legacy')
    if (out.get('board') or 'auto') not in BOARDS:
        raise ValueError('board: auto or de2_115 (the DE2-115 is the only nand2linux board)')
    out['board'] = out.get('board') or 'auto'
    out.pop(LEGACY_SERIAL_BACKEND, None)
    quartus_bin = out.get('quartus_bin', '').strip()
    if quartus_bin and not Path(quartus_bin).expanduser().is_dir():   # blank keeps the machine default; the runners check the tools at action time
        raise ValueError('quartus_bin: an existing Quartus bin directory is required (or leave it blank for the default)')
    out['quartus_bin'] = str(Path(quartus_bin).expanduser().absolute()) if quartus_bin else ''
    distro = out.get('wsl_distro', '').strip() or DEFAULTS['wsl_distro']
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,80}', distro):
        raise ValueError('wsl_distro: letters, digits, dot, dash or underscore (e.g. Ubuntu)')
    out['wsl_distro'] = distro
    boot = out.get('boot_dir', '').strip()
    if boot and not (Path(boot).expanduser() / 'boot_loader.bin').is_file():
        raise ValueError('boot_dir: a directory holding boot_loader.bin is required (or leave it blank for the newest known)')
    out['boot_dir'] = str(Path(boot).expanduser().absolute()) if boot else ''
    # The loader trio is optional as a whole (blank: the Monitor action says what to configure); when
    # any is given all three must be, and only existence/shape is checked here — n2l1 admits the
    # profile and the binding at plan time.
    trio = {key: out.get(key, '').strip() for key in LOADER_KEYS}
    if any(trio.values()):
        profile = Path(trio['loader_profile']).expanduser()
        if not trio['loader_profile'] or not profile.is_file():
            raise ValueError('loader_profile: an existing loader profile JSON file is required with the SHA256 and binding root')
        if not re.fullmatch(r'[0-9a-f]{64}', trio['loader_profile_sha256']):
            raise ValueError('loader_profile_sha256: the reviewed 64-hex-digit SHA256 of the profile file is required')
        binding = Path(trio['loader_binding']).expanduser()
        if not trio['loader_binding'] or not binding.is_dir():
            raise ValueError('loader_binding: an existing binding root directory is required')
        out['loader_profile'], out['loader_binding'] = str(profile.absolute()), str(binding.absolute())
        out['loader_profile_sha256'] = trio['loader_profile_sha256']
    else:
        out.update({key: '' for key in LOADER_KEYS})
    harness = out.get('doctor_harness', 'codex') or 'codex'
    if harness not in DOCTOR_HARNESSES:
        raise ValueError('doctor_harness: codex or claude')
    out['doctor_harness'] = harness
    return jtag_settings(out)


def fresh_output(root=None):
    """A new session parent below workdir/; naming creates nothing."""
    import uuid
    root = root or ROOT
    return str(root / 'workdir/console' / ('app-' + uuid.uuid4().hex))
