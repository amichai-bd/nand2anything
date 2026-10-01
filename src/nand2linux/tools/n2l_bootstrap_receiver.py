"""Explicit checked-shell receiver bootstrap; no device discovery or retry."""
import base64
import hashlib
import re
import shlex

RAW_CHUNK = 384
STAGING_RAW_CHUNK = 96
LINE_BYTES = 1088
FINAL_SECONDS = 300
CRNG_READY_LINE = re.compile(rb'\[ *[0-9]+\.[0-9]+\] random: crng init done\r\n')


def chunks(data,raw_chunk=RAW_CHUNK):
    return [base64.b64encode(data[i:i+raw_chunk]).decode('ascii')
            for i in range(0,len(data),raw_chunk)]


def script(data,digest,guest):
    directory=guest.rsplit('/',1)[0]
    encoded=directory+'/.receiver.b64';part=directory+'/.receiver.part'
    record=directory+'/.receiver.record'
    count=len(chunks(data));last=len(chunks(data)[-1])
    return f'''#!/bin/sh
n=$1
case "$n" in ????????) ;; *) exit 2;; esac
case "$n" in *[!0-9a-f]*) exit 2;; esac
# Save the terminal before any redirected reads or asynchronous shell jobs.
exec 3<&0 || exit 3
saved=$(stty -g <&3) || exit 3
restore() {{
 rc=$?
 trap - EXIT HUP INT TERM
 if [ -n "$pause" ]; then
  kill "$pause" 2>/dev/null || :
  wait "$pause" 2>/dev/null || :
  pause=
 fi
 if [ -n "$reader" ]; then
  kill "$reader" 2>/dev/null || :
  wait "$reader" 2>/dev/null || :
  reader=
 fi
 if [ -n "$saved" ]; then
  stty "$saved" <&3 || exit 90
  printf '\\nN2L%s:RESTORED:%s\\n' "$n" "$rc"
 fi
 exec 3<&-
 exit "$rc"
}}
trap restore EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
stty icanon -echo -echonl <&3 || exit 4
# An asynchronous shell job may replace fd 0 with /dev/null; fd 3 keeps the
# terminal available to the bounded reader and to restoration on every exit.
(set -C; : > {encoded}) || exit 5
(set -C; : > {record}) || exit 5
printf 'N2L%s:READY\\n' "$n"
i=1
while [ "$i" -le {count} ]; do
 seq=$(printf '%04d' "$i")
 want={RAW_CHUNK//3*4}
 [ "$i" -ne {count} ] || want={last}
 prefix="$n:$seq:$want:"
 need=$((${{#prefix}}+want+1))
 [ "$need" -le {LINE_BYTES} ] || exit 7
 : > {record} || exit 6
 head -c "$need" <&3 >> {record} &
 reader=$!
 remaining=15
 got=0
 while [ "$remaining" -gt 0 ]; do
  got=$(wc -c < {record}) || exit 6
  [ "$got" -le "$need" ] || exit 6
  [ "$got" -ne "$need" ] || break
  sleep 1 &
  pause=$!
  wait "$pause" || exit 6
  pause=
  remaining=$((remaining-1))
 done
 [ "$got" -eq "$need" ] || exit 6
 wait "$reader" || exit 6
 reader=
 line=$(cat {record}) || exit 6
 [ "${{#line}}" -eq "$((need-1))" ] || exit 6
 case "$line" in "$prefix"*) payload=${{line#"$prefix"}};; *) exit 8;; esac
 [ "${{#payload}}" -eq "$want" ] || exit 9
 case "$payload" in *[!A-Za-z0-9+/=]*) exit 10;; esac
 printf '%s' "$payload" >> {encoded} || exit 11
 printf 'N2L%s:A:%s:%s\\n' "$n" "$seq" "$want"
 i=$((i+1))
done
IFS= read -r -t 15 line || exit 12
[ "$line" = "$n:END" ] || exit 13
(set -C; base64 -d {encoded} > {part}) || exit 14
[ "$(wc -c < {part})" -eq {len(data)} ] || exit 15
[ "$(sha256sum < {part})" = '{digest}  -' ] || exit 16
test -d /tmp && test ! -L /tmp && test -d {directory} && test ! -L {directory} || exit 17
test -f {part} && test ! -L {part} && test ! -e {guest} && test ! -L {guest} || exit 18
chmod 500 {part} || exit 19
stty "$saved" <&3 || exit 90
saved=
printf '\\nN2L%s:RESTORED:0\\n' "$n"
ln -T {part} {guest} && rm -f {part} || exit 20
printf 'N2L%s:DONE:{len(data)}:{digest}\\n' "$n"
'''.encode('ascii')


def setup(core,data,digest,guest):
    core._program_path(guest)
    directory=guest.rsplit('/',1)[0]
    commands=core._program_upload_commands(data,digest,guest)[:5]
    commands += [("printf 'N2L\\n' | (IFS= read -r -t 1 v && test \"$v\" = N2L)",b''),
                 ('stty -g >/dev/null && command -v sh >/dev/null',b'')]
    raw=script(data,digest,guest)
    staging=directory+'/.receiver-script.b64';target=directory+'/.receiver.sh'
    commands.append((f'(set -C; : > {staging})',b''))
    for part in chunks(raw,STAGING_RAW_CHUNK):
        commands.append((f"printf '%s' '{part}' >> {staging}",b''))
    commands += [(f'(set -C; base64 -d {staging} > {target})',b''),
                 (f'sha256sum < {target}',hashlib.sha256(raw).hexdigest().encode()+b'  -\n')]
    return commands,target,raw


def exchange(session,data,digest,guest,end,echo,start_deadline):
    nonce=session.nonce
    ready=f'N2L{nonce}:READY\r\n'.encode()
    startup=session._read_until(ready,min(start_deadline,end),cap=2048)
    if startup != echo+ready or session._pending:
        session.fault('receiver startup/READY mismatch; state unknown')
    session.event('receiver-ready',nonce=nonce)

    def send(line,deadline):
        if session._pending:session.fault('receiver residual bytes before record')
        session._check_stop()
        if len(line)>LINE_BYTES:raise ValueError('receiver line exceeds configured bound')
        if not line.endswith(b'\n') or b'\n' in line[:-1]:
            raise ValueError('receiver record requires one final newline')
        final_started=None
        for at in range(0,len(line),128):
            part=line[at:at+128]
            session._check_stop()
            if hasattr(session,'_guest_write_guard'):session._guest_write_guard()
            bound=min(deadline,session.clock()+.5)
            if session.clock()>=bound:session.fault('receiver deadline before write')
            if at+len(part)==len(line):final_started=session.clock()
            write_started=session.clock()
            count=session.t.write_binary(part,deadline=bound)
            write_completed=session.clock()
            if type(count) is int and 0<count<=len(part):
                session.tx.write(part[:count]);session.tx.flush()
            session.event('receiver-write',offset=at,requested_bytes=len(part),count=count,
                          started=write_started,completed=write_completed,deadline=bound)
            if type(count) is not int or count!=len(part) or session.clock()>=bound:
                session.fault('receiver short/late write; no retry')
            session._check_stop()
        return final_started

    authority=min(start_deadline,end)
    for index,payload in enumerate(chunks(data),1):
        started=session.clock()
        deadline=min(end,started+7)
        line=f'{nonce}:{index:04d}:{len(payload)}:{payload}\n'.encode()
        final_started=send(line,min(authority,deadline))
        expected=f'N2L{nonce}:A:{index:04d}:{len(payload)}\r\n'.encode()
        ack=session._read_until(expected,deadline,cap=256)
        # Linux may print its one-time CRNG notice while the receiver owns the
        # terminal. Only that complete, bounded prefix is unrelated to the ACK.
        if ack.endswith(expected) and ack!=expected:
            noise=ack[:-len(expected)]
            if CRNG_READY_LINE.fullmatch(noise):
                session.event('receiver-console-noise',sequence=index,notice='crng-ready')
                ack=expected
        if ack!=expected or session._pending:session.fault('receiver ACK mismatch; no retry')
        if session.clock()>=deadline:session.fault('receiver late ACK; no authority revival')
        # This precedes delivery of the sole newline and thus the next guest
        # read. Never anchor permission to an ACK's potentially stale receipt.
        authority=min(end,final_started+7)
        session.event('receiver-ack',sequence=index,encoded_bytes=len(payload),
                      record_started=started,final_write_started=final_started,
                      received=session.clock(),deadline=deadline)
    send(f'{nonce}:END\n'.encode(),authority)
    return b'',min(end,session.clock()+FINAL_SECONDS)


def run(session,core,data,digest,guest,plan,end):
    if not hasattr(session.t,'write_binary'):
        raise ValueError('receiver requires bounded native binary writes')
    commands,target,_=setup(core,data,digest,guest)
    session._guest_begin('receiver-upload',guest=guest,sha256=digest)
    for index,(command,expected) in enumerate(commands,1):
        session._check_stop()
        if session.clock()>=end:session.fault('receiver whole deadline before setup')
        body=session._command(command,f'b{index}',min(15,end-session.clock()),echo_credit=True)
        if isinstance(expected,int):
            if body.strip()!=str(expected).encode():session.fault('receiver setup size mismatch')
        elif body!=expected:session.fault('receiver setup capability/hash mismatch')
    command='sh '+shlex.quote(target)+' '+shlex.quote(session.nonce)
    if session.clock()>=end:session.fault('receiver whole deadline before startup')
    body=session._command(command,'receiver',min(15,end-session.clock()),echo_credit=True,
        continuation=lambda echo,deadline:exchange(session,data,digest,guest,end,echo,deadline))
    expected=(f'\nN2L{session.nonce}:RESTORED:0\n'
              f'N2L{session.nonce}:DONE:{len(data)}:{digest}\n').encode()
    if body!=expected:session.fault('receiver final restore/DONE mismatch')
    if session.clock()>=end:session.fault('receiver whole deadline reached')
    session._guest_complete('RESTORED0/DONE size/SHA; original status/prompt')
    return dict(plan,body='',provenance='guest byte identity checked; published without replacement; not executed')
