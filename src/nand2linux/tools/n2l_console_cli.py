"""Attach to an existing console: python3 -m src.nand2linux.tools.n2l_console_cli.

Never constructs a device Session. Attachment credentials are private local
files so separate one-shot calls can intentionally share one attachment.
"""
from __future__ import annotations
import argparse
import json
import math
import os
from pathlib import Path
import shlex
import stat
import sys
import time
import uuid

from .n2l_console_control import ControlError, discover, encode, rpc, runtime_directory


def read_session(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'r') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_size > 4096:
            raise ControlError('unsafe_path', 'session file must be private user-owned regular file')
        value = json.load(stream)
    return value


def save_session(path, value):
    # Exclusive temporary file + atomic replacement; never follow a saved link.
    path = Path(path)
    if path.exists() or path.is_symlink():
        read_session(path)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(encode(value))
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class Client:
    def __init__(self, session_file, instance=None):
        self.path = Path(session_file)
        self.instance = instance
        self.session = None

    def attach(self):
        instances = discover()
        choices = [x for x in instances if not self.instance or x['instance'] == self.instance]
        if len(choices) != 1:
            raise ControlError('ambiguous_instance' if choices else 'not_found',
                               'select --instance from discover' if choices else 'no matching live console')
        selected = choices[0]
        response = rpc(selected['socket'], {'v': 1, 'id': 1, 'op': 'attach', 'instance': selected['instance']})
        if not response['ok']:
            return response
        self.session = dict(response['result'], socket=selected['socket'])
        save_session(self.path, self.session)
        # Credentials are never printed, including interactive attach.
        return dict(response, result={'instance': selected['instance'], 'generation': self.session['generation']})

    def call(self, op, **fields):
        if self.session is None:
            if self.path.exists() or self.path.is_symlink():
                self.session = read_session(self.path)
            else:
                result = self.attach()
                if not result['ok']:
                    return result
        if self.instance and self.instance != self.session['instance']:
            raise ControlError('stale_instance', 'saved attachment is bound elsewhere; explicitly attach')
        number = self.session['next_id']
        self.session['next_id'] = number + 1
        save_session(self.path, self.session)
        request = {'v': 1, 'id': number, 'op': op, **self.session, **fields}
        request.pop('socket', None)
        request.pop('next_id', None)
        response = rpc(self.session['socket'], request)
        if response['ok'] and op == 'take-control':
            self.session['generation'] = response['result']['generation']
            save_session(self.path, self.session)
        return response


def parser():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--instance')
    p.add_argument('--session-file', type=Path)
    commands = p.add_subparsers(dest='command', required=True)
    for name in ('discover', 'attach', 'state', 'capabilities', 'take-control', 'jobs', 'shell'):
        commands.add_parser(name)
    action = commands.add_parser('action')
    action.add_argument('name')
    action.add_argument('args', nargs='?', default='{}')
    confirm = commands.add_parser('confirm')
    confirm.add_argument('token')
    job = commands.add_parser('job')
    job.add_argument('job')
    job.add_argument('--wait', action='store_true')
    job.add_argument('--timeout', type=float, default=60)
    events = commands.add_parser('events')
    events.add_argument('--after', type=int, default=0)
    events.add_argument('--follow', action='store_true')
    events.add_argument('--timeout', type=float, default=60)
    return p


def execute(client, args):
    command = args.command
    if hasattr(args, 'timeout') and (not math.isfinite(args.timeout) or not 0 < args.timeout <= 3600):
        raise ControlError('invalid_arguments', 'timeout must be finite in (0,3600] seconds')
    if command == 'attach':
        return client.attach()
    if command == 'action':
        return client.call('action', name=args.name, args=json.loads(args.args))
    if command == 'confirm':
        return client.call('confirm', token=args.token)
    if command == 'job':
        deadline = time.monotonic() + args.timeout
        while True:
            response = client.call('job', job=args.job)
            if not args.wait or not response['ok'] or response['result']['state'] not in ('running', 'cancelling', 'awaiting_confirmation'):
                return response
            if time.monotonic() >= deadline:
                raise ControlError('timeout', 'job remains active; inspect before any further action')
            time.sleep(0.1)
    if command == 'events':
        deadline, after = time.monotonic() + args.timeout, args.after
        while True:
            response = client.call('events', after=after)
            if not args.follow or not response['ok'] or time.monotonic() >= deadline:
                return response
            print(json.dumps(response), flush=True)
            batch = response['result']
            after = batch['events'][-1]['seq'] if batch['events'] else batch['next']
            time.sleep(0.2)
    return client.call(command, mode='cli') if command == 'take-control' else client.call(command)


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == 'discover':
            print(json.dumps({'v': 1, 'ok': True, 'result': discover()}))
            return 0
        client = Client(args.session_file or runtime_directory() / 'client.json', args.instance)
        if args.command == 'shell':
            # Bind exactly once; later commands never auto-discover a replacement.
            initial = client.call('state')
            print(json.dumps(initial), flush=True)
            if not initial['ok']:
                return 1
            while True:
                try:
                    line = input('n2l> ' if sys.stdin.isatty() else '')
                except EOFError:
                    return 0
                if line.strip() in ('exit', 'quit'):
                    return 0  # shell exit is not app.quit
                if not line.strip():
                    continue
                try:
                    response = execute(client, parser().parse_args(shlex.split(line)))
                    print(json.dumps(response), flush=True)
                except (ValueError, OSError) as exc:
                    print(json.dumps({'ok': False, 'error': {'code': getattr(exc, 'code', 'invalid_arguments'), 'message': str(exc)}}), flush=True)
        response = execute(client, args)
        print(json.dumps(response))
        return 0 if response['ok'] else 1
    except (ValueError, OSError) as exc:
        print(json.dumps({'v': 1, 'ok': False, 'error': {'code': getattr(exc, 'code', 'disconnected'), 'message': str(exc)}}))
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
