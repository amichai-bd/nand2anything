"""Generate host C fixtures from the explicitly authorized frozen Python oracle."""
import hashlib
import importlib
import importlib.util
import json
from pathlib import Path
import sys

HEAD = 'a56aa1ce7c7ab819ff6212150e35101fc73e7872'
PINS = {
    'n2l_live.py': 'f6420a886981711b7c53d812d5f96ca8588c1b907db3ca6b027ae516072cfe91',
    'n2l_workbench_child_wire.py': '565bac1cf6995584f33ccb438011cc34a7074c3884b14c4a5d9549b6681ec092',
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
    spec = importlib.util.spec_from_file_location('n2l103_frozen_child', oracle/'__init__.py',
                                                submodule_search_locations=[str(oracle)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    w = importlib.import_module(spec.name+'.n2l_workbench_child_wire')
    (output/'workbench_child_generated.h').write_text(w.c_definitions())
    parts = ['/* Exact child oracle '+HEAD+' */']
    def array(name, value):
        parts.append('static const unsigned char '+name+'[]={'+','.join(str(x) for x in value)+'};')
    descriptor = w.Descriptor((b'/bin/true', b'', b'a;$(literal)', b'\xff'), b'/').encode()
    array('child_descriptor', descriptor)
    rows = []
    for op in w.Operation:
        data = len(descriptor).to_bytes(4,'big') if op == w.Operation.BEGIN else descriptor if op == w.Operation.DATA else b''
        req = w.Request(op, 1 if op == w.Operation.DATA else 0, 0, data).frame(42,7,1).data
        array('child_request_'+op.name, req)
        rows.append('{CA_'+op.name+',child_request_'+op.name+',sizeof(child_request_'+op.name+')}')
    parts.append('struct child_golden {enum ca_operation op;const unsigned char *data;size_t size;};')
    parts.append('static const struct child_golden child_goldens[]={'+','.join(rows)+'};')
    for state in w.State:
        err = 2 if state in (w.State.LAUNCH_ERROR,w.State.UNKNOWN) else 0
        code = 23 if state == w.State.EXITED else -1
        array('child_event_'+state.name, w.Event(1,w.Operation.RUN,state,err,code,0).frame(42,7,1).data)
    (output/'child_golden.h').write_text('\n'.join(parts)+'\n')
    return [oracle/name for name in (*PINS,'__init__.py','binding.json')] + [output/'workbench_child_generated.h',output/'child_golden.h',Path(__file__).resolve()]
