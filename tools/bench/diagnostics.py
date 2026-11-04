"""Opt-in, private failure records for held loader IO; never a shared log sink."""
import json
import os
from pathlib import Path
import stat


class FailureStore:
    """Eight exclusive 16 KiB slots; existing receipts are never overwritten."""
    def __init__(self, directory):
        self.directory = Path(directory).absolute()
        from registry import ROOT
        if ROOT / 'workdir' not in self.directory.parents:
            raise ValueError('loader diagnostics must be below repository workdir')
        if any(p.is_symlink() for p in (self.directory, *self.directory.parents)):
            raise ValueError('loader diagnostics directory must not use symlinks')
        info = self.directory.stat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise ValueError('loader diagnostics requires an existing owned mode-0700 directory')
        self.identity = (info.st_dev, info.st_ino)

    def save(self, record):
        # A diagnostic failure must never replace the original physical failure.
        try:
            data = json.dumps(record, sort_keys=True).encode()
            if len(data) > 16384:
                return
            fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                info = os.fstat(fd)
                if (info.st_dev, info.st_ino) != self.identity or stat.S_IMODE(info.st_mode) != 0o700:
                    return
                for slot in range(8):
                    try:
                        out = os.open(f'failure-{slot}.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                      0o600, dir_fd=fd)
                    except FileExistsError:
                        continue
                    with os.fdopen(out, 'wb') as stream:
                        stream.write(data)
                    return
            finally:
                os.close(fd)
        except OSError:
            pass


class Trace:
    """Only enabled during a held load. Never retain TX payload or exception text."""
    def __init__(self):
        self.context = {}
        self.last_success = None
        self.current = None
        self.raw = bytearray()
        self.pending = b''

    def begin(self, command, seq, address, length, now, tx_bytes):
        self.current = dict(command=command, seq=seq, address=address, length=length,
                            tx_start=now, flush_done=None, deadline=None, end=None,
                            tx_bytes=tx_bytes, rx_bytes=0, discarded_bytes=0,
                            rejected_headers=0, crc_failures=0, outcome='pending')
        self.raw.clear()
        self.pending = b''

    def rx(self, data):
        self.current['rx_bytes'] += len(data)
        self.raw.extend(data[-2048:])
        del self.raw[:-2048]

    def finish(self, now, pending, success):
        self.current.update(end=now, outcome='ok' if success else 'failure')
        self.pending = bytes(pending[-1024:])
        if success:
            self.last_success = dict(self.current)

    def record(self, board):
        return dict(schema=1, board=board, context=self.context, command=self.current,
                    last_success=self.last_success, raw_rx_tail_hex=self.raw.hex(),
                    pending_tail_hex=self.pending.hex(), raw_limit=2048, pending_limit=1024)
