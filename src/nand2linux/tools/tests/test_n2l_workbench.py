"""HOST-only fixtures; fake SDK is never represented as a working C compiler."""
import base64
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from src.nand2linux.tools import n2l_workbench as w


def elf(arch='rv32i2p1_m2p0_a2p1_zicsr2p0_zifencei2p0'):
    attrs = b'\x04\x10\x05'+arch.encode()+b'\0\x06\0'
    sub = b'\x01'+struct.pack('<I', 5+len(attrs))+attrs
    section = b'A'+struct.pack('<I', 10+len(sub))+b'riscv\0'+sub
    data = bytearray(240+len(section))
    struct.pack_into('<16sHHIIIIIHHHHHH', data, 0,
                     b'\x7fELF\x01\x01\x01'+b'\0'*9, 2, 243, 1,
                     0x10080, 52, 160, 0, 52, 32, 2, 40, 2, 0)
    struct.pack_into('<8I', data, 52, 1, 128, 0x10080, 0x10080, 4, 4, 5, 1)
    struct.pack_into('<8I', data, 84, 0x6474e551, 0, 0, 0, 0, 0, 6, 16)
    data[128:132] = b'\x13\0\0\0'
    struct.pack_into('<10I', data, 200, 0, 0x70000003, 0, 0, 240, len(section), 0, 0, 1, 0)
    data[240:] = section
    return bytes(data)


class HostTests(unittest.TestCase):
    def setUp(self):
        w.WORKDIR.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='test103-', dir=w.WORKDIR)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root/'hello source;$(never).c'
        self.source.write_text('#include <stdio.h>\nint main(void) { return printf("hello"); }\n')
        self.sdkroot = self.root/'sdk'
        self.sdkroot.mkdir()
        roles = {key: 'bin/'+key for key in ('compiler', 'linker', 'assembler', 'cc1')}
        roles.update({key: 'sysroot/'+key for key in ('stdio', 'libc', 'crt1', 'crti', 'crtn')})
        roles.update({key: 'runtime/'+key for key in ('libgcc', 'crtbegin', 'crtend')})
        for name in roles.values():
            p = self.sdkroot/name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(b'fixture')
            p.chmod(0o755)
        script = (f'#!{sys.executable}\nimport base64, json, os, pathlib, sys\n'
                  f'pathlib.Path(sys.argv[-1]).write_bytes(base64.b64decode({base64.b64encode(elf())!r}))\n'
                  'pathlib.Path("observed.json").write_text(json.dumps({"argv":sys.argv,"env":dict(os.environ)}))\n'
                  'print("fixture diagnostics")\n')
        (self.sdkroot/'bin/compiler').write_text(script)
        self.manifest = self.root/'sdk.json'
        self.data = {'schema': 1, 'target': 'riscv32-linux-musl', 'abi': 'ilp32',
                     'isa': 'rv32ima_zicsr_zifencei', 'compiler_kind': 'gcc',
                     'root': str(self.sdkroot), 'sysroot': 'sysroot',
                     'provenance': {'fixture': 'NOT a compiler'}, 'roles': roles}
        self.repin()

    def repin(self):
        self.data['files'] = {p.relative_to(self.sdkroot).as_posix(): w.digest(p.read_bytes())
                              for p in self.sdkroot.rglob('*') if p.is_file()}
        self.manifest.write_text(json.dumps(self.data))

    def plan(self, name='job'):
        return w.plan_build(self.source, self.manifest, self.root/name)

    def schema2(self):
        self.data.update(schema=2, target='riscv32-buildroot-linux-musl', symlinks={})
        for name, target in {'usr': '.', 'bin/gcc': 'compiler',
                             'sysroot/lib32': '.', 'sysroot/unused': 'absent'}.items():
            (self.sdkroot/name).symlink_to(target)
            self.data['symlinks'][name] = target
        self.data['roles']['compiler'] = 'bin/gcc'
        self.data['roles']['crti'] = 'runtime/crti'
        (self.sdkroot/'runtime/crti').write_bytes(b'pinned GCC startup copy')
        self.data['files']['runtime/crti'] = w.digest(b'pinned GCC startup copy')
        self.manifest.write_text(json.dumps(self.data))

    def test_schema2_build_preserves_internal_aliases(self):
        self.schema2()
        sdk = w.verify_sdk(self.manifest)
        self.assertEqual(sdk.roles['compiler'], self.sdkroot/'bin/gcc')
        result = w.build(self.plan())  # Python compiler fixture, never real target C
        self.assertEqual(result['status'], 'validated')
        self.assertTrue((self.sdkroot/'usr').is_symlink())

    def test_schema2_link_inventory_rejects_mutation_and_extra(self):
        self.schema2()
        link = self.sdkroot/'bin/gcc'
        link.unlink(); link.symlink_to('linker')
        with self.assertRaisesRegex(w.WorkbenchError, 'link inventory'): w.verify_sdk(self.manifest)
        link.unlink(); link.symlink_to('compiler')
        (self.sdkroot/'extra-link').symlink_to('bin/compiler')
        with self.assertRaisesRegex(w.WorkbenchError, 'link inventory'): w.verify_sdk(self.manifest)

    def test_schema2_rejects_escape_loop_and_unpinned_role(self):
        self.schema2()
        link = self.sdkroot/'sysroot/unused'
        for target in ('../../hello.c', str(self.source), 'unused'):
            link.unlink(); link.symlink_to(target)
            self.data['symlinks']['sysroot/unused'] = target
            self.manifest.write_text(json.dumps(self.data))
            with self.subTest(target=target), self.assertRaises(w.WorkbenchError):
                w.verify_sdk(self.manifest)
        link.unlink(); link.symlink_to('absent')
        self.data['symlinks']['sysroot/unused'] = 'absent'
        self.data['roles']['libc'] = 'sysroot/unused'
        self.manifest.write_text(json.dumps(self.data))
        with self.assertRaisesRegex(w.WorkbenchError, 'pinned file'): w.verify_sdk(self.manifest)

    def test_schema2_requires_link_inventory_and_strict_schema(self):
        self.schema2()
        del self.data['symlinks']
        self.manifest.write_text(json.dumps(self.data))
        with self.assertRaises(w.WorkbenchError): w.verify_sdk(self.manifest)
        self.data['schema'] = True
        self.manifest.write_text(json.dumps(self.data))
        with self.assertRaises(w.WorkbenchError): w.verify_sdk(self.manifest)

    def test_browser_pages_and_specials(self):
        directory = self.root/'files'; directory.mkdir()
        (directory/'b').write_bytes(bytes(range(256)))
        (directory/'a\x1b').write_bytes(b'')
        (directory/'link').symlink_to(directory/'b')
        os.mkfifo(directory/'pipe')
        entries, total = w.browse(directory, limit=2)
        self.assertEqual(total, 4)
        self.assertEqual([e.display for e in entries], ['a\\x1b', 'b'])
        entries, _ = w.browse(directory, offset=2)
        self.assertEqual([e.kind for e in entries], ['symlink', 'special'])
        with self.assertRaises(w.WorkbenchError): w.regular_bytes(directory/'pipe', 4096)
        with self.assertRaises(OSError): w.regular_bytes(directory/'link', 4096)

    def test_browser_limits(self):
        with self.assertRaises(w.WorkbenchError): w.browse(self.root, offset=-1)
        with self.assertRaises(w.WorkbenchError): w.browse(self.root, limit=201)
        with self.assertRaises(w.WorkbenchError): w.regular_bytes(self.source, 1)

    def test_browser_selection_navigation_and_invalidation(self):
        model = w.HostBrowser(self.root)
        self.assertEqual(model.select(self.source.name), self.source)
        self.assertEqual(model.selected_sha256, w.digest(self.source.read_bytes()))
        model.enter('sdk'); self.assertEqual(model.directory, self.sdkroot)
        with self.assertRaisesRegex(w.WorkbenchError, 'drop-box root'):
            model.select('nested.c')
        model.parent(); self.assertEqual(model.directory, self.root)
        with self.assertRaises(w.WorkbenchError): model.select('../hello.c')
        self.assertIsNone(model.selected)
        with self.assertRaises(w.WorkbenchError): model.enter(self.source.name)
        self.assertGreater(model.page()[1], 0)

    def test_browser_directory_swap_never_follows_outside_link(self):
        directory = self.root / 'inside'
        directory.mkdir()
        outside_temp = tempfile.TemporaryDirectory(prefix='outside-', dir=self.root.parent)
        self.addCleanup(outside_temp.cleanup)
        outside = Path(outside_temp.name)
        (outside / 'secret').write_bytes(b'secret')
        model = w.HostBrowser(self.root)
        model.enter('inside')
        directory.rename(self.root / 'moved')
        directory.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(OSError):
            model.page()
        with self.assertRaises(OSError):
            model.select_data('secret')

    def test_sdk_inventory_hash_and_roles(self):
        self.assertEqual(w.verify_sdk(self.manifest).root, self.sdkroot)
        (self.sdkroot/'sysroot/libc').write_bytes(b'changed')
        with self.assertRaisesRegex(w.WorkbenchError, 'hash mismatch'): w.verify_sdk(self.manifest)
        self.repin()
        (self.sdkroot/'extra').write_text('unlisted')
        with self.assertRaisesRegex(w.WorkbenchError, 'inventory'): w.verify_sdk(self.manifest)
        self.repin()
        del self.data['roles']['stdio']; self.manifest.write_text(json.dumps(self.data))
        with self.assertRaisesRegex(w.WorkbenchError, 'incomplete'): w.verify_sdk(self.manifest)

    def test_sdk_rejects_escape_symlink_profile_and_bad_json(self):
        for key, value in [('abi', 'lp64'), ('target', 'riscv64-unknown-elf'), ('sysroot', '../elsewhere')]:
            original = self.data[key]; self.data[key] = value
            self.manifest.write_text(json.dumps(self.data))
            with self.subTest(key=key), self.assertRaises(w.WorkbenchError): w.verify_sdk(self.manifest)
            self.data[key] = original
        self.repin()
        (self.sdkroot/'link').symlink_to(self.source)
        with self.assertRaisesRegex(w.WorkbenchError, 'symlink'): w.verify_sdk(self.manifest)
        self.manifest.write_text('{')
        with self.assertRaises(w.WorkbenchError): w.verify_sdk(self.manifest)

    def test_plan_inert_and_paths_literal(self):
        before = self.source.read_bytes()
        plan = self.plan('job ; literal')
        self.assertFalse(plan.output.exists())
        self.assertIn(str(plan.output/'hello.c'), plan.argv)
        self.assertEqual(plan.source_sha256, w.digest(before))
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(plan.summary()['operation'], 'host-build-only')
        with self.assertRaises(w.WorkbenchError): w.plan_build(self.source, self.manifest, '/tmp/not-allowed')
        (self.root/'alias').symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(w.WorkbenchError): w.plan_build(self.source, self.manifest, self.root/'alias/job')

    def test_build_fixture_success_and_environment(self):
        plan = self.plan(); original = self.source.read_bytes()
        with patch.dict(os.environ, {'CPATH': '/poison', 'LIBRARY_PATH': '/poison', 'GCC_EXEC_PREFIX': '/poison'}):
            result = w.build(plan)
        self.assertEqual(result['sha256'], w.digest(elf()))
        self.assertEqual(result['status'], 'validated')
        self.assertEqual(self.source.read_bytes(), original)
        observed = json.loads((plan.output/'observed.json').read_text())
        self.assertNotIn('CPATH', observed['env'])
        self.assertNotIn('LIBRARY_PATH', observed['env'])
        self.assertNotIn('GCC_EXEC_PREFIX', observed['env'])
        self.assertEqual(observed['argv'][1:], list(plan.argv[1:]))
        self.assertIn('-Wl,--no-relax,--build-id=none,-z,noexecstack,--strip-debug', observed['argv'])
        self.assertTrue((plan.output/'diagnostics.log').read_text().startswith('fixture'))
        with self.assertRaises(FileExistsError): w.build(plan)

    def test_fixed_debug_only_linker_profile_is_visible_in_plan(self):
        plan = self.plan()
        linker = [arg for arg in plan.summary()['argv'] if arg.startswith('-Wl,')]
        self.assertEqual(linker, ['-Wl,--no-relax,--build-id=none,-z,noexecstack,--strip-debug'])
        self.assertNotIn('-s', plan.argv)
        self.assertNotIn('--strip-all', ','.join(plan.argv))
        self.assertFalse(plan.output.exists())

    def test_stale_source_and_sdk_never_launch(self):
        plan = self.plan()
        self.source.write_text('changed')
        with self.assertRaisesRegex(w.WorkbenchError, 'source changed'): w.build(plan)
        self.assertFalse(plan.output.exists())
        plan = self.plan()
        self.data['provenance']['new'] = 'changed'; self.repin()
        with self.assertRaisesRegex(w.WorkbenchError, 'manifest changed'): w.build(plan)
        self.assertFalse(plan.output.exists())

    def test_compile_failure_and_invalid_output_no_success(self):
        for index, script in enumerate(('raise SystemExit(17)', 'print("no artifact")',
                                        'import pathlib,sys; pathlib.Path(sys.argv[-1]).write_bytes(b"invalid")')):
            compiler = self.sdkroot/'bin/compiler'
            compiler.write_text(f'#!{sys.executable}\n{script}\n'); self.repin()
            plan = self.plan(f'failure{index}')
            with self.assertRaises((w.WorkbenchError, OSError)): w.build(plan)
            self.assertEqual(json.loads((plan.output/'result.json').read_text())['status'], 'failed')

    def test_cancel_before_launch(self):
        cancel = threading.Event(); cancel.set(); plan = self.plan()
        with self.assertRaisesRegex(w.WorkbenchError, 'cancelled'): w.build(plan, cancel=cancel)
        self.assertFalse((plan.output/'observed.json').exists())

    def test_subprocess_timeout_output_limit_and_cancellation(self):
        for index, (script, seconds, limit, cancellation) in enumerate((
                ('import time; time.sleep(5)', .08, 65536, False),
                ('print("x"*10000)', 2, 128, False),
                ('import time; time.sleep(5)', 2, 65536, True))):
            out = self.root/f'process{index}'; out.mkdir()
            cancel = threading.Event()
            timer = threading.Timer(.08, cancel.set) if cancellation else None
            if timer: timer.start()
            try:
                with self.assertRaises(w.WorkbenchError):
                    w.run_compiler([sys.executable, '-c', script], out, {'PATH': '/usr/bin:/bin'},
                                   cancel, timeout=seconds, log_limit=limit)
            finally:
                if timer: timer.join()
            self.assertLessEqual((out/'diagnostics.log').stat().st_size, limit)

    def test_source_changed_while_compiling_is_failed(self):
        compiler = self.sdkroot/'bin/compiler'
        compiler.write_text(compiler.read_text()+f'pathlib.Path({str(self.source)!r}).write_text("changed")\n')
        self.repin(); plan = self.plan()
        with self.assertRaisesRegex(w.WorkbenchError, 'stale'): w.build(plan)
        self.assertEqual(json.loads((plan.output/'result.json').read_text())['status'], 'failed')


class CompilerDeadlineTests(unittest.TestCase):
    """Deterministic EOF/exit boundaries; no compiler or process is launched."""
    def check_boundary(self, stage, finish, *, cancelled=False, returncode=0):
        import signal
        from types import SimpleNamespace
        clock, active, waits = [0.0], [True], []
        cancel = threading.Event()
        reader, writer = os.pipe()
        os.close(writer)
        stdout = os.fdopen(reader, 'rb')
        self.addCleanup(stdout.close)

        def advance(where):
            if stage == where:
                clock[0] = finish
                if cancelled:
                    cancel.set()

        class Process:
            pid = 99999999
            def poll(self):
                advance('poll')
                return self.returncode
            def wait(self, timeout):
                waits.append(timeout)
                advance('wait')
                return self.returncode

        proc = Process()
        proc.stdout, proc.returncode = stdout, returncode

        class Selector:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def register(self, *args): pass
            def unregister(self, *args): active[0] = False
            def get_map(self): return {1: True} if active[0] else {}
            def select(self, timeout):
                advance('select')
                return [(SimpleNamespace(fd=reader, fileobj=stdout), 1)]

        real_read = os.read
        def read(fd, size):
            result = real_read(fd, size)
            advance('read')
            return result

        w.WORKDIR.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=w.WORKDIR, prefix='deadline103-') as directory, \
             patch.object(w.subprocess, 'Popen', return_value=proc), \
             patch.object(w.selectors, 'DefaultSelector', Selector), \
             patch.object(w.time, 'monotonic', lambda: clock[0]), \
             patch.object(w.os, 'read', side_effect=read), patch.object(w.os, 'killpg') as kill:
            error = None
            if returncode:
                error = f'compiler exited {returncode}'
            elif cancelled:
                error = 'cancelled'
            elif finish >= 30:
                error = 'timed out'
            if error:
                with self.assertRaisesRegex(w.WorkbenchError, error):
                    w.run_compiler(['FAKE'], Path(directory), {}, cancel)
            else:
                w.run_compiler(['FAKE'], Path(directory), {}, cancel)
            kill.assert_called_once_with(proc.pid, signal.SIGKILL)
            self.assertEqual(waits, [2])
            self.assertTrue(stdout.closed)
            self.assertEqual((Path(directory)/'diagnostics.log').read_bytes(), b'')

    def test_before_equal_after_final_eof_poll_and_cleanup(self):
        for stage in ('select', 'read', 'poll', 'wait'):
            for finish in (29.999, 30.0, 30.001):
                with self.subTest(stage=stage, finish=finish):
                    self.check_boundary(stage, finish)

    def test_final_cancellation_never_returns_success(self):
        for stage in ('select', 'read', 'poll', 'wait'):
            with self.subTest(stage=stage):
                self.check_boundary(stage, 29.999, cancelled=True)

    def test_nonzero_exit_retains_status_and_cleanup(self):
        for finish in (29.999, 30.0, 30.001):
            with self.subTest(finish=finish):
                self.check_boundary('poll', finish, returncode=17)


class ELFTests(unittest.TestCase):
    def test_implied_m_a_subset_attributes(self):
        arch = 'rv32i2p1_m2p0_a2p1_zicsr2p0_zifencei2p0_zmmul1p0_zaamo1p0_zalrsc1p0'
        w.validate_elf(elf(arch))
        for bad in (arch.replace('_m2p0', ''), arch.replace('_a2p1', ''),
                    arch.replace('zmmul1p0', 'zmmul2p0'), arch+'_zacas1p0',
                    arch+'_c2p0', arch+'_zalrsc1p0'):
            with self.subTest(arch=bad), self.assertRaises(w.WorkbenchError):
                w.validate_elf(elf(bad))

    def test_valid_profile(self):
        result = w.validate_elf(elf())
        self.assertEqual(result['entry'], 0x10080)
        self.assertEqual(result['memory_bytes'], 4)

    def test_wrong_headers_and_segments(self):
        mutations = [(4, b'\x02'), (5, b'\x02'), (18, struct.pack('<H', 62)),
                     (36, struct.pack('<I', 1)), (24, struct.pack('<I', 0x10084)),
                     (52, struct.pack('<I', 3)), (52+24, struct.pack('<I', 7)),
                     (84+24, struct.pack('<I', 7)), (52+20, struct.pack('<I', 2)),
                     (52+20, struct.pack('<I', w.MEMORY_LIMIT+1)),
                     (52+28, struct.pack('<I', 3)), (32, struct.pack('<I', 2**32-1))]
        for offset, patch_bytes in mutations:
            data = bytearray(elf()); data[offset:offset+len(patch_bytes)] = patch_bytes
            with self.subTest(offset=offset, data=patch_bytes), self.assertRaises(w.WorkbenchError):
                w.validate_elf(data)

    def test_unsupported_isa_truncation_and_size(self):
        for arch in ('rv64i2p1_m2p0_a2p1', 'rv32i2p1_m2p0_a2p1_c2p0',
                     'rv32i2p1_m2p0_a2p1_f2p2_d2p2', 'rv32i2p1_m2p0_a2p1_v1p0'):
            with self.subTest(arch=arch), self.assertRaises(w.WorkbenchError): w.validate_elf(elf(arch))
        for data in (b'', elf()[:-1], elf()+b'\0'*w.ELF_LIMIT):
            with self.assertRaises(w.WorkbenchError): w.validate_elf(data)

    def test_linux_page_congruence_required_even_without_segment_alignment(self):
        for alignment in (0, 1):
            data = bytearray(elf())
            struct.pack_into('<I', data, 24, 0x10000)
            struct.pack_into('<I', data, 52+8, 0x10000)
            struct.pack_into('<I', data, 52+28, alignment)
            with self.subTest(alignment=alignment), self.assertRaises(w.WorkbenchError):
                w.validate_elf(data)

    def test_entry_requires_four_byte_instruction_alignment(self):
        for low in (1, 2, 3):
            data = bytearray(elf())
            struct.pack_into('<I', data, 24, 0x10080+low)
            with self.subTest(low=low), self.assertRaises(w.WorkbenchError):
                w.validate_elf(data)


if __name__ == '__main__':
    unittest.main()
