"""Pure new-session child reservation model; does not launch any process."""
from dataclasses import dataclass

from src.nand2linux.tools.n2l_file_service import ServiceError, guest_path, integer

# Capability names are proposal-level service identities, NOT allocated wire IDs.
CAPABILITIES = frozenset({'file-v1', 'idle-child-v1', 'no-replace-publish-v1'})


@dataclass(frozen=True)
class Launch:
    reservation: int
    kind: str
    argv: tuple
    cwd: str


class ChildSlot:
    def __init__(self, session, revision, capabilities, *, initial):
        self.session = integer(session, 1, 2**64-1)
        if type(revision) is not int or revision != 1 or frozenset(capabilities) != CAPABILITIES or initial != 'IDLE':
            raise ServiceError('explicit matched NEW idle workbench session required')
        self.state, self.last_id = 'IDLE', 0
        self.launch = self.result = None

    def reserve(self, reservation, kind, argv, cwd):
        if self.state != 'IDLE':
            raise ServiceError('child slot occupied or uncertain')
        integer(reservation, self.last_id+1, 2**32-1)
        if kind not in ('shell', 'run') or not isinstance(argv, tuple) or not 1 <= len(argv) <= 32:
            raise ServiceError('literal argv tuple and launch kind required')
        if any(not isinstance(x, str) or '\0' in x for x in argv) or not argv[0]:
            raise ServiceError('invalid argv')
        if sum(len(x.encode('utf-8'))+1 for x in argv) > 4096:
            raise ServiceError('argv byte bound')
        guest_path(argv[0])  # explicit exec path, never PATH/shell resolution
        guest_path(cwd)
        self.launch = Launch(reservation, kind, argv, cwd)
        self.last_id, self.state = reservation, 'RESERVED'
        return self.launch

    def _match(self, session, reservation, state):
        if (type(session) is not int or type(reservation) is not int or session != self.session or
                self.launch is None or reservation != self.launch.reservation or self.state != state):
            raise ServiceError('stale or unexpected child event')

    def started(self, session, reservation):
        self._match(session, reservation, 'RESERVED')
        self.state = 'RUNNING'

    def failed(self, session, reservation, errno):
        self._match(session, reservation, 'RESERVED')
        integer(errno, 1, 4095)
        self.result, self.state = ('launch-error', errno), 'EXITED'

    def exited(self, session, reservation, *, code=None, signal=None):
        self._match(session, reservation, 'RUNNING')
        if (code is None) == (signal is None):
            raise ServiceError('exactly one exit code or signal required')
        self.result = ('exit', integer(code, 0, 255)) if signal is None else ('signal', integer(signal, 1, 64))
        self.state = 'EXITED'

    def acknowledge(self, session, reservation):
        self._match(session, reservation, 'EXITED')
        result = self.result
        self.launch = self.result = None
        self.state = 'IDLE'
        return result

    def uncertain(self):
        self.state = 'UNKNOWN'  # no implicit idle, kill, launch or replay
