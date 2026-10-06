"""Boot ROM directory builder: real pinned toolchain on this machine, offline, ~1 s."""
import json
import tempfile
import threading
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

from src.nand2linux.tools import n2l_boot_build as bb
from src.nand2linux.tools import n2l_console_quartus as q
from src.nand2linux.tools import n2l_workbench as host

host.WORKDIR.mkdir(exist_ok=True)


class BootBuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=host.WORKDIR); self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / 'boot'

    def test_build_matches_the_declared_producer_contract_and_stages(self):
        manifest = bb.build(self.out)
        declared = bb.declared()
        self.assertEqual((manifest['protocol'], sorted(manifest['inputs']), sorted(manifest['outputs'])),
                         ('N2L1', sorted(declared['inputs']), sorted(declared['outputs'])))
        for rel, digest in manifest['inputs'].items():
            self.assertEqual(bb.sha256((bb.ROOT / rel).read_bytes()), digest)
        for name, digest in manifest['outputs'].items():
            self.assertEqual(bb.sha256((self.out / name).read_bytes()), digest)
        self.assertEqual(json.loads((self.out / 'manifest.json').read_text()), manifest)
        self.assertTrue((self.out / 'build.log').is_file() and (self.out / 'tools.json').is_file())
        import subprocess, sys
        plan = subprocess.run([sys.executable, '-B', str(bb.ROOT / 'src/nand2linux/tools/n2l_quartus.py'), '--plan', '--boot', str(self.out),
                               '--output', str(Path(self.temp.name) / 'q')], cwd=bb.ROOT, capture_output=True, text=True, timeout=120)
        self.assertEqual(plan.returncode, 0, plan.stderr)   # the staging owner accepts the fresh directory
        self.assertEqual(json.loads(plan.stdout)['qsf'], 'src/nand2linux/fpga/n2l_de10_lite.qsf')
        with self.assertRaisesRegex(ValueError, 'fresh output'):
            bb.build(self.out)                                # never reused or overwritten

    def test_missing_tool_and_wrong_version_are_named(self):
        with self.assertRaisesRegex(ValueError, 'dtc: /nonexistent'):
            bb.resolve_tools({'dtc': '/nonexistent/dtc'})
        fake = Path(self.temp.name) / 'gcc'; fake.write_text('#!/bin/sh\necho "gcc (fake) 12.0.0"\n'); fake.chmod(0o755)
        with self.assertRaisesRegex(ValueError, 'version 13.2.0 required'):
            bb.check_versions({'gcc': str(fake)})

    def test_console_synthesize_builds_the_boot_directory_first(self):
        bin_dir = Path(self.temp.name) / 'qbin'; bin_dir.mkdir()
        for name in ('jtagconfig', 'quartus_pgm'):
            (bin_dir / (name + '.exe')).write_text('#!/bin/sh\n'); (bin_dir / (name + '.exe')).chmod(0o755)
        sh = bin_dir / 'quartus_sh.exe'
        sh.write_text('#!/bin/sh\necho "Info: fake compile of $3 in $(pwd)"\nmkdir -p output_files\necho bits > output_files/$3.sof\n'); sh.chmod(0o755)
        step = SimpleNamespace(log=[], cancel=threading.Event(), fraction=None); step.note = step.log.append
        with unittest.mock.patch.object(q.time, 'strftime', return_value='test-' + Path(self.temp.name).name):
            result = q.synthesize(step, board='de10_lite', quartus_bin=bin_dir, checkout=bb.ROOT)   # default run dir: below this checkout's workdir
        out = Path(result['log']).parent
        self.assertTrue(out.is_relative_to(bb.ROOT / 'workdir/console/quartus'), out)
        self.addCleanup(lambda: __import__('shutil').rmtree(out, ignore_errors=True))
        self.assertEqual(result['status'], 'ok')
        self.assertTrue((out / 'boot/manifest.json').is_file() and (out / 'boot.log').is_file())
        self.assertTrue(Path(result['sof']).is_file() and result['sof'].endswith('output_files/n2l_de10_lite.sof'))
        self.assertTrue((out / 'stage/inputs.json').is_file())
        self.assertTrue(any(line.startswith('boot ROM: building') for line in step.log))


if __name__ == '__main__':
    unittest.main()
