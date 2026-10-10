"""Independent ordered UART filesystem oracle, including command echo boundaries."""
import re
import hashlib

BOOT = ('OpenSBI v1.3', 'Linux version 6.12.109-nand2linux',
        'printk: legacy console [ttyS0] enabled', 'Freeing unused kernel image',
        'Run /init as init process')
COMMANDS = ('pwd','ls','mkdir /tmp/n2a','ls /tmp','cd /tmp/n2a','pwd','ls -la')
PROMPT = '# '
HANDOVER = BOOT[2]
BOOT_DISABLED = 'printk: legacy bootconsole [sbi0] disabled'
# /host is created by the rootfs overlay's /etc/inittab (readonly host-drop bind).
ROOT_NAMES = set('bin dev etc host init lib lib32 linuxrc media mnt opt proc root run sbin sys tmp usr var'.split())
# Derived from OpenSBI 057eb10b's BANNER and 256-byte printf buffer behavior,
# not from an RTL response. See the owning DV plan and source-derived fixture.
# Vendor staging restores the release tag, but stage_firmware deliberately
# excludes .git from the patched build copy. OPENSBI_VERSION_GIT is therefore
# empty and the qualified firmware retains its major.minor fallback "v1.3".
BOOT_PREFIX_BYTES = 303
BOOT_PREFIX_SHA256 = '1e1e91f7657738661484b3dc8b4592decb2c5aab9b9d153ac6c0a8d3d0c4aebd'


def _line_text(text):
    def line_ending(match):
        assert len(match[0]) in (2,3), 'unsupported CR run'
        return '\n'
    text=re.sub(r'\r+\n',line_ending,text)
    assert '\r' not in text, 'standalone CR'
    return text


def terminal_text(text):
    # Generic text/replies never permit NUL. Only the exact boot prefix has
    # a separate, source-derived disposition in _boot_text.
    text=_line_text(text)
    text=re.sub(r'\x1b\[(?:0|1;3[0-7])?m', '', text)
    assert all(32<=ord(char)<127 or char in '\n\t' for char in text), 'unexpected text/control byte'
    return text


def _boot_text(text):
    text=_line_text(text)
    prefix=text[:BOOT_PREFIX_BYTES]
    assert all(ord(char)<128 for char in prefix), 'non-ASCII boot prefix'
    assert hashlib.sha256(prefix.encode('ascii')).hexdigest()==BOOT_PREFIX_SHA256, 'unexpected pinned boot prefix'
    # Keep the known NUL in the returned evidence; never strip/deduplicate it.
    # Validate rendition/control syntax without erasing byte boundaries.
    # Listing replies normalize their own rendition after echo/prompt checks.
    terminal_text(text[BOOT_PREFIX_BYTES:])
    return text


def verify_handover(text):
    # printk registers the real console before unregistering the boot console;
    # both emit these two messages. Require exactly one adjacent pair of each,
    # with identical timestamps/text, in order. Do not deduplicate the stream.
    text=_boot_text(text)
    lines=text.split('\n')
    positions=[]
    for marker in (HANDOVER, BOOT_DISABLED):
        indexes=[i for i,line in enumerate(lines) if marker in line]
        assert len(indexes)==2 and indexes[1]==indexes[0]+1, f'bad console handover pair: {marker}'
        assert lines[indexes[0]]==lines[indexes[1]], f'nonidentical handover pair: {marker}'
        assert re.fullmatch(r'(?:\[\s*\d+\.\d+\] )?'+re.escape(marker), lines[indexes[0]]), marker
        positions.append(indexes[0])
    assert positions[0]+1<positions[1], 'reordered console handover'
    freeing=[i for i,line in enumerate(lines) if BOOT[3] in line]
    assert len(freeing)==1 and positions[1]+1<freeing[0], 'late console handover'


def verify_reply(index,reply):
    command=COMMANDS[index]
    reply=_line_text(reply)
    if not reply.startswith(command+'\n') or not reply.endswith(PROMPT):
        raise AssertionError(f'bad command boundary {index}: {reply!r}')
    reply=terminal_text(reply)
    body=reply[len(command)+1:-len(PROMPT)]
    if command+'\n' in body or PROMPT in body:
        raise AssertionError(f'duplicate/reordered command checkpoint {index}')
    lines=body.splitlines() # input has already passed the ASCII/LF/HT guard
    if index==0:
        assert lines==['/'], f'initial pwd: {lines}'
    elif index==1:
        names=body.split()
        assert len(names)==len(ROOT_NAMES) and set(names)==ROOT_NAMES,names
    elif index in (2,4):
        assert not body.strip(),f'command failed: {body}'
    elif index==3:
        # /tmp/n2lwb06 holds the console relay copied by the rootfs /etc/inittab at boot.
        assert body.split()==['n2a','n2lwb06'],f'created directory absent/duplicated or extra output: {body}'
    elif index==5:
        assert lines==['/tmp/n2a'],f'cd did not change pwd: {body}'
    elif index==6:
        entries=[]
        for line_number,line in enumerate(lines):
            if line.startswith('total '):
                assert line_number==0 and re.fullmatch(r'total \d+',line),line
                continue
            assert re.fullmatch(r'd[rwxstST-]{9}\s+\d+\s+\S+\s+\S+\s+\d+\s+.+\s+\.\.?',line),line
            entries.append(line.split()[-1])
        assert sorted(entries)==['.','..'],f'empty directory listing: {entries}'
    return body


def verify_transcript(text):
    text=_boot_text(text)
    verify_handover(text)
    cursor=0
    for marker in BOOT:
        if text.count(marker)!=(2 if marker==HANDOVER else 1):
            raise AssertionError(f'missing/duplicate boot marker {marker}')
        pos=text.find(marker,cursor)
        if pos<0:raise AssertionError(f'reordered boot marker {marker}')
        cursor=pos+len(marker)
    pos=text.find(PROMPT,cursor)
    if pos<0:raise AssertionError('missing initial shell prompt')
    cursor=pos+len(PROMPT)
    for index,command in enumerate(COMMANDS):
        end=text.find(PROMPT,cursor)
        if end<0:raise AssertionError(f'missing prompt after {command}')
        verify_reply(index,text[cursor:end+len(PROMPT)])
        cursor=end+len(PROMPT)
    assert not text[cursor:],f'unexpected trailing/duplicate checkpoint {text[cursor:]!r}'
    return len(BOOT)+len(COMMANDS)+1
