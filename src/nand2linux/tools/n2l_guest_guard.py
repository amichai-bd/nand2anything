"""Persistent guest uncertainty, separate from native serial-handle ownership."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat


class GuestQuarantine:
    def __init__(self, directory, port):
        if port is not None:
            port=os.fsdecode(port)
            if re.fullmatch(r'(?:\\\\\.\\)?COM[1-9][0-9]*',port,re.IGNORECASE):
                port=port.rsplit('\\',1)[-1].upper()
            else:port=str(Path(port).resolve())
        self.port = port
        key = hashlib.sha256(os.fsencode(port)).hexdigest() if port is not None else None
        self.path = Path(directory)/('guest-'+key+'.json') if key else None
        self.owned = None

    def exists(self):
        return self.path is not None and os.path.lexists(self.path)

    def _read(self):
        fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, 'rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise RuntimeError('guest quarantine is not a regular record')
            raw = stream.read(16385)
        if len(raw)>16384:
            raise RuntimeError('guest quarantine record exceeds bound')
        value = json.loads(raw)
        if not isinstance(value,dict) or value.get('schema')!=1 or value.get('port')!=self.port:
            raise RuntimeError('guest quarantine record identity malformed')
        return raw

    def check(self):
        if self.path is None:  # portless deterministic transports cannot address a device
            return
        if self.owned is not None:
            if self._read()!=self.owned:
                raise RuntimeError('guest quarantine changed; no further writes')
        elif self.exists():
            raise RuntimeError('guest state unresolved; passive listen only; '+str(self.path))

    def _sync_directory(self):
        fd=os.open(self.path.parent,os.O_RDONLY | os.O_DIRECTORY)
        try: os.fsync(fd)
        finally: os.close(fd)

    def begin(self, **facts):
        if self.owned is not None:
            raise RuntimeError('guest transaction already active')
        self.check()
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True,exist_ok=True)
        raw=(json.dumps(dict(facts,schema=1,port=self.port,attempt=secrets.token_hex(16)),
                        sort_keys=True)+'\n').encode()
        if len(raw)>16384: raise RuntimeError('guest quarantine facts exceed bound')
        fd=os.open(self.path,os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as stream:
            stream.write(raw);stream.flush();os.fsync(stream.fileno())
        self._sync_directory()
        self.owned=raw

    def update(self, **facts):
        """Durably replace evidence before another write by this same owner."""
        if self.path is None:
            return
        if self.owned is None:
            raise RuntimeError('no owned guest transaction to update')
        self.check()
        value = json.loads(self.owned)
        value.update(facts)
        raw = (json.dumps(value, sort_keys=True)+'\n').encode()
        if len(raw) > 16384:
            raise RuntimeError('guest quarantine facts exceed bound')
        temporary = self.path.with_name(self.path.name+'.'+secrets.token_hex(16))
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw); stream.flush(); os.fsync(stream.fileno())
            self.check()
            os.replace(temporary, self.path)
            self._sync_directory()
            self.owned = raw
        finally:
            if temporary.exists():
                temporary.unlink()

    def complete(self):
        """Only the originating success path may call this after exact handoff proof."""
        if self.path is None: return
        if self.owned is None: raise RuntimeError('no owned guest transaction to complete')
        self.check()
        self.path.unlink()
        self._sync_directory()
        self.owned=None
