"""Single-user bench login: scrypt password file, server-side sessions, rate limit, confirmations.

Session and confirmation tokens are random, returned once, and stored only as
SHA-256 digests. Ending a session (logout, expiry or sweep) closes every
WebSocket registered to it.
"""
import base64
import hashlib
import hmac
import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path

SCRYPT_LOG2_N = 15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 128 * 1024 * 1024
SESSION_SECONDS = 12 * 3600
CONFIRM_SECONDS = 60
CLOSE_SESSION_ENDED = 4401   # WebSocket close code the page treats as "return to login"
MIN_PASSWORD = 12


def _b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip('=')


def _unb64(text):
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(password, *, salt=None, log2_n=SCRYPT_LOG2_N):
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise ValueError(f'password must have at least {MIN_PASSWORD} characters')
    salt = salt or secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=2 ** log2_n, r=SCRYPT_R, p=SCRYPT_P,
                         maxmem=SCRYPT_MAXMEM, dklen=32)
    return f'scrypt${log2_n}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(key)}'


def verify_password(password, encoded):
    """Constant-time check; any malformed or out-of-bounds record verifies false."""
    try:
        scheme, log2_n, r, p, salt, key = encoded.strip().split('$')
        log2_n, r, p = int(log2_n), int(r), int(p)
        salt, key = _unb64(salt), _unb64(key)
    except (ValueError, AttributeError):
        return False
    if scheme != 'scrypt' or not (10 <= log2_n <= 20 and 1 <= r <= 16 and 1 <= p <= 4) \
            or len(salt) < 16 or len(key) != 32 or not isinstance(password, str):
        return False
    try:
        candidate = hashlib.scrypt(password.encode(), salt=salt, n=2 ** log2_n, r=r, p=p,
                                   maxmem=SCRYPT_MAXMEM, dklen=32)
    except (ValueError, MemoryError):
        return False
    return hmac.compare_digest(candidate, key)


def write_private(path, data):
    """Atomically replace `path` with `data`, created 0600 and never through a symlink."""
    path = Path(path)
    temporary = path.with_name(f'.{path.name}.{secrets.token_hex(4)}')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'w') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


@dataclass
class Session:
    id: str                       # digest of the cookie token; never the token itself
    expires: float
    sockets: set = field(default_factory=set)


class Sessions:
    def __init__(self, clock=time.time, ttl=SESSION_SECONDS):
        self.clock = clock
        self.ttl = ttl
        self._sessions = {}

    def create(self):
        token = secrets.token_urlsafe(32)
        session = Session(digest(token), self.clock() + self.ttl)
        self._sessions[session.id] = session
        return token, session

    async def get(self, token):
        """The live session for a cookie token; an expired one is ended on sight."""
        if not isinstance(token, str) or not token:
            return None
        session = self._sessions.get(digest(token))
        if session is None:
            return None
        if self.clock() >= session.expires:
            await self.end(session)
            return None
        return session

    def alive(self, session):
        return self._sessions.get(session.id) is session and self.clock() < session.expires

    async def end(self, session):
        if self._sessions.get(session.id) is session:
            del self._sessions[session.id]
        sockets, session.sockets = list(session.sockets), set()
        for socket in sockets:
            try:
                await socket.close(code=CLOSE_SESSION_ENDED, message=b'session ended')
            except Exception:   # a socket already gone needs no close
                pass

    async def sweep(self):
        now = self.clock()
        for session in [s for s in self._sessions.values() if now >= s.expires]:
            await self.end(session)

    def __len__(self):
        return len(self._sessions)


class RateLimiter:
    """Failed logins per client and overall within a sliding window."""

    def __init__(self, clock=time.monotonic, window=300, per_client=5, overall=20):
        self.clock = clock
        self.window = window
        self.per_client = per_client
        self.overall = overall
        self._failures = {}

    def _prune(self):
        horizon = self.clock() - self.window
        for key in list(self._failures):
            self._failures[key] = [t for t in self._failures[key] if t > horizon]
            if not self._failures[key]:
                del self._failures[key]

    def allowed(self, client):
        self._prune()
        total = sum(len(v) for v in self._failures.values())
        return len(self._failures.get(client, ())) < self.per_client and total < self.overall

    def failed(self, client):
        self._failures.setdefault(client, []).append(self.clock())

    def succeeded(self, client):
        self._failures.pop(client, None)


@dataclass(frozen=True)
class Pending:
    session: str
    board: str
    action: str
    subject: str     # the exact text shown to the owner: board, devices and any image hash
    expires: float


class Confirmations:
    """Second confirmation for physical actions: single use, bound to session, board, action and subject."""

    def __init__(self, clock=time.monotonic, ttl=CONFIRM_SECONDS):
        self.clock = clock
        self.ttl = ttl
        self._pending = {}

    def issue(self, session, board, action, subject):
        now = self.clock()
        # Drop expired requests and any earlier one for the same session, board and action.
        self._pending = {k: v for k, v in self._pending.items()
                         if v.expires > now and (v.session, v.board, v.action) != (session.id, board, action)}
        token = secrets.token_urlsafe(24)
        self._pending[digest(token)] = Pending(session.id, board, action, subject, now + self.ttl)
        return token

    def take(self, token, session, board, action, subject):
        if not isinstance(token, str):
            return False
        pending = self._pending.pop(digest(token), None)
        return (pending is not None and pending.expires > self.clock() and pending.session == session.id
                and (pending.board, pending.action, pending.subject) == (board, action, subject))
