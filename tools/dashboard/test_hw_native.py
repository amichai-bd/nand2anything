"""Opt-in harmless Windows descendant qualification; no Quartus or devices.

HW_NATIVE_TEST_PYTHON supplies the WSL path to a native Windows Python.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from hw_data import atomic_json
from hw_extract import winpath


@unittest.skipUnless(os.environ.get('HW_NATIVE_TEST_PYTHON'),'native Windows fixture requires explicit HW_NATIVE_TEST_PYTHON')
class NativeLifecycle(unittest.TestCase):
    def test_owned_descendant_cancel_and_inherited_logs(self):
        parent=Path('workdir/dashboard/native-fixture').resolve()
        parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as temporary:
            output=Path(temporary)
            fixture=output/'fixture.py'
            fixture.write_text('''import sys,subprocess,time
from pathlib import Path
out=Path(sys.argv[1])
if len(sys.argv)==2:
    child=subprocess.Popen([sys.executable,__file__,str(out),'child'])
    print('PARENT spawned',child.pid,flush=True)
    time.sleep(60)
else:
    print('CHILD alive',flush=True)
    while True:
        (out/'heartbeat').write_text(str(time.time()))
        time.sleep(.05)
''')
            python=os.environ['HW_NATIVE_TEST_PYTHON']
            request=dict(argv=[winpath(python),winpath(fixture),winpath(output)],cwd=winpath(output),
                         cancel=winpath(output/'cancel'),owner=winpath(output/'owner.json'),
                         result=winpath(output/'result.json'),log=winpath(output/'tool.log'),timeout=10)
            atomic_json(output/'request.json',request)
            process=subprocess.Popen([python,winpath(Path(__file__).with_name('hw_native.py')),winpath(output/'request.json')],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            try:
                deadline=time.monotonic()+8
                while not (output/'heartbeat').exists() and time.monotonic()<deadline:
                    time.sleep(.05)
                self.assertTrue((output/'heartbeat').exists())
                (output/'cancel').touch()
                process.communicate(timeout=8)
                result=json.loads((output/'result.json').read_text())
                self.assertEqual(result['state'],'cancelled')
                self.assertEqual(result['active_processes'],0)
                heartbeat=(output/'heartbeat').read_text()
                time.sleep(.15)
                self.assertEqual((output/'heartbeat').read_text(),heartbeat)
                log=(output/'tool.log').read_text()
                self.assertIn('PARENT spawned',log)
                self.assertIn('CHILD alive',log)
            finally:
                (output/'cancel').touch()
                process.communicate(timeout=15)
