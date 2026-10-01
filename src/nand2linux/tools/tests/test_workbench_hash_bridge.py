"""Small actual-C bridge test; generated headers, no guest startup/device."""
from pathlib import Path
import subprocess
import tempfile
import unittest
from src.nand2linux.tools import n2l_live, n2l_workbench_wire, n2l_workbench_child_wire

ROOT=Path(__file__).resolve().parents[4]


class HashBridge(unittest.TestCase):
    def test_actual_admission_event_and_receipt(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'workdir') as directory:
            output=Path(directory)
            for filename,module in (('wire.h',n2l_live),
                                    ('workbench_wire_generated.h',n2l_workbench_wire),
                                    ('workbench_child_generated.h',n2l_workbench_child_wire)):
                (output/filename).write_text(module.c_definitions())
            base='src/nand2linux/sw/workbench/'
            sources=[base+name+'.c' for name in ('service','child_reaper','worker_files','sha256','wire_adapter','child_adapter')]
            command=['cc','-std=c11','-D_GNU_SOURCE','-O2','-Wall','-Wextra','-Werror',
                     '-I'+str(output),'-I'+base,
                     'src/nand2linux/tools/tests/workbench_hash_deadlines.c',*sources,
                     '-o',str(output/'bridge')]
            result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=10)
            self.assertEqual((result.returncode,result.stdout,result.stderr),(0,'',''))
            result=subprocess.run([str(output/'bridge')],cwd=ROOT,capture_output=True,text=True,timeout=2)
            self.assertEqual((result.returncode,result.stdout,result.stderr),(0,'',''))


if __name__=='__main__':unittest.main()
