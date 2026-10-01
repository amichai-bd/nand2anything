"""Execute patched upstream functions with deterministic CSR/SBI boundary mocks.

The upstream retained inputs are extracted to workdir/CPU-PMON-01/sources first.
No guest/scheduler or physical evidence is implied by these native tests.
"""
import re
import tarfile
import tempfile
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
EVIDENCE = ROOT / 'workdir/CPU-PMON-01'


def function(source, name):
    match = re.search(r'^.*\b' + name + r'\([^;]*?\)\n\{', source, re.M)
    if not match:
        raise AssertionError(name)
    start = match.start()
    cursor = match.end()
    level = 1
    while level:
        level += (source[cursor] == '{') - (source[cursor] == '}')
        cursor += 1
    return source[start:cursor] + '\n'


class PmonSourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        cls.out = Path(tempfile.mkdtemp(prefix='native-', dir=EVIDENCE))
        cls.patched = cls.out/'sources'
        third = ROOT/'src/nand2linux/sw/third_party'
        # The bundle and archive are the retained licensed inputs, not an
        # unverified prepatched workdir. Keep each invocation's evidence.
        subprocess.run(['git', 'clone', '--quiet', str(third/'opensbi.bundle'),
                        str(cls.patched/'opensbi')], check=True, timeout=30,
                       capture_output=True)
        head = subprocess.check_output(['git', '-C', str(cls.patched/'opensbi'),
                                        'rev-parse', 'HEAD'], text=True).strip()
        assert head == '057eb10b6d523540012e6947d5c9f63e95244e94'
        names = ['linux-6.12.109/drivers/perf/riscv_pmu.c',
                 'linux-6.12.109/drivers/perf/riscv_pmu_sbi.c']
        with tarfile.open(third/'downloads/linux/linux-6.12.109.tar.xz', 'r|xz') as archive:
            for member in archive:
                if member.name in names:
                    target = cls.patched/member.name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(archive.extractfile(member).read())
        for tree, patch in [
            ('opensbi', 'sw/firmware/patches/0001-pmu-coherent-counting.patch'),
            ('linux-6.12.109', 'sw/linux/buildroot/patches/linux/0001-riscv-pmu-coherent-counting.patch'),
        ]:
            result = subprocess.run(['patch', '--batch', '--fuzz=0', '-p1', '-i',
                                     str(ROOT/'src/nand2linux'/patch)],
                                    cwd=cls.patched/tree, check=True,
                                    capture_output=True, text=True, timeout=10)
            (cls.out/(tree+'-patch.log')).write_text(result.stdout)

    def compile_run(self, name, body):
        path = self.out / (name + '.c')
        path.write_text(body)
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Wextra', '-Werror',
                        str(path), '-o', str(self.out/name)], check=True, timeout=30)
        result = subprocess.run([str(self.out/name)], check=True, capture_output=True,
                                text=True, timeout=5)
        (self.out/(name + '.log')).write_text(result.stdout)

    def test_helper_cleanup_and_no_excludes(self):
        template = Path(__file__).with_name('pmon_api_host.c').read_text()
        self.compile_run('api', template.replace('PERF_HEADER',
                         str(ROOT/'src/nand2linux/sw/pmon/perf.h')))

    def test_firmware_group_boundary(self):
        src = (self.patched/'opensbi/lib/sbi/sbi_pmu.c').read_text()
        functions = '\n'.join(function(src, f) for f in (
            'pmu_ctr_write_hw', 'pmu_batch_mask', 'pmu_batch_validate',
            'sbi_pmu_ctr_start', 'sbi_pmu_ctr_stop'))
        template = (Path(__file__).with_name('pmon_firmware_host.c')).read_text()
        self.compile_run('firmware', template.replace('/* ACTUAL_FUNCTIONS */', functions))

    def test_linux_batch_failure_and_rollback(self):
        src = (self.patched/'linux-6.12.109/drivers/perf/riscv_pmu_sbi.c').read_text()
        functions = '\n'.join(function(src, f) for f in (
            'n2l_batch_fail', 'n2l_pmu_disable', 'n2l_pmu_enable',
            'n2l_ctr_start', 'n2l_ctr_stop', 'pmu_sbi_event_init'))
        template = Path(__file__).with_name('pmon_linux_host.c').read_text()
        self.compile_run('linux-batch', template.replace('/* ACTUAL_FUNCTIONS */', functions))

    def test_rv32_delta_and_live_carry(self):
        src = (self.patched/'linux-6.12.109/drivers/perf/riscv_pmu.c').read_text()
        update = function(src, 'riscv_pmu_event_update')
        self.assertIn('u64 cmask;', update)
        template = Path(__file__).with_name('pmon_delta_host.c').read_text()
        self.compile_run('delta', template.replace('/* ACTUAL_FUNCTIONS */', update))
        src = (self.patched/'linux-6.12.109/drivers/perf/riscv_pmu_sbi.c').read_text()
        # Execute the actual hardware-read branch, including retry ordering.
        begin = src.index('\t\tif (IS_ENABLED(CONFIG_32BIT)) {', src.index('static u64 pmu_sbi_ctr_read('))
        end = src.index('\n\t}\n\n\treturn val;', begin)
        code = src[begin:end]
        template = Path(__file__).with_name('pmon_carry_host.c').read_text()
        self.compile_run('carry', template.replace('/* ACTUAL_FUNCTIONS */', code))


if __name__ == '__main__':
    unittest.main()
