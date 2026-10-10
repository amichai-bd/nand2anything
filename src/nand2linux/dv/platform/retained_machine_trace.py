"""Frozen default-map trace of the 64 retained machine-vector images.

The images come from ``test_machine_checkpoint.machine_vectors`` at seed 85.
Each image runs on the default ``Machine`` (0..1023 byte map) with the retained
model clock (cycles start at 1 and advance by 4 per retirement). The fixture
``retained_machine_trace.json`` stores every Observation and a digest of the
full architectural state after every step, plus each image's hash, stop PC and
final register/CSR state. It is a committed, portable reference: it is not the
retired pre-address-policy model object, and regenerating it is a deliberate
reviewed change (the consuming test pins the fixture's SHA-256).

Regenerate only after reviewing an intended default-map behavior change:
``python3 -m src.nand2linux.dv.platform.retained_machine_trace --write``
"""
import ast
import asyncio
import hashlib
import json
import random
import sys
from dataclasses import astuple, fields
from pathlib import Path
from types import SimpleNamespace

from .baremetal_model import Observation
from .machine_model import Machine
from src.nand2doom.dv.core import rv32im_model as enc

HERE = Path(__file__).resolve().parent
FIXTURE = HERE / 'retained_machine_trace.json'
SEED = 85
BOUND = 1500
FIELDS = [f.name for f in fields(Observation)]


def images():
    """Return [(words, stop_pc)] for every retained default program, in order."""
    tree = ast.parse((HERE / 'test_machine_checkpoint.py').read_text())
    nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
             and n.name in ('terminated', 'trap_program', 'machine_vectors')]
    for n in nodes:
        n.decorator_list = []
    found = []

    class Collector:
        cycles = 0

        async def run(self, words, *, stop_pc=None, **kwargs):
            found.append((list(words), stop_pc))
            return run_image(words, stop_pc)[0]

    env = {name: getattr(enc, name) for name in
           ('encode_i', 'encode_s', 'encode_j', 'encode_b', 'encode_r', 'load_immediate')}
    env.update(CSR=enc.encode_csr, NOP=0x13, Runner=lambda _: Collector(), random=random,
               os=SimpleNamespace(environ={'DV_SEED': str(SEED)}),
               cocotb=SimpleNamespace(log=SimpleNamespace(info=lambda *a: None)))
    module = ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[]))
    exec(compile(module, '<retained-vectors>', 'exec'), env)
    # The retained in-line assertions run against the live model's events.
    asyncio.run(env['machine_vectors'](None))
    return found


def state(machine):
    """Full architectural state, excluding only the opt-in address policy."""
    extra = set(vars(machine)) - {'base', 'size', 'memory', 'reg', 'pc', 'order',
                                  'instret', 'cycles', 'priv', 'csr'}
    assert not extra, f'unreviewed Machine state {sorted(extra)}'
    assert (machine.base, machine.size) == (0, 1024) and isinstance(machine.memory, list)
    return dict(memory=list(machine.memory), reg=list(machine.reg), pc=machine.pc,
                order=machine.order, instret=machine.instret, cycles=machine.cycles,
                priv=machine.priv, csr={str(k): v for k, v in sorted(machine.csr.items())})


def digest(value):
    text = json.dumps(value, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def run_image(words, stop_pc, machine_class=Machine):
    """Run one image with the retained clock; return (events, steps, machine)."""
    machine = machine_class(words)
    machine.cycles = 1
    events, steps = [], []
    for _ in range(BOUND):
        event = machine.step()
        events.append(event)
        steps.append(list(astuple(event)) + [digest(state(machine))])
        if event.pc == stop_pc:
            break
        machine.cycles += 4
    else:
        raise AssertionError('retained model bound')
    return events, steps, machine


def record(words, stop_pc, machine_class=Machine):
    _, steps, machine = run_image(words, stop_pc, machine_class)
    final = state(machine)
    return dict(image_sha256=digest_words(words), words=len(words), stop_pc=stop_pc,
                steps=steps, final={k: final[k] for k in ('pc', 'order', 'instret', 'priv', 'reg', 'csr')})


def digest_words(words):
    return hashlib.sha256(b''.join(w.to_bytes(4, 'little') for w in words)).hexdigest()


def render(programs):
    """Deterministic text: one retirement per line for reviewable diffs."""
    head = json.dumps(dict(
        schema=1, seed=SEED, fields=FIELDS + ['state_digest'],
        source='src/nand2linux/dv/platform/test_machine_checkpoint.py::machine_vectors',
        model='src/nand2linux/dv/platform/machine_model.py Machine(words) default map',
        provenance=('Recorded from the default Machine map at nand2anything main 7fd17a1 '
                    '(machine_model.py blob 681c57d0, unchanged since cd06c87). Replaces '
                    'the unrecoverable pre-address-policy object 8a8ba95; it is not that object.'),
    ), sort_keys=True)
    lines = ['{"header":' + head + ',', '"programs":[']
    for index, program in enumerate(programs):
        meta = {k: program[k] for k in ('image_sha256', 'words', 'stop_pc', 'final')}
        lines.append('{"meta":' + json.dumps(meta, sort_keys=True, separators=(',', ':')) + ',"steps":[')
        steps = [json.dumps(step, separators=(',', ':')) for step in program['steps']]
        lines.append(',\n'.join(steps))
        lines.append(']}' + (',' if index + 1 < len(programs) else ''))
    lines.append(']}')
    return '\n'.join(lines) + '\n'


def load(path=FIXTURE):
    data = json.loads(Path(path).read_text())
    return data['header'], [dict(m['meta'], steps=m['steps']) for m in data['programs']]


def main(argv):
    text = render([record(words, stop) for words, stop in images()])
    if argv[1:] == ['--write']:
        FIXTURE.write_text(text)
        print(f'wrote {FIXTURE} sha256={hashlib.sha256(text.encode()).hexdigest()}')
        return 0
    if argv[1:]:
        print(__doc__)
        return 2
    print(hashlib.sha256(text.encode()).hexdigest())
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
