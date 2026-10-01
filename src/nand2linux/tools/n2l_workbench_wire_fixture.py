"""Generate host C fixtures from the explicitly authorized frozen Python oracle."""
import hashlib
import importlib
import importlib.util
import json
from pathlib import Path
import sys

HEAD = '3ff31d9a61da12006dbb7a2e7bfc270690d20655'
PINS = {
    'n2l_live.py': 'd5e2567e647ad4161a0a670783d28e755c1d9843a4e5d65197b3ad39818462d8',
    'n2l_workbench_wire.py': 'a493df0d2253fdbc8443d0d54a1d2b9826c7e11fd3fdd16eddee8177e46986ea',
}


def prepare(oracle, output):
    oracle = Path(oracle).resolve()
    binding = json.loads((oracle/'binding.json').read_text())
    if binding != {'head': HEAD, 'sha256': PINS}:
        raise ValueError('wrong frozen wire oracle binding')
    for name, expected in PINS.items():
        if hashlib.sha256((oracle/name).read_bytes()).hexdigest() != expected:
            raise ValueError('wire oracle changed: '+name)
    if (oracle/'__init__.py').read_bytes():
        raise ValueError('oracle package initializer must be empty')
    spec = importlib.util.spec_from_file_location('n2l103_frozen_wire', oracle/'__init__.py',
                                                submodule_search_locations=[str(oracle)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    w = importlib.import_module(spec.name+'.n2l_workbench_wire')
    (output/'workbench_wire_generated.h').write_text(w.c_definitions())
    parts = ['/* Generated from exact Python oracle '+HEAD+'; no native struct vectors. */']

    def array(name, value):
        parts.append('static const unsigned char '+name+'[]={'+','.join(str(x) for x in value)+'};')
    begin = w.Begin(1, 8, 3, 0x0102030405060708, bytes(range(32))).encode()
    stat = w.Stat(0x0102030405060708, 0x1020304050607080, 0xffffffffffffffff, 0x81c0).encode()
    array('golden_stat', stat)
    rows = []
    for index, op in enumerate(w.Operation):
        data = (begin if op == w.Operation.BEGIN else w.encode_mode(0o700) if op == w.Operation.MODE
                else bytes(range(128)) if op in (w.Operation.PATH, w.Operation.CHUNK, w.Operation.RETARGET)
                else b'')
        request = w.Request(op, 0x11223344, 0x0102030405060708, data).frame(42,7,1).data
        event = w.Event(op,3,index,3,14,5,-7,0x11223344,0x0102030405060708,
                        bytes(range(128)),generation=1).frame(42,7,1).data
        array('request_'+op.name, request)
        array('event_'+op.name, event)
        rows.append('{WB_FILE_'+op.name+',request_'+op.name+',sizeof(request_'+op.name+'),event_'+op.name+',sizeof(event_'+op.name+')}')
    parts.append('struct wire_golden { enum wb_request op; const unsigned char *request; size_t request_size; const unsigned char *event; size_t event_size; };')
    parts.append('static const struct wire_golden goldens[]={'+','.join(rows)+'};')
    (output/'wire_golden.h').write_text('\n'.join(parts)+'\n')
    return [oracle/name for name in (*PINS, '__init__.py', 'binding.json')] + [
        output/'workbench_wire_generated.h', output/'wire_golden.h', Path(__file__).resolve()]
