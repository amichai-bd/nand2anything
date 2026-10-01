"""Bounded local file snapshot and display; no Session, transport or execution."""
from dataclasses import dataclass
from pathlib import Path
import textwrap

from . import n2l_workbench as host

LIMIT = 65536


def load(path, receipt=None):
    path = Path(path).absolute()
    if receipt is None:
        data, size = host.regular_slice(path, 0, LIMIT)
        origin = 'HOST file'
    else:
        # Receipts come only from this controller's completed download, not from
        # a sidecar/history file. Revalidate full bounded bytes before claiming it.
        if str(path) != receipt['path']:
            raise host.WorkbenchError('download path mismatch')
        data = host.regular_bytes(path, host.ELF_LIMIT)
        if len(data) != receipt['bytes'] or host.digest(data) != receipt['sha256']:
            raise host.WorkbenchError('download changed since verification')
        size = len(data)
        data = data[:LIMIT]
        origin = ('Verified guest download: ' + receipt['guest_path'] +
                  f" (guest offset {receipt['offset']}, SHA256 {receipt['sha256']})")
    return Preview(str(path), origin, data, size)


@dataclass
class Preview:
    path: str
    origin: str = 'HOST file'
    data: bytes | None = None
    size: int = 0
    mode: str = 'text'
    top: int = 0
    error: str | None = None
    page: int = 1
    last: int = 0

    def lines(self, height, width):
        width = max(1, width-1)
        controls = 'T: text  H: hex  Up/Down/PgUp/PgDn/Home/End: scroll  Esc/Q/Enter: close'
        header = ['LOCAL PREVIEW | '+self.mode.upper(), self.origin, self.path]
        if self.error is not None:
            body = ['ERROR '+host.display_name(self.error)]
        elif self.data is None:
            body = ['Reading local file... Esc cancels/discards this read.']
        else:
            header += [f'Local bytes [0,{len(self.data)}) of {self.size} | '+
                       ('TRUNCATED at 65536-byte preview bound' if len(self.data)<self.size else 'complete snapshot')]
            if self.mode == 'hex':
                body = [f'{at:08x}  '+self.data[at:at+16].hex(' ')+'  |'+
                        ''.join(chr(x) if 32<=x<=126 else '.' for x in self.data[at:at+16])+'|'
                        for at in range(0,len(self.data),16)]
            else:
                body = [host.display_name(line) for line in self.data.decode('utf-8','backslashreplace').split('\n')]
            if not self.data:body = ['(empty file)']
        wrapped = [part for line in body for part in textwrap.wrap(line,width,replace_whitespace=False,
                   drop_whitespace=False) or ['']]
        self.page = max(1,height-len(header)-1)
        self.last = max(0,len(wrapped)-self.page)
        self.top = min(self.top,self.last)
        rows = [host.display_name(row)[:width] for row in header]
        rows += wrapped[self.top:self.top+self.page]
        # Keep the local close instruction visible even on small terminals.
        return (rows[:max(0,height-1)]+[controls[:width]])[:max(0,height)]

    def key(self, key, curses):
        """Return true only to close; every other key stays inside this modal."""
        if key in ('\x1b','q','Q','\n','\r','\x03',curses.KEY_ENTER):return True
        if key in ('h','H','t','T'):
            self.mode = 'hex' if key.lower()=='h' else 'text';self.top=0
        elif key==curses.KEY_UP:self.top=max(0,self.top-1)
        elif key==curses.KEY_DOWN:self.top=min(self.last,self.top+1)
        elif key==curses.KEY_PPAGE:self.top=max(0,self.top-self.page)
        elif key==curses.KEY_NPAGE:self.top=min(self.last,self.top+self.page)
        elif key==curses.KEY_HOME:self.top=0
        elif key==curses.KEY_END:self.top=self.last
        return False
