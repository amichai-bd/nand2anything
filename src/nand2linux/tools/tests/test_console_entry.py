"""Host preprocessor only: prove target entry choice without target compilation."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from src.nand2linux.tools import n2l_live, n2l_workbench_wire, n2l_workbench_child_wire

ROOT=Path(__file__).resolve().parents[4]


class EntrySelection(unittest.TestCase):
    def test_only_legacy_rv32_is_freestanding(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'workdir') as directory:
            output=Path(directory)
            for filename,module in (('wire.h',n2l_live),
                                    ('workbench_wire_generated.h',n2l_workbench_wire),
                                    ('workbench_child_generated.h',n2l_workbench_child_wire)):
                (output/filename).write_text(module.c_definitions())
            for features,freestanding in (([],True),(['N2L_LIVE_LOCAL_INPUT'],False),
                                         (['N2L_LIVE_WORKBENCH'],False),
                                         (['N2L_LIVE_WORKBENCH','N2L_LIVE_LOCAL_INPUT'],False)):
                with self.subTest(features=features):
                    command=['cc','-E','-P','-D_GNU_SOURCE','-DN2L_LIVE_RV32',
                             '-D__riscv','-D__riscv_xlen=32',
                             *['-D'+x for x in features],'-I'+str(output),
                             '-Isrc/nand2linux/sw/workbench','src/nand2linux/sw/live/relay.c']
                    result=subprocess.run(command,cwd=ROOT,capture_output=True,text=True,timeout=5)
                    self.assertEqual((result.returncode,result.stderr),(0,''))
                    has_start=bool(re.search(r'void start\(long \*stack\)',result.stdout))
                    has_main=bool(re.search(r'int main\(int argc,char \*\*argv,char \*\*env\)',result.stdout))
                    self.assertEqual((has_start,has_main),(freestanding,not freestanding))


if __name__=='__main__':unittest.main()
