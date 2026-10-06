"""Quartus detectors and runners with fake tools: no Quartus, no USB, no board."""
import json
import os
import stat
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from src.nand2linux.tools import n2l_console_quartus as q
from src.nand2linux.tools import n2l_console_pipeline as p
from src.nand2linux.tools import n2l_workbench as host

host.WORKDIR.mkdir(exist_ok=True)
CHAIN = '1) USB-Blaster [USB-0]\n  020F70DD   EP3C120/EP4CE115\n'


def fake_tool(directory, name, script):
    path = Path(directory) / (name + '.exe')
    path.write_text('#!/bin/sh\n' + script)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def step():
    s = SimpleNamespace(log=[], cancel=threading.Event(), fraction=None)
    s.note = s.log.append
    return s


class ParserTests(unittest.TestCase):
    def test_chain_and_windows_paths(self):
        chains = q.parse_chain(CHAIN)
        self.assertEqual(chains[0]['cable'], 'USB-Blaster [USB-0]')
        self.assertEqual(chains[0]['chain'], [{'idcode': '020F70DD', 'name': 'EP3C120/EP4CE115'}])
        for bad in ('', 'No JTAG hardware available\n', '1) USB-Blaster [USB-0]\n'):
            with self.assertRaises(ValueError):
                q.parse_chain(bad)
        self.assertEqual(q.windows_path('/mnt/c/altera_lite/x.sof'), 'C:\\altera_lite\\x.sof')
        self.assertEqual(q.windows_path('/home/u/a.sof', 'Ubuntu'), '\\\\wsl.localhost\\Ubuntu\\home\\u\\a.sof')
        with self.assertRaises(ValueError):
            q.windows_path('/home/u/a.sof', 'bad distro')


class FakeToolTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=host.WORKDIR); self.addCleanup(self.temp.cleanup)
        self.bin = Path(self.temp.name) / 'bin'; self.bin.mkdir()
        fake_tool(self.bin, 'jtagconfig', "printf '1) USB-Blaster [USB-0]\\n  020F70DD   EP3C120/EP4CE115\\n'\n")
        fake_tool(self.bin, 'quartus_sh', 'echo "Info: Running Quartus Prime Shell"\nmkdir -p output_files\necho bits > output_files/$3.sof\necho "Info: Quartus Prime Full Compilation was successful. 0 errors, 3 warnings"\n')
        fake_tool(self.bin, 'quartus_pgm', 'echo "Info: Running Quartus Prime Programmer"\necho "$@"\necho "Info (209011): Successfully performed operation(s)"\n')

    def test_missing_tools_are_named(self):
        with self.assertRaisesRegex(ValueError, 'quartus_pgm'):
            os.remove(self.bin / 'quartus_pgm.exe'); q.tools(self.bin)

    def test_detect_parses_the_fake_cable(self):
        found = q.detect_fpga(self.bin)
        self.assertEqual((found['cable'], found['idcode'], found['cables']), ('USB-Blaster [USB-0]', '020F70DD', 1))
        fake_tool(self.bin, 'jtagconfig', 'echo "No JTAG hardware available"\nexit 1\n')
        with self.assertRaisesRegex(ValueError, 'No JTAG hardware'):
            q.detect_fpga(self.bin)

    def test_ambiguous_detection_is_refused(self):
        for text, reason in (
                ('1) USB-Blaster [1-1]\n  020F70DD   EP4CE115\n2) USB-Blaster [1-2]\n  031050DD   10M50DA\n',
                 r'2 cables \(USB-Blaster \[1-1\], USB-Blaster \[1-2\]\)'),
                ('1) USB-Blaster [1-1]\n  020F70DD   EP4CE115\n2) USB-Blaster [1-1]\n  020F70DD   EP4CE115\n',
                 r'2 cables \(USB-Blaster \[1-1\], USB-Blaster \[1-1\]\)'),       # duplicate adapter names
                ('1) USB-Blaster [1-1]\n  020F70DD   EP4CE115\n  031050DD   10M50DA\n',
                 r'2 devices on USB-Blaster \[1-1\]')):                             # a multi-device chain
            fake_tool(self.bin, 'jtagconfig', "printf '" + text.replace('\n', '\\n') + "'\n")
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, 'ambiguous JTAG target: ' + reason):
                q.detect_fpga(self.bin)

    def test_program_reverifies_the_current_target_before_the_programmer(self):
        marker = Path(self.temp.name) / 'programmed'
        fake_tool(self.bin, 'quartus_pgm', f'touch {marker}\necho "Info (209011): Successfully performed operation(s)"\n')
        sof = Path(self.temp.name) / 'n2l_de2_115.sof'; sof.write_bytes(b'sof')
        confirmed = dict(sof=sof, cable='USB-Blaster [USB-0]', board='de2_115', idcode='020F70DD', quartus_bin=self.bin)
        for name, chain, reason in (
                ('detection now fails', None, 'No JTAG hardware'),
                ('board swapped', '1) USB-Blaster [USB-0]\n  031050DD   10M50DA\n', 'JTAG device changed: confirmed 020F70DD, now 031050DD'),
                ('cable replugged', '1) USB-Blaster [USB-1]\n  020F70DD   EP4CE115\n', "JTAG cable changed"),
                ('second board added', '1) USB-Blaster [USB-0]\n  020F70DD   EP4CE115\n2) USB-Blaster [USB-1]\n  020F70DD   EP4CE115\n',
                 'ambiguous JTAG target')):
            fake_tool(self.bin, 'jtagconfig', 'echo "No JTAG hardware available"\nexit 1\n' if chain is None
                      else "printf '" + chain.replace('\n', '\\n') + "'\n")
            with self.subTest(name), self.assertRaisesRegex(ValueError, reason):
                q.program(step(), output=Path(self.temp.name) / name.replace(' ', '-'), **confirmed)
            self.assertFalse(marker.exists(), name)
        with self.assertRaisesRegex(ValueError, 'JTAG position 2'):
            fake_tool(self.bin, 'jtagconfig', f"printf '{CHAIN}'\n".replace('\n\'', "\\n'"))
            q.program(step(), output=Path(self.temp.name) / 'position', position=2, **confirmed)
        self.assertFalse(marker.exists())
        self.assertEqual(q.program(step(), output=Path(self.temp.name) / 'current', **confirmed)['status'], 'ok')
        self.assertTrue(marker.exists())

    def test_program_argv_success_line_and_failure(self):
        sof = Path(self.temp.name) / 'n2l_de2_115.sof'; sof.write_bytes(b'sof')
        with self.assertRaisesRegex(ValueError, 'n2l_de2_115.sof required'):
            other = Path(self.temp.name) / 'design.sof'; other.write_bytes(b'x')
            q.program(step(), sof=other, cable='c', board='de2_115', idcode='020F70DD', quartus_bin=self.bin, output=Path(self.temp.name) / 'run0')
        out = Path(self.temp.name) / 'run1'
        s = step()
        result = q.program(s, sof=sof, cable='USB-Blaster [USB-0]', board='de2_115', idcode='020F70DD', quartus_bin=self.bin, distro='Ubuntu', output=out)
        self.assertEqual((result['status'], result['sof_sha256']), ('ok', q.sha256(sof)))
        self.assertTrue(any('-c USB-Blaster [USB-0] -m jtag -o p;\\\\wsl.localhost\\Ubuntu' in line and '@1' in line for line in s.log))
        self.assertTrue((out / 'program.log').is_file() and json.loads((out / 'result.json').read_text())['status'] == 'ok')
        fake_tool(self.bin, 'quartus_pgm', 'echo "Error (213019): Can not access JTAG chain"\nexit 3\n')
        with self.assertRaisesRegex(RuntimeError, 'exited 3'):
            q.program(step(), sof=sof, cable='USB-Blaster [USB-0]', board='de2_115', idcode='020F70DD', quartus_bin=self.bin, output=Path(self.temp.name) / 'run2')
        with self.assertRaisesRegex(ValueError, 'detect the cable'):
            q.program(step(), sof=sof, cable='', board='de2_115', idcode='020F70DD', quartus_bin=self.bin, output=Path(self.temp.name) / 'run3')

    def test_native_linux_tools_take_the_linux_sof_path(self):
        """Without `.exe` files the runners use the native binaries and pass the Linux path."""
        native = Path(self.temp.name) / 'native'; native.mkdir()
        for name in ('jtagconfig', 'quartus_sh', 'quartus_pgm'):
            script = (f"printf '{CHAIN}'\n".replace('\n\'', "\\n'") if name == 'jtagconfig'
                      else 'echo "Info (209011): Successfully performed operation(s)"\n')
            path = fake_tool(native, name, script)
            path.rename(native / name)
        self.assertEqual({k: v.name for k, v in q.tools(native).items()},
                         {'jtagconfig': 'jtagconfig', 'quartus_sh': 'quartus_sh', 'quartus_pgm': 'quartus_pgm'})
        self.assertEqual(q.tools(self.bin)['quartus_pgm'].name, 'quartus_pgm.exe')
        sof = Path(self.temp.name) / q.sof_name('de2_115'); sof.write_bytes(b'sof')
        s = step()
        result = q.program(s, sof=sof, cable='USB-Blaster [USB-0]', board='de2_115', idcode='020F70DD', quartus_bin=native, output=Path(self.temp.name) / 'nrun')
        self.assertEqual(result['status'], 'ok')
        self.assertTrue(any(f'-o p;{sof.resolve()}@1' in line for line in s.log))

    def test_run_deadline_kills_a_silent_tool(self):
        fake_tool(self.bin, 'quartus_pgm', 'sleep 30\n')
        sof = Path(self.temp.name) / 'n2l_de2_115.sof'; sof.write_bytes(b'sof')
        with self.assertRaisesRegex(RuntimeError, 'timeout'):
            q.program(step(), sof=sof, cable='USB-Blaster [USB-0]', board='de2_115', idcode='020F70DD', quartus_bin=self.bin, output=Path(self.temp.name) / 'run4', timeout=0.5)

    def test_worktree_console_offers_its_own_newer_sof_and_checks_its_own_sources(self):
        main = Path(self.temp.name) / 'main'
        gitdir = main / '.git/worktrees/wt'; gitdir.mkdir(parents=True)
        (gitdir / 'commondir').write_text('../..\n')
        tree = main / 'worktrees/wt'; (tree / 'src/x').mkdir(parents=True)
        (tree / '.git').write_text(f'gitdir: {gitdir}\n')
        self.assertEqual(q.repository_root(tree), main)
        (tree / 'src/x/a.sv').write_text('module a; endmodule // worktree\n')
        old = main / 'workdir/run/project/output_files'; old.mkdir(parents=True)
        (old / 'n2l_de2_115.sof').write_bytes(b'main bits')
        os.utime(old / 'n2l_de2_115.sof', (1, 1))
        project = tree / 'workdir/run/project'; (project / 'output_files').mkdir(parents=True)
        sof = project / 'output_files/n2l_de2_115.sof'; sof.write_bytes(b'worktree bits')
        (project / 'inputs.json').write_text(json.dumps({'files': {'src/x/a.sv': q.sha256(tree / 'src/x/a.sv')}}))
        status = q.sof_status(tree)
        self.assertEqual(Path(status['path']), sof)                    # the worktree's newer SOF, not main's
        self.assertIs(status['stale'], False)                          # compared with the worktree's sources
        (tree / 'src/x/a.sv').write_text('module a; endmodule // edited\n')
        self.assertIs(q.sof_status(tree)['stale'], True)

    def test_sof_status_reads_the_snapshot_and_flags_changed_sources(self):
        root = Path(self.temp.name) / 'root'
        (root / '.git').mkdir(parents=True)
        src = root / 'src/x'; src.mkdir(parents=True); (src / 'a.sv').write_text('module a; endmodule\n')
        project = root / 'workdir/run/project'; (project / 'output_files').mkdir(parents=True)
        other = root / 'workdir/doom/output_files'; other.mkdir(parents=True); (other / 'n2d_de2_115.sof').write_bytes(b'doom')
        self.assertIsNone(q.newest_sof(root))                          # another project's bitstream never qualifies
        sof = project / 'output_files/n2l_de2_115.sof'; sof.write_bytes(b'bits')
        self.assertEqual(q.newest_sof(root), sof)
        (project / 'inputs.json').write_text(json.dumps({'files': {'src/x/a.sv': q.sha256(src / 'a.sv'), 'audit.tcl': 'x'}}))
        status = q.sof_status(root)
        self.assertEqual((status['name'], status['stale'], status['changed']), ('n2l_de2_115.sof', False, []))
        (src / 'a.sv').write_text('module a; /* edited */ endmodule\n')
        status = q.sof_status(root)
        self.assertEqual((status['stale'], status['changed']), (True, ['src/x/a.sv']))
        (project / 'inputs.json').write_text('{}')
        self.assertIsNone(q.sof_status(root)['stale'])
        # The console's own run layout: <run>/stage/src/nand2linux/fpga/output_files/ with inputs.json at the stage root
        run = root / 'workdir/console/quartus/20260101-000000/stage'; out = run / 'src/nand2linux/fpga/output_files'; out.mkdir(parents=True)
        (out / 'n2l_de2_115.sof').write_bytes(b'fresh')
        # real manifest shape: the staging records its own rewritten QSF/QPF, audit script and ROM MIF under
        # the QSF directory; those are generated, never sources, and must not make the SOF stale
        (run / 'inputs.json').write_text(json.dumps({
            'profile': 'cached', 'project': 'n2l_de2_115', 'qsf': 'src/nand2linux/fpga/n2l_de2_115.qsf',
            'rom_images': {'u_rom': {'mif': 'n2l_boot_rom.mif', 'hex': 'n2l_boot_rom.hex'}},
            'vendor_libraries': {'altera_sld': {'staged': 'src/nand2linux/fpga/vendor/megafunctions/sld_hub.vhd'}},
            'files': {'src/x/a.sv': q.sha256(src / 'a.sv'), 'src/nand2linux/fpga/n2l_de2_115.qsf': 'rewritten',
                      'src/nand2linux/fpga/vendor/megafunctions/sld_hub.vhd': 'vendor-copy',
                      'src/nand2linux/fpga/n2l_de2_115.qpf': 'generated', 'src/nand2linux/fpga/audit.tcl': 'generated',
                      'src/nand2linux/fpga/n2l_boot_rom.mif': 'generated', 'boot/boot_loader.bin': 'x'}}))
        status = q.sof_status(root)
        self.assertEqual((status['name'], status['stale'], status['changed'], status['path']),
                         ('n2l_de2_115.sof', False, [], str(out / 'n2l_de2_115.sof')))
        self.assertIn('1 recorded', status['detail'])


class BootDirTests(unittest.TestCase):
    """A configured boot ROM directory against its checkout: named stale inputs, the stamped rebuild that
    never overwrites, the settings move, and Synthesize failing closed on a stale directory."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=host.WORKDIR); self.addCleanup(self.temp.cleanup)
        self.checkout = Path(self.temp.name) / 'checkout'
        self.header = self.checkout / 'src/nand2linux/sw/include/n2l/memory_map.h'; self.header.parent.mkdir(parents=True)
        self.header.write_text('#define N2L_BRIDGE_WINDOW 0x40000000\n')
        self.dts = self.checkout / 'src/nand2linux/sw/platform/nand2linux.dts'; self.dts.parent.mkdir(parents=True); self.dts.write_text('/dts-v1/;\n')
        self.old = self.checkout / 'workdir/console/boot/boot166-01'; self.old.mkdir(parents=True)
        (self.old / 'boot_loader.bin').write_bytes(b'rom')
        self.inputs = {'src/nand2linux/sw/include/n2l/memory_map.h': q.sha256(self.header), 'src/nand2linux/sw/platform/nand2linux.dts': q.sha256(self.dts)}
        (self.old / 'manifest.json').write_text(json.dumps({'protocol': 'N2L1', 'inputs': self.inputs, 'outputs': {}}))

    def test_boot_dir_status_names_the_changed_inputs_with_digests(self):
        blank = q.boot_dir_status('', self.checkout)
        self.assertEqual((blank['path'], blank['stale']), ('', []))
        fresh = q.boot_dir_status(self.old, self.checkout)
        self.assertEqual((fresh['name'], fresh['stale']), ('boot166-01', [])); self.assertIn('fresh (2 recorded)', fresh['detail'])
        recorded = self.inputs['src/nand2linux/sw/include/n2l/memory_map.h']
        self.header.write_text('#define N2L_BRIDGE_WINDOW 0x40010000\n')          # a different bridge window
        stale = q.boot_dir_status(str(self.old), self.checkout)
        self.assertEqual(stale['stale'], [{'name': 'src/nand2linux/sw/include/n2l/memory_map.h', 'recorded': recorded, 'current': q.sha256(self.header)}])
        self.assertTrue(stale['detail'].startswith(f'boot inputs stale: memory_map.h ({recorded[:12]} → {q.sha256(self.header)[:12]}) — boot166-01 was built'))
        self.assertEqual(q.stale_names(stale['stale']), 'memory_map.h')
        self.dts.unlink()                                                             # a missing input is stale too, never a crash
        both = q.boot_dir_status(self.old, self.checkout)['stale']
        self.assertEqual([c['name'].rsplit('/', 1)[1] for c in both], ['memory_map.h', 'nand2linux.dts']); self.assertIsNone(both[1]['current'])
        self.assertIn('nand2linux.dts (', both and q.boot_dir_status(self.old, self.checkout)['detail'])
        (self.old / 'manifest.json').write_text('{"protocol": "N2L1"}')
        self.assertIsNone(q.boot_dir_status(self.old, self.checkout)['stale'])
        (self.old / 'manifest.json').unlink()
        unknown = q.boot_dir_status(self.old, self.checkout)
        self.assertIsNone(unknown['stale']); self.assertIn('no boot_loader.bin/manifest.json', unknown['detail'])

    def test_stamped_sibling_never_names_an_existing_directory(self):
        first = q.stamped_boot_dir(self.old, self.checkout, stamp='20260923')
        self.assertEqual(first, self.old.parent / 'boot20260923-01'); self.assertFalse(first.exists())   # naming creates nothing
        first.mkdir()
        self.assertEqual(q.stamped_boot_dir(self.old, self.checkout, stamp='20260923'), self.old.parent / 'boot20260923-02')
        self.assertTrue(q.stamped_boot_dir(self.old, self.checkout).name.startswith('boot20'))
        elsewhere = Path(self.temp.name) / 'elsewhere/boot170-01'; elsewhere.mkdir(parents=True)    # not below this checkout's workdir/
        # falls back to the checkout's workdir/console/boot/, where -01 already exists from above
        self.assertEqual(q.stamped_boot_dir(elsewhere, self.checkout, stamp='20260923'), self.checkout / 'workdir/console/boot/boot20260923-02')

    def test_rebuild_moves_the_setting_to_the_new_directory_and_keeps_the_old(self):
        from unittest.mock import patch
        built, saved = [], []
        def fake_build(out, *, step, checkout=None, log=None):
            built.append((Path(out), checkout)); Path(out).mkdir(); (Path(out) / 'boot_loader.bin').write_bytes(b'new')
            return Path(out)
        settings = {'transport': 'Start disconnected', 'port': 'COM7', 'boot_dir': str(self.old)}
        s = step()
        with patch.object(q, 'build_boot_dir', side_effect=fake_build):
            updated = q.rebuild_boot_dir(s, settings, checkout=self.checkout, save=saved.append)
        new = Path(updated['boot_dir'])
        self.assertEqual((new.parent, len(built), built[0][1]), (self.old.parent, 1, self.checkout))
        self.assertTrue(new.name.startswith('boot20') and new.name.endswith('-01') and (new / 'boot_loader.bin').is_file())
        self.assertEqual(saved, [dict(settings, boot_dir=str(new))]); self.assertEqual(settings['boot_dir'], str(self.old))   # caller's dict untouched
        self.assertEqual((self.old / 'boot_loader.bin').read_bytes(), b'rom')                                                # old directory kept
        self.assertTrue(any(line == f'boot ROM: settings boot_dir {self.old} → {new}' for line in s.log))
        with self.assertRaisesRegex(ValueError, 'no boot ROM directory configured'):
            q.rebuild_boot_dir(step(), {'boot_dir': ''}, checkout=self.checkout, save=saved.append)
        self.assertEqual(len(saved), 1)

    def test_synthesize_fails_closed_on_a_stale_directory_naming_the_inputs(self):
        bin_dir = Path(self.temp.name) / 'bin'; bin_dir.mkdir()
        for name in ('jtagconfig', 'quartus_sh', 'quartus_pgm'):
            fake_tool(bin_dir, name, 'echo never\n')
        self.header.write_text('changed\n')
        with self.assertRaisesRegex(ValueError, r'boot inputs stale: memory_map\.h .* — Rebuild boot dir and synthesize'):
            q.synthesize(step(), board='de2_115', boot_dir=str(self.old), quartus_bin=bin_dir, output=Path(self.temp.name) / 'run', checkout=self.checkout)
        self.assertFalse((Path(self.temp.name) / 'run/stage').exists())            # nothing staged, quartus_sh never ran


class SynthTimeoutTests(unittest.TestCase):
    def test_compile_cap_covers_the_de2_115_compile(self):
        self.assertEqual(q.SYNTH_TIMEOUTS, {'de2_115': 5400})
        self.assertEqual({b: q.project(b) for b in q.BOARD_PROJECTS}, {'de2_115': 'n2l_de2_115'})


class BoardSelectionTests(unittest.TestCase):
    """The DE2-115 is the only board: a setting or the detected device, N2L_BOARD overrides, and
    programming refuses any other device (a DE10-Lite included)."""
    DE2, DE10 = '020F70DD', '031050DD'

    def test_resolution_order_setting_detection_and_override(self):
        self.assertEqual(q.BOARD_SETTINGS, ('auto', 'de2_115'))
        self.assertEqual(q.resolve_board('auto', self.DE2, env={}), 'de2_115')
        self.assertEqual(q.resolve_board('', self.DE2.lower(), env={}), 'de2_115')
        self.assertEqual(q.resolve_board('de2_115', self.DE10, env={}), 'de2_115')     # explicit setting wins over detection
        self.assertEqual(q.resolve_board('auto', self.DE10, env={'N2L_BOARD': 'de2_115'}), 'de2_115')
        with self.assertRaisesRegex(ValueError, 'board unknown: detect the FPGA'):
            q.resolve_board('auto', '', env={})
        for idcode in ('12345678', self.DE10):
            with self.subTest(idcode=idcode), self.assertRaisesRegex(ValueError, f'IDCODE {idcode} is not the DE2-115'):
                q.resolve_board('auto', idcode, env={})
        for retired in ('de10_lite', 'de0'):
            with self.subTest(retired=retired):
                with self.assertRaisesRegex(ValueError, f"N2L_BOARD='{retired}'"):
                    q.resolve_board('auto', self.DE2, env={'N2L_BOARD': retired})
                with self.assertRaisesRegex(ValueError, 'board setting'):
                    q.resolve_board(retired, self.DE2, env={})

    def test_the_board_has_its_project_sof_and_idcode(self):
        self.assertEqual((q.board_for_idcode(self.DE2), q.board_for_idcode(self.DE10), q.board_for_idcode('0')),
                         ('de2_115', None, None))
        self.assertEqual((q.board_for_idcode('0x020f70dd'), q.normal_idcode(' 0x031050dd ')), ('de2_115', self.DE10))
        self.assertEqual(q.sof_name('de2_115'), 'n2l_de2_115.sof')
        self.assertTrue(all(p.endswith('/n2l_de2_115.sof') for p in q.sof_patterns('de2_115')))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / '.git').mkdir()
            out = root / 'workdir/run/output_files'; out.mkdir(parents=True)
            (out / 'n2l_de10_lite.sof').write_bytes(b'de10')
            self.assertIsNone(q.newest_sof(root))                      # a retired board's bitstream never qualifies
            self.assertIn('no n2l_de2_115.sof found', q.sof_status(root)['detail'])
            self.assertEqual(q.sof_status(root)['board'], 'de2_115')

    def test_mismatch_refuses_programming_before_any_tool_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / 'bin'; bin_dir.mkdir()
            marker = Path(tmp) / 'ran'
            fake_tool(bin_dir, 'jtagconfig', "printf '1) USB-Blaster [1-1]\\n  020F70DD   EP3C120/EP4CE115\\n'\n")
            for name in ('quartus_sh', 'quartus_pgm'):
                fake_tool(bin_dir, name, f'touch {marker}\necho "Info (209011): Successfully performed operation(s)"\n')
            sof = Path(tmp) / 'n2l_de2_115.sof'; sof.write_bytes(b'sof')
            for idcode, reason in ((self.DE10, 'board mismatch: selected de2_115 .020F70DD. but the cable reports an unknown device .031050DD.'),
                                   ('0BADF00D', 'reports an unknown device'), ('', 'detect the FPGA first')):
                with self.subTest(idcode=idcode), self.assertRaisesRegex(ValueError, reason):
                    q.program(step(), sof=sof, cable='USB-Blaster [1-1]', board='de2_115', idcode=idcode, quartus_bin=bin_dir,
                              output=Path(tmp) / f'run-{idcode or "none"}')
            wrong = Path(tmp) / 'n2l_de10_lite.sof'; wrong.write_bytes(b'sof')
            with self.assertRaisesRegex(ValueError, 'n2l_de2_115.sof required'):
                q.program(step(), sof=wrong, cable='USB-Blaster [1-1]', board='de2_115', idcode=self.DE2, quartus_bin=bin_dir,
                          output=Path(tmp) / 'run-wrong-sof')
            self.assertFalse(marker.exists())
            result = q.program(step(), sof=sof, cable='USB-Blaster [1-1]', board='de2_115', idcode=self.DE2.lower(),
                               quartus_bin=bin_dir, output=Path(tmp) / 'run-ok')
            self.assertEqual((result['status'], result['board'], result['idcode']), ('ok', 'de2_115', self.DE2))
            self.assertTrue(marker.exists())


class AppProgrammingGateTests(unittest.TestCase):
    """The console's Detect / Program actions with the app unmounted and every tool mocked."""
    DE2 = '020F70DD'

    def app(self, root, settings, history_last=None):
        from unittest.mock import patch
        from src.nand2linux.tools import n2l_console_app as ui
        from src.nand2linux.tools.n2l_console_tui import Controller
        from src.nand2linux.tools.n2l_workbench_ui import Workbench
        app = ui.build_app(Controller(port='COM9', output=str(root / 'out')), Workbench(root))
        record = SimpleNamespace(errors=[], screens=[], steps=[])
        for name, value in (('note_error', record.errors.append), ('push_screen', record.screens.append),
                            ('start_step', lambda key, fn: record.steps.append((key, fn)) or True),
                            ('current_settings_cached', lambda: dict(settings)),
                            ('history', SimpleNamespace(last=lambda key: history_last, estimate=lambda key: 40))):
            patcher = patch.object(app, name, value); patcher.start(); self.addCleanup(patcher.stop)
        return app, record

    def detect(self, app, record, found=None, error=None):
        from unittest.mock import patch
        fake = (lambda *a, **k: dict(found)) if found else (lambda *a, **k: (_ for _ in ()).throw(error))
        with patch.object(q, 'detect_fpga', fake):
            app.quartus_action('detect')
            return record.steps[-1][1](step())

    def test_failed_redetection_invalidates_the_identity_before_program(self):
        with tempfile.TemporaryDirectory(dir=host.WORKDIR) as d:
            root = Path(d); sof = root / 'n2l_de2_115.sof'; sof.write_bytes(b'sof')
            stored = {'ok': True, 'idcode': self.DE2, 'cable': 'USB-Blaster [1-1]'}   # an earlier session's success
            app, record = self.app(root, {'board': 'auto'}, history_last=stored)
            app._sof = {'path': str(sof), 'sha256': 'ab' * 32}
            self.detect(app, record, {'cable': 'USB-Blaster [1-1]', 'device': 'EP4CE115', 'idcode': self.DE2})
            self.assertEqual((app.selected_board(), app.detected_cable()), ('de2_115', 'USB-Blaster [1-1]'))
            for error in (ValueError('No JTAG hardware available'), ValueError('ambiguous JTAG target: 2 cables')):
                with self.subTest(error=str(error)):
                    with self.assertRaises(ValueError):
                        self.detect(app, record, error=error)
                    self.assertEqual((app.detected_idcode(), app.detected_cable()), ('', ''))
                    with self.assertRaisesRegex(ValueError, 'board unknown: detect the FPGA'):
                        app.selected_board()
                    with patch_program() as programmed:
                        app.quartus_action('program')
                    self.assertIn('detect the JTAG cable first', record.errors[-1])
                    self.assertEqual((record.screens, programmed), ([], []))

    def test_wrong_project_sof_is_refused_before_confirmation(self):
        with tempfile.TemporaryDirectory(dir=host.WORKDIR) as d:
            root = Path(d); sof = root / 'n2l_de10_lite.sof'; sof.write_bytes(b'sof')     # a retired board's bitstream
            app, record = self.app(root, {'board': 'de2_115'})
            app._sof = {'path': str(sof), 'sha256': 'ab' * 32}
            self.detect(app, record, {'cable': 'USB-Blaster [1-1]', 'device': 'EP4CE115', 'idcode': self.DE2})
            with patch_program() as programmed:
                app.quartus_action('program')
            self.assertIn('n2l_de2_115.sof required', record.errors[-1])
            self.assertEqual((record.screens, programmed), ([], []))
            right = root / 'n2l_de2_115.sof'; right.write_bytes(b'sof')
            app._sof = {'path': str(right), 'sha256': 'cd' * 32}
            app.quartus_action('program')
            self.assertEqual(len(record.screens), 1)            # the right project reaches the confirmation


def patch_program():
    """Record any programmer call; the gates above must refuse before one."""
    from contextlib import contextmanager
    from unittest.mock import patch
    @contextmanager
    def recording():
        calls = []
        with patch.object(q, 'program', lambda *a, **k: calls.append(k)):
            yield calls
    return recording()


class SettingsTests(unittest.TestCase):
    def test_blank_quartus_settings_never_block_the_form(self):
        from src.nand2linux.tools import n2l_console_setup as setup
        with tempfile.TemporaryDirectory(dir=host.WORKDIR) as d:
            base = {'transport': 'Start disconnected', 'port': 'COM7', 'host_directory': d, 'sdk_manifest': '', 'prompt': '# ',
                    'helper': '', 'console_input': 'legacy', 'quartus_bin': '', 'wsl_distro': '', 'boot_dir': ''}
            out = setup.validate(base, root=Path(d))
            self.assertEqual((out['quartus_bin'], out['wsl_distro'], out['boot_dir']), ('', 'Ubuntu', ''))
            for key, value, reason in (('quartus_bin', d + '/missing', 'quartus_bin'), ('wsl_distro', 'bad distro', 'wsl_distro'),
                                       ('boot_dir', d, 'boot_dir')):
                with self.assertRaisesRegex(ValueError, reason):
                    setup.validate({**base, key: value}, root=Path(d))
            (Path(d) / 'boot_loader.bin').write_bytes(b'rom')
            self.assertEqual(setup.validate({**base, 'boot_dir': d, 'quartus_bin': d}, root=Path(d))['boot_dir'], str(Path(d).absolute()))

    def test_board_setting_is_persisted_and_validated(self):
        from src.nand2linux.tools import n2l_console_setup as setup
        self.assertEqual((setup.DEFAULTS['board'], setup.BOARDS), ('auto', q.BOARD_SETTINGS))
        self.assertIn('board', setup.KEYS)
        with tempfile.TemporaryDirectory(dir=host.WORKDIR) as d:
            base = {'transport': 'Start disconnected', 'port': 'COM7', 'host_directory': d, 'sdk_manifest': '', 'prompt': '# ',
                    'helper': '', 'console_input': 'legacy', 'quartus_bin': '', 'wsl_distro': '', 'boot_dir': ''}
            self.assertEqual(setup.validate(base, root=Path(d))['board'], 'auto')
            for board in q.BOARD_SETTINGS:
                self.assertEqual(setup.validate({**base, 'board': board}, root=Path(d))['board'], board)
            for retired in ('de0_nano', 'de10_lite'):
                with self.assertRaisesRegex(ValueError, 'board: auto or de2_115'):
                    setup.validate({**base, 'board': retired}, root=Path(d))


class EvaluateTests(unittest.TestCase):
    def controller(self, connection='disconnected', mode='unknown'):
        status = SimpleNamespace(connection=connection, mode=mode, health='ok', port='COM9', baud=115200, fault=None)
        return SimpleNamespace(model=SimpleNamespace(status=status), busy=False, live_controls=None)

    def test_quartus_chips(self):
        with tempfile.TemporaryDirectory(dir=host.WORKDIR) as d:
            h = p.History(Path(d) / 'pipeline.json')
            wb = SimpleNamespace(remote=None, result=None)
            c = {x['key']: x for x in p.evaluate(self.controller(), wb, h)}
            self.assertEqual((c['fpga']['state'], c['fpga']['action'], c['sof']['action'], c['programmed']['action']),
                             ('unknown', 'detect', 'synth', 'program'))
            h.record('fpga', 0.4, True, 'USB-Blaster [USB-0]: EP4CE115', cable='USB-Blaster [USB-0]'); h.record('programmed', 38, True, 'n2l_de2_115.sof programmed')
            self.assertEqual(p.History(Path(d) / 'pipeline.json').last('fpga')['cable'], 'USB-Blaster [USB-0]')
            sof = {'path': '/w/a.sof', 'name': 'a.sof', 'mtime': 0, 'stale': True, 'detail': 'STALE: 1 of 3 recorded sources changed'}
            c = {x['key']: x for x in p.evaluate(self.controller(), wb, h, sof=sof)}
            self.assertEqual((c['fpga']['state'], c['sof']['state'], c['programmed']['state']), ('ok', 'bad', 'ok'))
            self.assertIn('STALE', c['sof']['detail']); self.assertEqual(c['sof']['estimate'], 152)
            c = {x['key']: x for x in p.evaluate(self.controller('connected', 'linux'), wb, h, sof=dict(sof, stale=False))}
            self.assertEqual((c['programmed']['state'], c['programmed']['action'], c['sof']['state']), ('ok', None, 'ok'))
            self.assertIn('Linux prompt answered', c['programmed']['detail'])
            c = {x['key']: x for x in p.evaluate(self.controller('connected', 'unknown'), wb, h)}
            self.assertIsNone(c['programmed']['action']); self.assertIn('disconnect to program', c['programmed']['detail'])


if __name__ == '__main__':
    unittest.main()
