"""Keep the opt-in 2 Mbaud DTB identical to the legacy DTB except UART policy."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from src.nand2linux.dv.platform.shell_image import dtb_properties
from src.nand2linux.tools import n2l_boot_build, n2l_runtime_dtb


class RuntimeDtbTests(unittest.TestCase):
    def test_only_runtime_uart_properties_change(self):
        project = n2l_boot_build.PROJECT
        dtc = n2l_boot_build.resolve_tools()['dtc']
        workdir = project.parents[1] / 'workdir'
        workdir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=workdir) as directory:
            compiled = []
            for source in ('nand2linux.dts', 'nand2linux_2m.dts'):
                target = Path(directory) / (source + '.dtb')
                proc = subprocess.run(
                    [dtc, '-I', 'dts', '-O', 'dtb', '-o', str(target),
                     str(project / 'sw/platform' / source)],
                    capture_output=True, text=True, timeout=10,
                )
                self.assertEqual((proc.returncode, proc.stderr), (0, ''))
                compiled.append(dtb_properties(target.read_bytes()))

        legacy, runtime = compiled
        expected = {
            '/chosen/stdout-path': b'serial0:2000000n8\0',
            '/chosen/bootargs': b'console=tty0 console=ttyS0,2000000 earlycon=sbi\0',
            '/soc/serial@10000000/current-speed': (2_000_000).to_bytes(4, 'big'),
        }
        self.assertEqual(set(legacy), set(runtime))
        self.assertEqual({key: runtime[key] for key in expected}, expected)
        self.assertEqual({key for key in legacy if legacy[key] != runtime[key]}, set(expected))
        self.assertEqual(legacy['/soc/serial@10000000/current-speed'],
                         (500_000).to_bytes(4, 'big'))

    def test_build_records_exact_sources_and_output_and_requires_fresh_directory(self):
        workdir = n2l_runtime_dtb.ROOT / 'workdir'
        workdir.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=workdir) as directory:
            output = Path(directory) / 'runtime'
            record = n2l_runtime_dtb.build(output)
            self.assertEqual((record['schema'], record['baud']),
                             ('n2l.runtime-dtb.v1', 2_000_000))
            self.assertEqual(record['sources'], {
                source.name: n2l_runtime_dtb.digest(source)
                for source in (n2l_runtime_dtb.BASE, n2l_runtime_dtb.RUNTIME)
            })
            self.assertEqual(record['outputs']['nand2linux_2m.dtb'],
                             n2l_runtime_dtb.digest(output / 'nand2linux_2m.dtb'))
            with self.assertRaisesRegex(ValueError, 'fresh output'):
                n2l_runtime_dtb.build(output)

    def test_relative_dtc_is_the_exact_executable_attested_from_another_cwd(self):
        workdir = n2l_runtime_dtb.ROOT / 'workdir'
        workdir.mkdir(exist_ok=True)
        pinned = Path(n2l_boot_build.DEFAULT_TOOLS['dtc']).resolve()
        with tempfile.TemporaryDirectory(dir=workdir) as directory:
            output = Path(directory) / 'runtime'
            proc = subprocess.run(
                [sys.executable, '-m', 'src.nand2linux.tools.n2l_runtime_dtb',
                 '--output', str(output), '--dtc', os.path.relpath(pinned, directory)],
                cwd=directory, env={**os.environ, 'PYTHONPATH': str(n2l_runtime_dtb.ROOT)},
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual((proc.returncode, proc.stderr), (0, ''))
            record = json.loads((output / 'manifest.json').read_text())
            self.assertEqual(record['dtc']['path'], str(pinned))
            self.assertEqual(record['dtc']['sha256'], n2l_runtime_dtb.digest(pinned))


if __name__ == '__main__':
    unittest.main()
