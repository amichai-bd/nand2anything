"""Host readiness detection and remediation against injected native-Linux and WSL2 hosts."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/host'))
import host_check  # noqa: E402

CFG = host_check.load_config()
WIN_BIN = '/mnt/c/altera_lite/25.1std/quartus/bin64'
SHIMS = '/home/u/tools/quartus-wsl/bin'


class FakeHost:
    """Executables are a dict of path -> (rc, --version output)."""

    def __init__(self, wsl=False, env=None, executables=None, files=(), cocotb='2.1.0',
                 python=(3, 14), managed=False, pillow='10.2.0', aiohttp='3.14.5', os_ids=('ubuntu', 'debian'),
                 modules=('yaml', 'pytest', 'markdown_it', 'pygments', 'jsonschema', 'numpy', 'aiohttp')):
        self.wsl = wsl
        self.env = dict(env or {})
        self.executables = dict(executables or {})
        self.files = set(files)
        self.cocotb = cocotb
        self.python = python
        self.managed = managed
        self.pillow = pillow
        self.aiohttp = aiohttp
        self.ids = set(os_ids)
        self.modules = set(modules)

    def which(self, name):
        if '/' in name:
            return name if name in self.executables else None
        for directory in self.env.get('PATH', '/usr/bin').split(':'):
            if f'{directory}/{name}' in self.executables:
                return f'{directory}/{name}'
        return None

    def run(self, argv):
        return self.executables.get(argv[0], (127, 'missing'))

    def glob(self, pattern):
        return [WIN_BIN] if self.wsl and 'altera_lite' in pattern and f'{WIN_BIN}/quartus_sh.exe' in self.files else []

    def is_file(self, path):
        return path in self.files

    def osrelease(self):
        return '6.6.87.2-microsoft-standard-WSL2' if self.wsl else '6.9.1-arch1-1'

    def python_version(self):
        return self.python

    def os_ids(self):
        return self.ids

    def module_available(self, name):
        return name in self.modules

    def dist_version(self, name):
        return {'cocotb': self.cocotb, 'pillow': self.pillow, 'aiohttp': self.aiohttp}.get(name)

    def externally_managed(self):
        return self.managed


def ready_native(**overrides):
    root = '/opt/quartus'
    options = dict(
        env={'PATH': f'/usr/bin:{root}/bin', 'QUARTUS_BIN': f'{root}/bin', 'QUARTUS_ROOTDIR': root},
        executables={'/usr/bin/git-lfs': (0, 'git-lfs/3.4.1\n'),
                     '/usr/bin/verilator': (0, 'Verilator 5.052 2026-09-05 rev v5.052\n'),
                     f'{root}/bin/quartus_sh': (0, 'Quartus Prime Shell\nVersion 25.1std.0 Build 1129\n'),
                     '/usr/bin/riscv64-unknown-elf-gcc': (0, 'riscv64-unknown-elf-gcc (13.2.0-11ubuntu1+12) 13.2.0\n'),
                     '/usr/bin/riscv64-unknown-elf-objcopy': (0, 'GNU objcopy (2.42-1ubuntu1+6) 2.42\n'),
                     '/usr/bin/riscv64-unknown-elf-nm': (0, 'GNU nm (2.42-1ubuntu1+6) 2.42\n'),
                     '/usr/bin/riscv64-unknown-elf-readelf': (0, 'GNU readelf (2.42-1ubuntu1+6) 2.42\n'),
                     '/usr/bin/riscv64-unknown-elf-objdump': (0, 'GNU objdump (2.42-1ubuntu1+6) 2.42\n'),
                     **{f'/usr/bin/{tool}': (0, '') for tool in ('make', 'cc', 'c++', 'cpio', 'patch')},
                     '/usr/bin/dtc': (0, 'Version: DTC 1.7.2\n')},
        files={f'{root}/bin/quartus_sh', f'{root}/libraries/megafunctions/sld_hub.vhd'})
    options.update(overrides)
    return FakeHost(**options)


def by_name(host):
    return {item.name: item for item in host_check.run_checks(host, CFG)}


class CheckTests(unittest.TestCase):
    def test_ready_native_host_passes_every_item(self):
        items = by_name(ready_native())
        self.assertEqual({item.status for item in items.values()}, {'PASS'})
        self.assertIn('native Linux', items['host'].detail)

    def test_old_verilator_fails_with_pinned_build_fix(self):
        host = ready_native()
        host.executables['/usr/bin/verilator'] = (0, 'Verilator 5.020 2024-01-01 rev (Debian 5.020-1)\n')
        item = by_name(host)['verilator']
        self.assertEqual(item.status, 'FAIL')
        self.assertIn('5.020', item.detail)
        self.assertTrue(any('--branch v5.052' in line for line in item.fix))
        self.assertTrue(any('export VERILATOR=$HOME/tools/verilator-5.052' in line for line in item.fix))

    def test_verilator_env_takes_precedence_over_path(self):
        host = ready_native()
        host.env['VERILATOR'] = '/x/verilator'
        host.executables['/x/verilator'] = (0, 'Verilator 5.020\n')
        item = by_name(host)['verilator']
        self.assertEqual(item.status, 'FAIL')
        self.assertIn('/x/verilator', item.detail)

    def test_missing_cocotb_and_lfs_name_their_installs(self):
        host = ready_native(cocotb=None, managed=True)
        del host.executables['/usr/bin/git-lfs']
        items = by_name(host)
        self.assertEqual(items['cocotb'].status, 'FAIL')
        self.assertIn('--break-system-packages -r tools/build/requirements-dv.txt', items['cocotb'].fix[0])
        self.assertEqual(items['git-lfs'].status, 'FAIL')
        self.assertIn('git-lfs', items['git-lfs'].fix[0])

    def test_wrong_cocotb_version_fails(self):
        item = by_name(ready_native(cocotb='1.9.2'))['cocotb']
        self.assertEqual(item.status, 'FAIL')
        self.assertIn('1.9.2', item.detail)

    def test_old_python_fails(self):
        self.assertEqual(by_name(ready_native(python=(3, 10)))['python'].status, 'FAIL')

    def test_python_without_zstd_and_missing_pillow_only_warn(self):
        items = by_name(ready_native(python=(3, 12), pillow=None, managed=True))
        self.assertEqual((items['python'].status, items['python-zstd'].status), ('PASS', 'WARN'))
        self.assertEqual(items['pillow'].status, 'WARN')
        self.assertIn('--break-system-packages pillow==10.2.0', items['pillow'].fix[0])

    def test_wsl_windows_only_prefers_native_install_then_shims(self):
        host = ready_native(wsl=True, env={'PATH': '/usr/bin'}, files={f'{WIN_BIN}/quartus_sh.exe'})
        del host.executables['/opt/quartus/bin/quartus_sh']
        items = by_name(host)
        self.assertIn('WSL2', items['host'].detail)
        self.assertEqual(items['quartus'].status, 'FAIL')
        self.assertIn('only a Windows install', items['quartus'].detail)
        fix = items['quartus'].fix
        self.assertIn('install Quartus Prime Lite 25.1std for Linux into $HOME/intelFPGA_lite', fix[0])
        self.assertIn('export PATH="$HOME/intelFPGA_lite/25.1/quartus/bin:$PATH"', fix[1])
        self.assertTrue(fix[2].startswith('fallback only:'))
        self.assertIn(f'quartus-shims --source {WIN_BIN}', fix[2])
        self.assertEqual(items['quartus-bin'].status, 'WARN')
        self.assertEqual(items['quartus-rootdir'].status, 'WARN')
        self.assertIn('QUARTUS_ROOTDIR=$HOME/intelFPGA_lite/25.1/quartus', items['quartus-rootdir'].fix[0])
        self.assertIn('Windows-only fallback: /mnt/c/altera_lite/25.1std/quartus', items['quartus-rootdir'].fix[0])

    def test_installed_native_quartus_off_path_needs_only_exports(self):
        host = ready_native(wsl=True, env={'PATH': '/usr/bin'},
                            files={'~/intelFPGA_lite/25.1/quartus/bin/quartus_sh', f'{WIN_BIN}/quartus_sh.exe'})
        del host.executables['/opt/quartus/bin/quartus_sh']
        items = by_name(host)
        self.assertEqual(items['quartus'].fix, [
            'export PATH="$HOME/intelFPGA_lite/25.1/quartus/bin:$PATH" '
            'QUARTUS_BIN=$HOME/intelFPGA_lite/25.1/quartus/bin '
            'QUARTUS_ROOTDIR=$HOME/intelFPGA_lite/25.1/quartus   # add to ~/.bashrc'])
        self.assertEqual(items['quartus-bin'].status, 'PASS')
        self.assertNotIn('Windows', items['quartus-rootdir'].fix[0])

    def test_wsl_shimmed_quartus_passes(self):
        root = '/mnt/c/altera_lite/25.1std/quartus'
        host = ready_native(
            wsl=True,
            env={'PATH': f'/usr/bin:{SHIMS}', 'QUARTUS_BIN': SHIMS, 'QUARTUS_ROOTDIR': root},
            files={f'{SHIMS}/quartus_sh', f'{root}/libraries/megafunctions/sld_hub.vhd'})
        host.executables[f'{SHIMS}/quartus_sh'] = (0, 'TBBmalloc: skip\nVersion 25.1std.0 Build 1129\n')
        self.assertEqual({item.status for item in by_name(host).values()}, {'PASS'})

    def test_native_without_quartus_suggests_linux_install(self):
        host = ready_native(env={'PATH': '/usr/bin'})
        item = by_name(host)['quartus']
        self.assertEqual(item.status, 'FAIL')
        self.assertIn('for Linux', item.fix[0])

    def test_quartus_sh_override_does_not_mask_missing_path(self):
        host = ready_native()
        host.env.update(PATH='/usr/bin', QUARTUS_SH='/opt/quartus/bin/quartus_sh')
        items = by_name(host)
        self.assertEqual((items['quartus'].status, items['quartus-sh'].status), ('FAIL', 'PASS'))
        self.assertIn('(PATH)', items['quartus'].detail)
        self.assertTrue(any('PATH' in line for line in items['quartus'].fix))

    def test_broken_quartus_sh_override_fails_on_its_own(self):
        host = ready_native()
        host.env['QUARTUS_SH'] = '/missing/quartus_sh'
        items = by_name(host)
        self.assertEqual((items['quartus'].status, items['quartus-sh'].status), ('PASS', 'FAIL'))

    def test_missing_level0_modules_fail_with_distro_commands(self):
        items = by_name(ready_native(modules=('pytest', 'markdown_it', 'pygments', 'jsonschema', 'numpy', 'aiohttp')))
        self.assertEqual(items['level0-python'].status, 'FAIL')
        self.assertEqual(items['level0-python'].fix[0], 'sudo apt install python3-yaml')
        arch = by_name(ready_native(modules=(), os_ids=('arch',)))['level0-python']
        # Unversioned modules use the distribution; aiohttp has a minimum the distributions lag.
        self.assertEqual(arch.fix, [
            'sudo pacman -S --needed python-yaml python-pytest python-markdown-it-py python-pygments python-jsonschema python-numpy',
            '# or: python3 -m pip install --user pyyaml pytest markdown-it-py pygments jsonschema numpy',
            "python3 -m pip install --user 'aiohttp>=3.14.0,<4'"])

    def test_module_with_a_minimum_is_pinned_through_pip_never_a_distro_package(self):
        for os_ids in (('ubuntu', 'debian'), ('arch',)):
            with self.subTest(os_ids=os_ids):
                item = by_name(ready_native(modules=('yaml', 'pytest', 'markdown_it', 'pygments', 'jsonschema', 'numpy'), aiohttp=None,
                                            os_ids=os_ids, managed=True))['level0-python']
                self.assertEqual(item.status, 'FAIL')
                self.assertIn('missing Python modules aiohttp', item.detail)
                self.assertEqual(item.fix, ["python3 -m pip install --user --break-system-packages 'aiohttp>=3.14.0,<4'"])

    def test_level0_module_below_its_minimum_fails_with_a_pinned_install(self):
        for version in ('3.9.1', '3.13.5', None):   # Ubuntu 24.04 apt, Arch extra, or no distribution metadata
            with self.subTest(version=version):
                item = by_name(ready_native(aiohttp=version))['level0-python']
                self.assertEqual(item.status, 'FAIL')
                self.assertIn(f"aiohttp {version or 'unknown version'} < 3.14.0", item.detail)
                self.assertEqual(item.fix, ["python3 -m pip install --user 'aiohttp>=3.14.0,<4'"])
        self.assertEqual(by_name(ready_native(aiohttp='3.14.0'))['level0-python'].status, 'PASS')
        managed = by_name(ready_native(aiohttp='3.9.1', managed=True))['level0-python']
        self.assertEqual(managed.fix, ["python3 -m pip install --user --break-system-packages 'aiohttp>=3.14.0,<4'"])

    def test_riscv_pin_covers_every_prefixed_tool(self):
        host = ready_native()
        host.executables['/usr/bin/riscv64-unknown-elf-gcc'] = (0, 'riscv64-unknown-elf-gcc (GCC) 15.1.0\n')
        del host.executables['/usr/bin/riscv64-unknown-elf-readelf']
        item = by_name(host)['riscv-gcc']
        self.assertEqual(item.status, 'WARN')
        self.assertIn('needs 13.2.0', item.detail)
        self.assertIn('riscv64-unknown-elf-readelf not found', item.detail)
        self.assertIn('gcc-riscv64-unknown-elf', item.fix[0])
        arch = ready_native(os_ids=('arch',))
        del arch.executables['/usr/bin/riscv64-unknown-elf-nm']
        self.assertIn('riscv64-unknown-elf-<tool>', by_name(arch)['riscv-gcc'].fix[0])

    def test_distrobox_exported_ubuntu_toolchain_passes_ahead_of_arch_tools(self):
        # Ubuntu 24.04 packages exported from a distrobox, ahead of Arch's newer riscv64-elf tools.
        host = ready_native(os_ids=('arch',))
        export_dir = '/home/u/tools/riscv64-unknown-elf/bin'
        host.env['PATH'] = f"{export_dir}:{host.env['PATH']}"
        host.executables[f'{export_dir}/riscv64-unknown-elf-gcc'] = (
            0, 'riscv64-unknown-elf-gcc (13.2.0-11ubuntu1+12) 13.2.0\n')
        for tool in ('objcopy', 'nm', 'readelf', 'objdump'):
            host.executables[f'{export_dir}/riscv64-unknown-elf-{tool}'] = (
                0, f'GNU {tool} (2.42-1ubuntu1+6) 2.42\n')
        for tool in ('gcc', 'objcopy', 'nm', 'readelf', 'objdump'):
            host.executables[f'/usr/bin/riscv64-unknown-elf-{tool}'] = (0, f'{tool} 15.1.0 / 2.45\n')
        self.assertEqual(by_name(host)['riscv-gcc'].status, 'PASS')

    def test_xpack_13_2_with_binutils_2_41_is_rejected(self):
        # xPack riscv-none-elf 13.2.0 ships binutils 2.41; linking its names does not meet the 2.42 pin.
        host = ready_native(os_ids=('arch',))
        host.executables['/usr/bin/riscv64-unknown-elf-gcc'] = (
            0, 'riscv-none-elf-gcc (xPack GNU RISC-V Embedded GCC x86_64) 13.2.0\n')
        for tool in ('objcopy', 'nm', 'readelf', 'objdump'):
            host.executables[f'/usr/bin/riscv64-unknown-elf-{tool}'] = (
                0, f'GNU {tool} (xPack GNU RISC-V Embedded GCC x86_64) 2.41\n')
        item = by_name(host)['riscv-gcc']
        self.assertEqual((item.status, item.detail.count('needs 2.42')), ('WARN', 4))
        self.assertIn('distrobox', item.fix[0])

    def test_missing_build_tools_fail_and_software_tools_warn(self):
        host = ready_native(os_ids=('arch',))
        for tool in ('c++', 'cpio'):
            del host.executables[f'/usr/bin/{tool}']
        items = by_name(host)
        self.assertEqual(items['build-tools'].status, 'FAIL')
        self.assertIn('c++', items['build-tools'].detail)
        self.assertEqual(items['build-tools'].fix, ['sudo pacman -S --needed base-devel'])
        self.assertEqual((items['software-tools'].status, items['software-tools'].fix),
                         ('WARN', ['sudo pacman -S --needed cpio']))
        ubuntu = ready_native()
        del ubuntu.executables['/usr/bin/make']
        self.assertEqual(by_name(ubuntu)['build-tools'].fix, ['sudo apt install build-essential'])

    def test_dtc_version_and_distro_fix(self):
        host = ready_native()
        host.executables['/usr/bin/dtc'] = (0, 'Version: DTC 1.7.0\n')
        item = by_name(host)['dtc']
        self.assertEqual(item.status, 'WARN')
        self.assertIn('--branch v1.7.2', item.fix[0])
        self.assertEqual(by_name(ready_native(os_ids=('arch',)))['dtc'].status, 'PASS')
        arch = ready_native(os_ids=('arch',))
        del arch.executables['/usr/bin/dtc']
        self.assertIn('sudo pacman -S --needed dtc', by_name(arch)['dtc'].fix[0])

    def test_native_quartus_off_path_message(self):
        host = ready_native(env={'PATH': '/usr/bin'}, files={'~/intelFPGA_lite/25.1/quartus/bin/quartus_sh'})
        self.assertIn('native install at ~/intelFPGA_lite/25.1/quartus is not on PATH', by_name(host)['quartus'].detail)

    def test_git_lfs_fix_follows_distribution(self):
        host = ready_native(os_ids=('arch',))
        del host.executables['/usr/bin/git-lfs']
        self.assertTrue(by_name(host)['git-lfs'].fix[0].startswith('sudo pacman -S --needed git-lfs'))

    def test_wrong_quartus_release_fails(self):
        host = ready_native()
        host.executables['/opt/quartus/bin/quartus_sh'] = (0, 'Version 23.1std.1 Build 993\n')
        self.assertEqual(by_name(host)['quartus'].status, 'FAIL')


class CliTests(unittest.TestCase):
    def run_main(self, argv, host):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            rc = host_check.main(argv, host)
        return rc, out.getvalue()

    def test_check_exit_status_follows_failures_only(self):
        rc, text = self.run_main(['check'], ready_native())
        self.assertEqual((rc, text.strip().splitlines()[-1]), (0, 'READY'))
        host = ready_native(env={'PATH': '/usr/bin:/opt/quartus/bin'}, python=(3, 12), pillow=None)
        rc, text = self.run_main(['check'], host)  # WARN items only
        self.assertEqual((rc, text.count('WARN ')), (0, 4))
        rc, text = self.run_main(['check'], ready_native(cocotb=None))
        self.assertEqual((rc, text.strip().splitlines()[-1]), (1, 'NOT READY: cocotb'))

    def test_check_json(self):
        import json
        rc, text = self.run_main(['check', '--json'], ready_native())
        self.assertEqual(rc, 0)
        self.assertEqual([item['name'] for item in json.loads(text)],
                         ['host', 'python', 'python-zstd', 'git-lfs', 'build-tools', 'cocotb', 'level0-python',
                          'pillow', 'verilator', 'quartus', 'quartus-bin', 'quartus-rootdir', 'riscv-gcc', 'dtc',
                          'software-tools'])


class ShimTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = Path(self.tmp.name, 'bin64')
        self.source.mkdir()
        for name in ('quartus_sh.exe', 'quartus_sta.exe', 'other.exe'):
            (self.source / name).write_text('')
        self.target = Path(self.tmp.name, 'shims')

    def test_dry_run_writes_nothing(self):
        written = host_check.write_shims(self.source, self.target, dry_run=True)
        self.assertEqual([Path(p).name for p in written], ['quartus_sh', 'quartus_sta'])
        self.assertFalse(self.target.exists())

    def test_writes_executable_forwarders_and_rewrites_own_shims(self):
        host_check.write_shims(self.source, self.target, dry_run=False)
        shim = self.target / 'quartus_sta'
        self.assertTrue(shim.stat().st_mode & 0o111)
        self.assertIn(f'exec "{self.source}/quartus_sta.exe" "$@"', shim.read_text())
        host_check.write_shims(self.source, self.target, dry_run=False)  # idempotent

    def test_refuses_foreign_file(self):
        self.target.mkdir()
        (self.target / 'quartus_sh').write_text('#!/bin/sh\nexec real\n')
        with self.assertRaisesRegex(ValueError, 'refusing'):
            host_check.write_shims(self.source, self.target, dry_run=False)
        self.assertFalse((self.target / 'quartus_sta').exists())

    def test_refuses_dangling_symlink_without_writing(self):
        self.target.mkdir()
        outside = Path(self.tmp.name, 'outside')
        (self.target / 'quartus_sta').symlink_to(outside)
        with self.assertRaisesRegex(ValueError, 'symlink'):
            host_check.write_shims(self.source, self.target, dry_run=False)
        self.assertFalse(outside.exists())
        self.assertFalse((self.target / 'quartus_sh').exists())

    def test_relative_source_shim_runs_from_any_directory(self):
        script = self.source / 'quartus_sh.exe'
        script.write_text('#!/bin/sh\nprintf "%s|" "$@"\n')
        script.chmod(0o755)
        cwd = os.getcwd()
        os.chdir(self.tmp.name)
        try:
            host_check.write_shims(Path('bin64'), self.target, dry_run=False)
        finally:
            os.chdir(cwd)
        elsewhere = Path(self.tmp.name, 'elsewhere')
        elsewhere.mkdir()
        done = subprocess.run([str(self.target / 'quartus_sh'), '--flow', 'compile', 'a b'],
                              cwd=elsewhere, capture_output=True, text=True, timeout=30)
        self.assertEqual((done.returncode, done.stdout), (0, '--flow|compile|a b|'))

    def test_empty_source_rejected(self):
        with self.assertRaisesRegex(ValueError, 'no quartus_'):
            host_check.write_shims(self.target, self.target, dry_run=True)


if __name__ == '__main__':
    unittest.main()
