"""Bounded, displayable shell command for a verified Inbox executable.

The caller still has to prove the copied receipt and checked idle Linux shell
before submitting these bytes through the existing Controller /key path.
"""
from __future__ import annotations

import re
import shlex

from .n2l_files_workspace import FPGA_INBOX, component

CHECK_MARKER = 'N2LRUN:'
# First failing condition, in the order the single check command tests them.
CHECK_FAILURES = {
    'inbox': 'FPGA Inbox is missing, not a directory, or a symlink',
    'link': 'copied file is a symlink',
    'file': 'copied file is missing or not a regular file',
    'sha': 'copied file SHA-256 differs from the Copy receipt',
    'chmod': 'chmod 0700 of the copied file failed',
    'usage': 'Run check helper rejected its arguments',
}
# Image-installed copy of the inline check (rootfs_overlay/usr/bin/n2l-run-check).
HELPER = 'n2l-run-check'


def helper_absent(body, helper: str) -> bool:
    """True only for the shell's own not-found reply to a `helper ...;:` line (older image)."""
    return (isinstance(body, bytes) and
            re.fullmatch(rb'[^\n]*: ' + re.escape(helper.encode()) + rb': not found\n', body) is not None)


def preparation(path: str, sha256: str, *, inline: bool = False) -> tuple[tuple[str, bytes], ...]:
    """One checked shell step and its exact normalized success output, before raw launch.

    The step always exits 0 and prints the first failed condition as
    ``N2LRUN:<reason>``; chmod runs only after the guest-side hash matches, and
    the host still compares the printed SHA-256 with the Copy receipt. By
    default the step calls the image's helper; ``inline`` types the same check
    as one shell program for an image without it."""
    if not isinstance(path, str) or not path.startswith(FPGA_INBOX + '/'):
        raise ValueError('Run requires a copied FPGA Inbox file')
    name = component(path[len(FPGA_INBOX) + 1:])
    if not isinstance(sha256, str) or re.fullmatch(r'[0-9a-f]{64}', sha256) is None:
        raise ValueError('Run requires a verified SHA-256 receipt')
    digest = shlex.quote(sha256 + '  -')
    # The trailing ':' keeps a missing helper's status 127 from faulting the shell.
    line = (f'{HELPER} {shlex.quote(name)} {sha256};:' if not inline else
            f'd={shlex.quote(FPGA_INBOX)};p="$d"/{shlex.quote(name)};'
            'if test ! -d "$d"||test -L "$d";then r=inbox;'
            'elif test -L "$p";then r=link;'
            'elif test ! -f "$p";then r=file;'
            f'elif h=$(sha256sum<"$p");echo "$h";test "$h" != {digest};then r=sha;'
            'elif ! chmod 0700 "$p";then r=chmod;'
            f'else r=ok;fi;echo {CHECK_MARKER}$r')
    # Paced legacy typing (about 26 ms per byte) plus the status wrapper must
    # fit Session.exec's 30-second budget.
    if len(line) > 720 or any(not 32 <= ord(c) <= 126 for c in line):
        raise ValueError('Run preparation exceeds the bounded printable shell line')
    return ((line, f'{sha256}  -\n{CHECK_MARKER}ok\n'.encode('ascii')),)


# The present check hashes within Session.exec's 30-second budget on the
# 12.5 MHz guest (about 56 us per byte); larger files take the ordinary Copy.
PRESENT_MAX_BYTES = 256 * 1024
# `n2l-hostd --check` (inbox_check.h) computes xxHash32 at about 2 us per byte,
# so it covers the whole negotiated Files limit. An older daemon ignores its
# arguments and would start, so the caller types this only with Session proof
# of a Files v4 guest (Session.mailbox_version). The guest is never probed by
# scanning the binary: BusyBox grep ends a line at every NUL byte and
# allocates per line, which overran the exec budget on the 12.5 MHz guest.
HOSTD = '/usr/bin/n2l-hostd'
HOSTD_CHECK_MARKER = 'n2l-hostd-check-v1'
HOSTD_CHECK_MAX_BYTES = 1 << 20
HOSTD_CHECK_FILES_VERSION = 4  # every Files v4 daemon has the check mode


def hostd_present_check(name: str, size: int, xxh32: str) -> str | None:
    """One short shell line: the v4 image's hostd check of `FPGA_INBOX/name`,
    with stdin from /dev/null. Always exits 0. None when the file exceeds the
    check's bound. `hostd_present_identity` judges the reply."""
    name = component(name)
    if type(size) is not int or size < 0 or re.fullmatch(r'[0-9a-f]{8}', xxh32 or '') is None:
        raise ValueError('present check requires a size and xxHash32')
    if size > HOSTD_CHECK_MAX_BYTES:
        return None
    # The space before `<` matters: BusyBox ash reads `33632<` as a redirect of fd 33632.
    line = f'n2l-hostd --check {shlex.quote(name)} {size} </dev/null;:'
    if len(line) > 720 or any(not 32 <= ord(c) <= 126 for c in line):
        raise ValueError('present check exceeds the bounded printable shell line')
    return line


def hostd_present_identity(body, xxh32: str, path: str, size: int):
    """(inode, ls mode, size) when the check proved these exact bytes at `path`, else None."""
    if not isinstance(body, bytes) or body.count(b'\n') != 1 or not body.endswith(b'\n'):
        return None
    match = re.fullmatch(r'N2LCHECK:xxh32=([0-9a-f]{8}) ([0-9]+) (-[-rwxsStT]{9}) 1 ([0-9]+) (.+)',
                         body[:-1].decode('ascii', 'replace'))
    if match is None or match[1] != xxh32 or match[4] != str(size) or match[5] != path:
        return None
    return int(match[2]), match[3], size


def present_check(name: str, size: int, sha256: str) -> tuple[str, bytes] | None:
    """One short shell line proving `FPGA_INBOX/name` already holds these exact bytes.

    It prints the stdin SHA-256 and then the file's `ls -ldni` line only when
    the Inbox is a non-symlink directory and the entry is a non-symlink
    regular file of exactly `size` bytes, and always exits 0. Returns the line
    and the exact digest line that must come first, or None when the file is
    too large to check within the budget. `present_identity` judges the reply."""
    name = component(name)
    if type(size) is not int or size < 0 or re.fullmatch(r'[0-9a-f]{64}', sha256 or '') is None:
        raise ValueError('present check requires a size and SHA-256')
    if size > PRESENT_MAX_BYTES:
        return None
    line = (f'd={shlex.quote(FPGA_INBOX)};p="$d"/{shlex.quote(name)};'
            f'test -d "$d" -a ! -L "$d" -a ! -L "$p" -a -f "$p"&&'
            f'test $(wc -c<"$p") -eq {size}&&sha256sum<"$p"&&ls -ldni "$p";:')
    if len(line) > 720 or any(not 32 <= ord(c) <= 126 for c in line):
        raise ValueError('present check exceeds the bounded printable shell line')
    return line, f'{sha256}  -\n'.encode('ascii')


def identity_line(line: str, path: str, size: int) -> tuple[int, str, int] | None:
    """(inode, ls mode, size) from one `ls -ldni PATH` line of a single-link regular file, else None."""
    fields = line.split()
    if (len(fields) < 7 or not fields[0].isdigit() or re.fullmatch(r'-[-rwxsStT]{9}', fields[1]) is None or
            fields[2] != '1' or fields[5] != str(size) or not line.endswith(' ' + path)):
        return None
    return int(fields[0]), fields[1], size


def present_identity(body, digest_line: bytes, path: str, size: int) -> tuple[int, str, int] | None:
    """The identity of an Inbox file the present check proved identical, or None."""
    if not isinstance(body, bytes) or not body.startswith(digest_line) or not body.endswith(b'\n'):
        return None
    rest = body[len(digest_line):].decode('ascii', 'replace').splitlines()
    return identity_line(rest[0], path, size) if len(rest) == 1 else None


def receipt_preparation(path: str) -> tuple[tuple[str, bytes | None], ...]:
    """Run's check when Copy's receipt is unbroken: no digest typed, no guest rehash.

    `ls -ldni` shows type, inode, mode, links and size without following a
    symlink; chmod 0700 follows only a successful ls. The host requires
    exactly one line matching the receipt identity (`receipt_identity_matches`)
    before any launch; chmod may precede that comparison, a launch never does."""
    if not isinstance(path, str) or not path.startswith(FPGA_INBOX + '/'):
        raise ValueError('Run requires a copied FPGA Inbox file')
    component(path[len(FPGA_INBOX) + 1:])
    line = f'p={shlex.quote(path)};ls -ldni "$p"&&chmod 700 "$p";:'
    if len(line) > 720 or any(not 32 <= ord(c) <= 126 for c in line):
        raise ValueError('Run preparation exceeds the bounded printable shell line')
    return ((line, None),)


def receipt_identity_matches(body, path: str, identity) -> bool:
    if not isinstance(body, bytes) or not body.endswith(b'\n') or body.count(b'\n') != 1:
        return False
    inode, mode, size = identity
    return identity_line(body[:-1].decode('ascii', 'replace'), path, size) == (inode, mode, size)


def check_failure(body, sha256: str) -> str:
    """Operator-facing reason for a check body that is not the exact success output."""
    lines = body.decode('ascii', 'replace').splitlines() if isinstance(body, bytes) else []
    reason = lines[-1].removeprefix(CHECK_MARKER) if lines and lines[-1].startswith(CHECK_MARKER) else None
    if reason == 'ok':
        # Guest-side comparison passed but the host saw different printed output.
        return 'printed SHA-256 or check output differs from the Copy receipt ' + sha256
    return CHECK_FAILURES.get(reason, 'check command returned unexpected output')


def command(path: str, sha256: str, arguments: str) -> tuple[str, bytes]:
    preparation(path, sha256)
    if not isinstance(arguments, str) or len(arguments) > 512 or any(c in arguments for c in '\r\n\0'):
        raise ValueError('Run arguments must be one bounded line')
    argv = shlex.split(arguments)
    if len(argv) > 16:
        raise ValueError('Run accepts at most 16 arguments')
    quoted = shlex.quote(path)
    line = (quoted +
            ((' ' + ' '.join(shlex.quote(arg) for arg in argv)) if argv else ''))
    encoded = (line + '\n').encode('ascii', 'strict')
    if len(encoded) > 1024 or any(not 32 <= ord(c) <= 126 for c in line):
        raise ValueError('Run command exceeds the bounded keyboard line')
    return line, encoded
