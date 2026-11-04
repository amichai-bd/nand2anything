"""Bench registry: committed board kinds plus this machine's device identities.

`cfg/bench.json` (committed) names the board kinds, their JTAG IDCODEs, the
project data per board and the synthesis start gate. The local directory
(default `~/.config/nand2anything/bench/`, never committed) binds each board
to stable device identities and holds the secrets. Devices are named only by
identity (USB port path, `/dev/serial/by-id`, `/dev/v4l/by-id`), never by
enumeration order or discovery.
"""
import ipaddress
import json
import os
import re
import stat
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CFG = ROOT / 'cfg/bench.json'
LOCAL_ENV = 'N2A_BENCH_CONFIG'
LOCAL_FILE = 'bench.json'
PASSWORD_FILE = 'password.scrypt'
CERT_FILE = 'cert.pem'
KEY_FILE = 'key.pem'
SOCKET_FILE = 'bench.sock'

BOARD_ID = re.compile(r'[a-z0-9][a-z0-9-]{0,31}')
PROJECT_ID = re.compile(r'n2[a-z]')
IDCODE = re.compile(r'[0-9A-F]{8}')
# jtagconfig names a USB-Blaster by its USB port path; both lab cables share one serial.
CABLE = re.compile(r'USB-Blaster(?:II)? \[[0-9]+-[0-9]+(?:\.[0-9]+)*\]')
UART = re.compile(r'/dev/serial/by-id/[A-Za-z0-9._:+-]+')
CAMERA = re.compile(r'/dev/v4l/by-id/[A-Za-z0-9._:+-]+')
RELATIVE = re.compile(r'[A-Za-z0-9._/-]+')
ARG = re.compile(r'[A-Za-z0-9._/=:+-]+')   # no shell, but no option smuggling of spaces or globs either
GATE_KEYS = ('mem_available_gib', 'swap_free_gib', 'disk_free_gib')


class RegistryError(ValueError):
    """Invalid committed or local bench configuration."""


@dataclass(frozen=True)
class Board:
    id: str
    name: str
    device: str
    idcode: str
    has_camera: bool
    cable: str | None = None    # exact jtagconfig cable name, e.g. 'USB-Blaster [1-3.2]'
    uart: str | None = None     # /dev/serial/by-id path
    camera: str | None = None   # /dev/v4l/by-id path

    def public(self):
        return dict(id=self.id, name=self.name, device=self.device, idcode=self.idcode,
                    has_camera=self.has_camera, cable=self.cable, uart=self.uart, camera=self.camera)


@dataclass(frozen=True)
class Registry:
    boards: dict
    projects: dict
    synthesis_gate: dict
    local_dir: Path
    bind: str = '127.0.0.1'
    port: int = 8443
    origins: tuple = ()
    warnings: tuple = field(default_factory=tuple)

    def board(self, board_id):
        try:
            return self.boards[board_id]
        except (KeyError, TypeError):
            raise RegistryError('unknown board') from None

    def projects_for(self, board_id):
        """Projects whose RTL supports this board, with their bench adoption state."""
        return [dict(id=pid, name=p['name'], adopted=p['boards'][board_id]['adopted'],
                     synthesis='synthesis' in p['boards'][board_id])
                for pid, p in self.projects.items() if board_id in p['boards']]

    def allowed_origins(self):
        host = f'[{self.bind}]' if ':' in self.bind else self.bind
        return (f'https://{host}:{self.port}', *self.origins)


def _keys(value, required, optional=(), where='entry'):
    if not isinstance(value, dict):
        raise RegistryError(f'{where}: object required')
    missing = set(required) - set(value)
    extra = set(value) - set(required) - set(optional)
    if missing or extra:
        raise RegistryError(f'{where}: missing {sorted(missing)}, unknown {sorted(extra)}')


def load_committed(path=CFG):
    data = json.loads(Path(path).read_text())
    _keys(data, ('schema_version', 'boards', 'projects', 'synthesis_gate'), where='cfg/bench.json')
    if data['schema_version'] != 1:
        raise RegistryError('cfg/bench.json: schema_version 1 required')
    boards = {}
    if not isinstance(data['boards'], dict) or not data['boards']:
        raise RegistryError('boards: nonempty object required')
    for bid, entry in data['boards'].items():
        _keys(entry, ('name', 'device', 'idcode', 'camera'), where=f'board {bid}')
        if not BOARD_ID.fullmatch(bid) or not IDCODE.fullmatch(str(entry['idcode'])):
            raise RegistryError(f'board {bid}: invalid id or IDCODE')
        if not all(isinstance(entry[k], str) and entry[k] for k in ('name', 'device')) \
                or not isinstance(entry['camera'], bool):
            raise RegistryError(f'board {bid}: name, device and camera flag required')
        boards[bid] = Board(bid, entry['name'], entry['device'], entry['idcode'], entry['camera'])
    if len({b.idcode for b in boards.values()}) != len(boards):
        raise RegistryError('boards: IDCODEs must be distinct')
    projects = data['projects']
    if not isinstance(projects, dict):
        raise RegistryError('projects: object required')
    for pid, entry in projects.items():
        _keys(entry, ('name', 'boards'), where=f'project {pid}')
        if not PROJECT_ID.fullmatch(pid) or not isinstance(entry['boards'], dict) or not entry['boards']:
            raise RegistryError(f'project {pid}: invalid id or empty boards')
        for bid, pair in entry['boards'].items():
            if bid not in boards:
                raise RegistryError(f'project {pid}: unknown board {bid}')
            # Later sub-issues extend an adopted pair with its maps and screen format.
            _keys(pair, ('adopted',), ('synthesis', 'endpoint'), where=f'project {pid} board {bid}')
            if not isinstance(pair['adopted'], bool):
                raise RegistryError(f'project {pid} board {bid}: adopted must be boolean')
            if 'endpoint' in pair:
                _endpoint(pair['endpoint'], f'project {pid} board {bid} endpoint')
            if 'synthesis' in pair:
                _synthesis(pair['synthesis'], f'project {pid} board {bid} synthesis')
    gate = data['synthesis_gate']
    _keys(gate, GATE_KEYS, where='synthesis_gate')
    if any(not isinstance(gate[k], (int, float)) or isinstance(gate[k], bool) or gate[k] < 0 for k in GATE_KEYS):
        raise RegistryError('synthesis_gate: nonnegative numbers required')
    return boards, projects, gate


def _relative(value, prefix, suffix, where):
    """A repository-relative path below `prefix` ending in `suffix`, with no '..' or empty part."""
    parts = value.split('/') if isinstance(value, str) else []
    if (not parts or parts[0] != prefix or not value.endswith(suffix) or not RELATIVE.fullmatch(value)
            or any(part in ('', '.', '..') for part in parts)):
        raise RegistryError(f'{where}: a path below {prefix}/ ending in {suffix} is required')


def _synthesis(flow, where):
    """A pair's synthesis flow: the project's own build script and arguments, its SOF and evidence checks."""
    _keys(flow, ('argv', 'sof'), ('checks', 'quartus_lock'), where=where)
    if flow.get('quartus_lock', 'bench') not in ('bench', 'flow'):
        raise RegistryError(f'{where}: quartus_lock must be bench or flow')
    argv = flow['argv']
    if not isinstance(argv, list) or not argv or any(not isinstance(a, str) or not ARG.fullmatch(a) for a in argv):
        raise RegistryError(f'{where}: argv must be a nonempty list of plain arguments')
    _relative(argv[0], 'src', '.py', f'{where} argv[0]')
    _relative(flow['sof'], 'workdir', '.sof', f'{where} sof')
    checks = flow.get('checks', [])
    if not isinstance(checks, list):
        raise RegistryError(f'{where}: checks must be a list')
    for check in checks:
        _keys(check, ('file', 'key', 'equals'), where=f'{where} check')
        _relative(check['file'], 'workdir', '.json', f'{where} check file')
        if not isinstance(check['key'], str) or not check['key'] \
                or not isinstance(check['equals'], (bool, int, float, str)):
            raise RegistryError(f'{where} check: a key and a scalar value are required')


def local_dir(explicit=None):
    value = explicit or os.environ.get(LOCAL_ENV) or '~/.config/nand2anything/bench'
    return Path(value).expanduser().absolute()


def check_private(path, kind):
    """Refuse a local path that is a symlink, not owned by this user, or open to group/other."""
    info = os.lstat(path)
    if stat.S_ISLNK(info.st_mode):
        raise RegistryError(f'{path}: symlinks are not allowed')
    if kind == 'dir' and not stat.S_ISDIR(info.st_mode) or kind == 'file' and not stat.S_ISREG(info.st_mode):
        raise RegistryError(f'{path}: {kind} required')
    if info.st_uid != os.getuid():
        raise RegistryError(f'{path}: must be owned by this user')
    if info.st_mode & 0o077:
        raise RegistryError(f'{path}: must not be accessible to group or others '
                            f'(chmod {"700" if kind == "dir" else "600"})')


def _bind(value):
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        raise RegistryError('bind: an IP address literal is required') from None
    # LAN only: never every interface and never a public address.
    if address.is_unspecified or not (address.is_private or address.is_loopback or address.is_link_local):
        raise RegistryError('bind: a loopback, private or link-local address is required')
    return str(address)


def load(path=CFG, directory=None):
    """Compose the committed registry with this machine's local identities."""
    boards, projects, gate = load_committed(path)
    where = local_dir(directory)
    settings = dict(bind='127.0.0.1', port=8443, origins=())
    warnings = []
    local_file = where / LOCAL_FILE
    if not where.exists():
        warnings.append(f'no local bench directory {where}; no device is registered')
    else:
        check_private(where, 'dir')
        if local_file.exists():
            check_private(local_file, 'file')
            data = json.loads(local_file.read_text())
            _keys(data, ('schema_version', 'boards'), ('bind', 'port', 'origins'), where=str(local_file))
            if data['schema_version'] != 1 or not isinstance(data['boards'], dict):
                raise RegistryError(f'{local_file}: schema_version 1 and a boards object required')
            settings['bind'] = _bind(data.get('bind', '127.0.0.1'))
            port = data.get('port', 8443)
            if not isinstance(port, int) or isinstance(port, bool) or not 1024 <= port <= 65535:
                raise RegistryError('port: an unprivileged port number is required')
            settings['port'] = port
            origins = data.get('origins', [])
            if not isinstance(origins, list) or any(
                    not isinstance(o, str) or not re.fullmatch(r'https://[A-Za-z0-9.-]+(:[0-9]{1,5})?', o)
                    for o in origins):
                raise RegistryError('origins: a list of https://host[:port] origins is required')
            settings['origins'] = tuple(origins)
            seen = {}
            for bid, ident in data['boards'].items():
                if bid not in boards:
                    raise RegistryError(f'{local_file}: unknown board {bid}')
                _keys(ident, (), ('cable', 'uart', 'camera'), where=f'local board {bid}')
                for key, pattern in (('cable', CABLE), ('uart', UART), ('camera', CAMERA)):
                    value = ident.get(key)
                    if value is None:
                        continue
                    if not isinstance(value, str) or not pattern.fullmatch(value):
                        raise RegistryError(f'local board {bid}: {key} must be a stable identity, not {value!r}')
                    if value in seen:
                        raise RegistryError(f'local board {bid}: {key} is already registered to {seen[value]}')
                    seen[value] = bid
                if ident.get('camera') and not boards[bid].has_camera:
                    raise RegistryError(f'local board {bid}: this board kind has no camera')
                boards[bid] = Board(**{**boards[bid].__dict__, **ident})
        else:
            warnings.append(f'no {local_file}; no device is registered')
    return Registry(boards, projects, gate, where, settings['bind'], settings['port'],
                    settings['origins'], tuple(warnings))


def missing_setup(directory):
    """The setup steps still needed before the daemon may start; empty when ready."""
    steps = []
    try:
        check_private(directory, 'dir')
    except FileNotFoundError:
        return ['bin/bench --set-password', 'bin/bench --make-cert']
    for name, step in ((PASSWORD_FILE, 'bin/bench --set-password'), (CERT_FILE, 'bin/bench --make-cert'),
                       (KEY_FILE, 'bin/bench --make-cert')):
        # A present secret with unsafe ownership or mode raises; only absence is a setup step.
        try:
            check_private(directory / name, 'file')
        except FileNotFoundError:
            if step not in steps:
                steps.append(step)
    return steps


def _endpoint(endpoint, where):
    _keys(endpoint, ('project_id', 'baud', 'entry', 'entry_any', 'live_gap_cycles', 'windows'), where=where)
    for key in ('project_id', 'baud', 'entry', 'live_gap_cycles'):
        if type(endpoint[key]) is not int or not 0 <= endpoint[key] <= 0xffffffff:
            raise RegistryError(f'{where}: {key} must be unsigned 32-bit')
    if endpoint['baud'] == 0 or endpoint['entry'] % 4 or endpoint['entry_any'] is not False:
        raise RegistryError(f'{where}: positive baud and fixed aligned entry required')
    windows = endpoint['windows']
    if not isinstance(windows, list) or not 1 <= len(windows) <= 8:
        raise RegistryError(f'{where}: one to eight windows required')
    spans = []
    for window in windows:
        _keys(window, ('base', 'size', 'attributes'), where=where)
        if any(type(window[k]) is not int for k in window):
            raise RegistryError(f'{where}: integer window fields required')
        base, size, attrs = window['base'], window['size'], window['attributes']
        if base < 0 or size <= 0 or base % 4 or size % 4 or base + size > 0x100000000 or not 1 <= attrs <= 7:
            raise RegistryError(f'{where}: invalid aligned window')
        if any(base < end and start < base + size for start, end in spans):
            raise RegistryError(f'{where}: overlapping windows')
        spans.append((base, base + size))
