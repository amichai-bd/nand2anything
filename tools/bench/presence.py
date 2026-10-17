"""Read-only device presence: jtagconfig chains, by-id paths and foreign holders.

Nothing here opens a device. The cable is observed through `jtagconfig`
(read-only), the UART and camera through `stat` of their by-id links, and
holders through this user's `/proc/<pid>/fd` links and command lines.
"""
import asyncio
import os
import re
import shutil
from pathlib import Path

HEADER = re.compile(r'^\s*(\d+)\)\s+(\S.*?)\s*$')
PROGRESS = re.compile(r'^Connecting to server\(s\) \[[^\]]*\]\s*')   # printed only to a terminal
DEVICE = re.compile(r'^\s+([0-9A-Fa-f]{8})\b')
# Quartus programs that talk to a cable through jtagd; jtagd itself is the shared server.
JTAG_CLIENTS = frozenset({'quartus_pgm', 'quartus_stp', 'quartus_stpw', 'quartus_jli',
                          'system-console', 'jtagquery'})
JTAGCONFIG_TIMEOUT = 20


def parse_jtagconfig(text):
    """Map each cable name to its chain IDCODEs and any diagnostic lines jtagconfig printed."""
    cables = {}
    current = None
    for raw in text.splitlines():
        line = PROGRESS.sub('', raw.split('\r')[-1])
        header = HEADER.match(line)
        if header:
            current = cables.setdefault(header.group(2), dict(idcodes=[], notes=[]))
            continue
        if current is None or not line.strip():
            continue
        device = DEVICE.match(line)
        if device:
            current['idcodes'].append(device.group(1).upper())
        else:
            current['notes'].append(line.strip()[:160])
    return cables


async def run_jtagconfig(executable=None, timeout=JTAGCONFIG_TIMEOUT):
    """Run read-only `jtagconfig` once; return (text, None) or (None, reason)."""
    program = executable or shutil.which('jtagconfig')
    if not program:
        return None, 'jtagconfig not found on PATH'
    try:
        process = await asyncio.create_subprocess_exec(
            program, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT, start_new_session=True)
    except OSError as exc:
        return None, f'jtagconfig failed to start: {exc.strerror}'
    try:
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException as exc:   # timeout or cancellation: stop only the jtagconfig started here
        process.kill()
        await process.wait()
        if isinstance(exc, TimeoutError):
            return None, f'jtagconfig did not finish within {timeout} s'
        raise
    text = output.decode(errors='replace')
    if process.returncode:
        return None, f'jtagconfig exited {process.returncode}: {text.strip()[-160:]}'
    return text, None


class ProcScan:
    """One snapshot of this user's processes: open device files and JTAG clients."""

    def __init__(self, root='/proc', exclude=()):
        self.fds = {}       # resolved path -> [(pid, comm)]
        self.jtag = []      # (pid, comm, cmdline)
        exclude = {os.getpid(), *exclude}
        root = Path(root)
        for entry in root.iterdir() if root.is_dir() else ():
            if not entry.name.isdigit() or int(entry.name) in exclude:
                continue
            pid = int(entry.name)
            try:
                comm = (entry / 'comm').read_text().strip()
                if comm in JTAG_CLIENTS:
                    cmdline = (entry / 'cmdline').read_bytes().replace(b'\0', b' ').decode(errors='replace')
                    self.jtag.append((pid, comm, cmdline))
                for fd in (entry / 'fd').iterdir():
                    target = os.readlink(fd)
                    if target.startswith('/dev/'):
                        self.fds.setdefault(target, []).append((pid, comm))
            except OSError:
                continue   # exited, or another user's process this user cannot inspect

    def holders(self, path):
        try:
            resolved = os.path.realpath(path)
        except OSError:
            return []
        return self.fds.get(resolved, [])

    def cable_users(self, cable):
        """JTAG clients naming this cable, or naming no cable at all (which could be any)."""
        users = []
        for pid, comm, cmdline in self.jtag:
            if cable in cmdline:
                users.append((pid, comm, 'uses this cable'))
            elif 'USB-Blaster' not in cmdline:
                users.append((pid, comm, 'uses an unnamed cable'))
        return users


def _who(holders):
    return ', '.join(f'{comm} (pid {pid})' for pid, comm, *_ in holders)


def _path_state(path, scan, exists):
    if path is None:
        return dict(state='unregistered', reason='not registered in the local bench config')
    if not exists(path):
        return dict(state='absent', path=path, reason=f'{path} is not present')
    holders = scan.holders(path)
    if holders:
        return dict(state='busy', path=path, reason=f'held by {_who(holders)}')
    return dict(state='present', path=path, reason='present and free')


def board_status(board, chains, jtag_error, scan, exists=os.path.exists):
    """The honest presence of one board's cable, device, UART and camera."""
    status = {}
    if board.cable is None:
        cable = dict(state='unregistered', reason='not registered in the local bench config')
    elif jtag_error:
        cable = dict(state='error', name=board.cable, reason=jtag_error)
    elif board.cable not in chains:
        cable = dict(state='absent', name=board.cable, reason=f'{board.cable} is not listed by jtagconfig')
    else:
        users = scan.cable_users(board.cable)
        if users:
            cable = dict(state='busy', name=board.cable,
                         reason='in use by ' + ', '.join(f'{c} (pid {p}, {why})' for p, c, why in users))
        else:
            cable = dict(state='present', name=board.cable, reason='listed by jtagconfig')
    status['cable'] = cable
    chain = chains.get(board.cable) if board.cable and not jtag_error else None
    if chain is None:
        status['idcode'] = dict(state='unknown', expected=board.idcode, observed=[],
                                reason='no chain observed')
    elif board.idcode in chain['idcodes']:
        status['idcode'] = dict(state='match', expected=board.idcode, observed=chain['idcodes'],
                                reason=f'{board.idcode} on the chain')
    else:
        notes = '; '.join(chain['notes'])
        status['idcode'] = dict(state='mismatch', expected=board.idcode, observed=chain['idcodes'],
                                reason=f'expected {board.idcode}, observed '
                                       f'{", ".join(chain["idcodes"]) or "no device"}' + (f' ({notes})' if notes else ''))
    status['uart'] = _path_state(board.uart, scan, exists)
    if board.has_camera:
        status['camera'] = _path_state(board.camera, scan, exists)
    else:
        status['camera'] = dict(state='none', reason='this board has no camera')
    required = [status['cable']['state'], status['uart']['state']]
    if board.has_camera:
        required.append(status['camera']['state'])
    status['ready'] = all(s == 'present' for s in required) and status['idcode']['state'] == 'match'
    return status


def refusal(status):
    """The (category, reason) that blocks a physical action, or None when the board is ready."""
    if status['ready']:
        return None
    parts = [('cable', status['cable']), ('IDCODE', status['idcode']),
             ('UART', status['uart']), ('camera', status['camera'])]
    for label, part in parts:
        state = part['state']
        if state in ('present', 'match', 'none'):
            continue
        category = {'busy': 'busy', 'mismatch': 'mismatch'}.get(state, 'absent')
        return category, f'{label}: {part["reason"]}'
    return 'absent', 'board not ready'


class Presence:
    """Probe every registered board at once; tests inject the runner, /proc root and stat."""

    def __init__(self, registry, runner=run_jtagconfig, proc_root='/proc', exists=os.path.exists):
        self.registry = registry
        self.runner = runner
        self.proc_root = proc_root
        self.exists = exists
        self.own_pids = set()   # processes this daemon started; never reported as foreign holders
        self._lock = asyncio.Lock()

    async def probe(self):
        async with self._lock:   # one jtagconfig at a time
            text, error = await self.runner()
        chains = parse_jtagconfig(text) if text is not None else {}
        scan = await asyncio.to_thread(ProcScan, self.proc_root, self.own_pids)
        return {bid: board_status(board, chains, error, scan, self.exists)
                for bid, board in self.registry.boards.items()}
