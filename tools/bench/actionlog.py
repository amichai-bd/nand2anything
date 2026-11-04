"""Allowlisted action log: `workdir/bench/actions.jsonl`.

Every field is checked against a closed vocabulary or an exact format before
it is written, so no password, token, key event, screen, memory, file content
or free-form argument can reach the log through a rejection or error text.
"""
import json
import os
import re
import time
from pathlib import Path

from registry import ROOT

DEFAULT_PATH = ROOT / 'workdir/bench/actions.jsonl'
# Later sub-issues add their action names here (program, load, keyboard, screen).
# 'synthesize' queues a job; 'synthesis' records how it ended; 'cancel' is the owner's cancel request.
ACTIONS = frozenset({'start', 'request', 'login', 'logout', 'expire', 'confirm', 'attach', 'detach',
                     'synthesize', 'synthesis', 'cancel', 'program', 'load'})
RESULTS = frozenset({'ok', 'refused-credentials', 'refused-rate', 'refused-auth', 'refused-origin',
                     'refused-confirmation', 'refused-absent', 'refused-busy', 'refused-mismatch',
                     'refused-state', 'refused-input', 'failed', 'cancelled', 'error'})
SHA256 = re.compile(r'[0-9a-f]{64}')


class ActionLog:
    def __init__(self, boards, projects, path=DEFAULT_PATH, clock=time.time):
        self.boards = frozenset(boards)
        self.projects = frozenset(projects)
        self.path = Path(path)
        self.clock = clock

    def entry(self, action, result, board=None, project=None, image_sha256=None):
        """The exact record, or ValueError naming only the field (never its value)."""
        if action not in ACTIONS:
            raise ValueError('action not allowlisted')
        if result not in RESULTS:
            raise ValueError('result not allowlisted')
        record = dict(time=round(self.clock(), 3), action=action)
        for name, value, allowed in (('board', board, self.boards), ('project', project, self.projects)):
            if value is not None:
                if value not in allowed:
                    raise ValueError(f'{name} not registered')
                record[name] = value
        if image_sha256 is not None:
            if not isinstance(image_sha256, str) or not SHA256.fullmatch(image_sha256):
                raise ValueError('image_sha256 must be 64 lowercase hex digits')
            record['image_sha256'] = image_sha256
        record['result'] = result
        return record

    def record(self, action, result, **fields):
        line = json.dumps(self.entry(action, result, **fields), separators=(',', ':')) + '\n'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        try:
            os.write(fd, line.encode())
        finally:
            os.close(fd)
