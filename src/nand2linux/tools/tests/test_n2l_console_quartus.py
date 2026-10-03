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
CHAIN = '1) USB-Blaster [USB-0]\n  031050DD   10M50DA(.|ES)/10M50DC\n'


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
        self.assertEqual(chains[0]['chain'], [{'idcode': '031050DD', 'name': '10M50DA(.|ES)/10M50DC'}])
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
        fake_tool(self.bin, 'jtagconfig', "printf '1) USB-Blaster [USB-0]\\n  031050DD   10M50DA(.|ES)/10M50DC\\n'\n")
        fake_tool(self.bin, 'quartus_sh', 'echo "Info: Running Quartus Prime Shell"\nmkdir -p output_files\necho bits > output_files/$3.sof\necho "Info: Quartus Prime Full Compilation was successful. 0 errors, 3 warnings"\n')
        fake_tool(self.bin, 'quartus_pgm', 'echo "Info: Running Quartus Prime Programmer"\necho "$@"\necho "Info (209011): Successfully performed operation(s)"\n')

    def test_missing_tools_are_named(self):
        with self.assertRaisesRegex(ValueError, 'quartus_pgm'):
            os.remove(self.bin / 'quartus_pgm.exe'); q.tools(self.bin)

    def test_detect_parses_the_fake_cable(self):
        found = q.detect_fpga(self.bin)
        self.assertEqual((found['cable'], found['idcode'], found['cables']), ('USB-Blaster [USB-0]', '031050DD', 1))
        fake_tool(self.bin, 'jtagconfig', 'echo "No JTAG hardware available"\nexit 1\n')
        with self.assertRaisesRegex(ValueError, 'No JTAG hardware'):
            q.detect_fpga(self.bin)

    def test_program_argv_success_line_and_failure(self):
        sof = Path(self.temp.name) / 'n2l_de10_lite.sof'; sof.write_bytes(b'sof')
        with self.assertRaisesRegex(ValueError, 'n2l_de10_lite.sof required'):
            other = Path(self.temp.name) / 'design.sof'; other.write_bytes(b'x')
            q.program(step(), sof=other, cable='c', board='de10_lite', idcode='031050DD', quartus_bin=self.bin, output=Path(self.temp.name) / 'run0')
        out = Path(self.temp.name) / 'run1'
        s = step()
        result = q.program(s, sof=sof, cable='USB-Blaster [USB-0]', board='de10_lite', idcode='031050DD', quartus_bin=self.bin, distro='Ubuntu', output=out)
        self.assertEqual((result['status'], result['sof_sha256']), ('ok', q.sha256(sof)))
        self.assertTrue(any('-c USB-Blaster [USB-0] -m jtag -o p;\\\\wsl.localhost\\Ubuntu' in line and '@1' in line for line in s.log))
        self.assertTrue((out / 'program.log').is_file() and json.loads((out / 'result.json').read_text())['status'] == 'ok')
        fake_tool(self.bin, 'quartus_pgm', 'echo "Error (213019): Can not access JTAG chain"\nexit 3\n')
        with self.assertRaisesRegex(RuntimeError, 'exited 3'):
            q.program(step(), sof=sof, cable='USB-Blaster [USB-0]', board='de10_lite', idcode='031050DD', quartus_bin=self.bin, output=Path(self.temp.name) / 'run2')
        with self.assertRaisesRegex(ValueError, 'detect the cable'):
            q.program(step(), sof=sof, cable='', board='de10_lite', idcode='031050DD', quartus_bin=self.bin, output=Path(self.temp.name) / 'run3')

    def test_native_linux_tools_take_the_linux_sof_path(self):
        """Without `.exe` files the runners use the native binaries and pass the Linux path."""
        native = Path(self.temp.name) / 'native'; native.mkdir()
        for name in ('jtagconfig', 'quartus_sh', 'quartus_pgm'):
            path = fake_tool(native, name, 'echo "Info (209011): Successfully performed operation(s)"\n')
            path.rename(native / name)
        self.assertEqual({k: v.name for k, v in q.tools(native).items()},
                         {'jtagconfig': 'jtagconfig', 'quartus_sh': 'quartus_sh', 'quartus_pgm': 'quartus_pgm'})
        self.assertEqual(q.tools(self.bin)['quartus_pgm'].name, 'quartus_pgm.exe')
        sof = Path(self.temp.name) / q.sof_name('de10_lite'); sof.write_bytes(b'sof')
        s = step()
        result = q.program(s, sof=sof, cable='USB-Blaster [USB-0]', board='de10_lite', idcode='031050DD', quartus_bin=native, output=Path(self.temp.name) / 'nrun')
        self.assertEqual(result['status'], 'ok')
        self.assertTrue(any(f'-o p;{sof.resolve()}@1' in line for line in s.log))

    def test_run_deadline_kills_a_silent_tool(self):
        fake_tool(self.bin, 'quartus_pgm', 'sleep 30\n')
        sof = Path(self.temp.name) / 'n2l_de10_lite.sof'; sof.write_bytes(b'sof')
        with self.assertRaisesRegex(RuntimeError, 'timeout'):
            q.program(step(), sof=sof, cable='c', board='de10_lite', idcode='031050DD', quartus_bin=self.bin, output=Path(self.temp.name) / 'run4', timeout=0.5)

    def test_sof_status_reads_the_snapshot_and_flags_changed_sources(self):
        root = Path(self.temp.name) / 'root'
        (root / '.git').mkdir(parents=True)
        src = root / 'src/x'; src.mkdir(parents=True); (src / 'a.sv').write_text('module a; endmodule\n')
        project = root / 'workdir/run/project'; (project / 'output_files').mkdir(parents=True)
        other = root / 'workdir/doom/output_files'; other.mkdir(parents=True); (other / 'n2d_de10_lite.sof').write_bytes(b'doom')
        self.assertIsNone(q.newest_sof(root))                          # another project's bitstream never qualifies
        sof = project / 'output_files/n2l_de10_lite.sof'; sof.write_bytes(b'bits')
        self.assertEqual(q.newest_sof(root), sof)
        (project / 'inputs.json').write_text(json.dumps({'files': {'src/x/a.sv': q.sha256(src / 'a.sv'), 'audit.tcl': 'x'}}))
        status = q.sof_status(root)
        self.assertEqual((status['name'], status['stale'], status['changed']), ('n2l_de10_lite.sof', False, []))
        (src / 'a.sv').write_text('module a; /* edited */ endmodule\n')
        status = q.sof_status(root)
        self.assertEqual((status['stale'], status['changed']), (True, ['src/x/a.sv']))
        (project / 'inputs.json').write_text('{}')
        self.assertIsNone(q.sof_status(root)['stale'])
        # The console's own run layout: <run>/stage/src/nand2linux/fpga/output_files/ with inputs.json at the stage root
        run = root / 'workdir/console/quartus/20260101-000000/stage'; out = run / 'src/nand2linux/fpga/output_files'; out.mkdir(parents=True)
        (out / 'n2l_de10_lite.sof').write_bytes(b'fresh')
        # real manifest shape: the staging records its own rewritten QSF/QPF, audit script and ROM MIF under
        # the QSF directory; those are generated, never sources, and must not make the SOF stale
        (run / 'inputs.json').write_text(json.dumps({
            'profile': 'cached', 'project': 'n2l_de10_lite', 'qsf': 'src/nand2linux/fpga/n2l_de10_lite.qsf',
            'rom_images': {'u_rom': {'mif': 'n2l_boot_rom.mif', 'hex': 'n2l_boot_rom.hex'}},
            'vendor_libraries': {'altera_sld': {'staged': 'src/nand2linux/fpga/vendor/megafunctions/sld_hub.vhd'}},
            'files': {'src/x/a.sv': q.sha256(src / 'a.sv'), 'src/nand2linux/fpga/n2l_de10_lite.qsf': 'rewritten',
                      'src/nand2linux/fpga/vendor/megafunctions/sld_hub.vhd': 'vendor-copy',
                      'src/nand2linux/fpga/n2l_de10_lite.qpf': 'generated', 'src/nand2linux/fpga/audit.tcl': 'generated',
                      'src/nand2linux/fpga/n2l_boot_rom.mif': 'generated', 'boot/boot_loader.bin': 'x'}}))
        status = q.sof_status(root)
        self.assertEqual((status['name'], status['stale'], status['changed'], status['path']),
                         ('n2l_de10_lite.sof', False, [], str(out / 'n2l_de10_lite.sof')))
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
            q.synthesize(step(), board='de10_lite', boot_dir=str(self.old), quartus_bin=bin_dir, output=Path(self.temp.name) / 'run', checkout=self.checkout)
        self.assertFalse((Path(self.temp.name) / 'run/stage').exists())            # nothing staged, quartus_sh never ran


class SynthTimeoutTests(unittest.TestCase):
    def test_compile_cap_is_per_board_and_covers_the_de2_115_compile(self):
        self.assertEqual(q.SYNTH_TIMEOUTS, {'de10_lite': 1800, 'de2_115': 5400})
        self.assertEqual({b: q.project(b) for b in q.BOARD_PROJECTS}, {'de10_lite': 'n2l_de10_lite', 'de2_115': 'n2l_de2_115'})


class BoardSelectionTests(unittest.TestCase):
    """The board is a setting or the detected device, N2L_BOARD overrides, and programming refuses a mismatch."""
    DE10, DE2 = '031050DD', '020F70DD'

    def test_resolution_order_setting_detection_and_override(self):
        self.assertEqual(q.resolve_board('auto', self.DE2, env={}), 'de2_115')
        self.assertEqual(q.resolve_board('', self.DE10.lower(), env={}), 'de10_lite')
        self.assertEqual(q.resolve_board('de10_lite', self.DE2, env={}), 'de10_lite')     # explicit setting wins over detection
        self.assertEqual(q.resolve_board('de10_lite', self.DE10, env={'N2L_BOARD': 'de2_115'}), 'de2_115')
        with self.assertRaisesRegex(ValueError, 'board unknown: detect the FPGA'):
            q.resolve_board('auto', '', env={})
        with self.assertRaisesRegex(ValueError, 'IDCODE 12345678 is neither board'):
            q.resolve_board('auto', '12345678', env={})
        with self.assertRaisesRegex(ValueError, "N2L_BOARD='de0'"):
            q.resolve_board('auto', self.DE10, env={'N2L_BOARD': 'de0'})
        with self.assertRaisesRegex(ValueError, 'board setting'):
            q.resolve_board('de1', self.DE10, env={})

    def test_each_board_has_its_project_sof_and_idcode(self):
        self.assertEqual((q.board_for_idcode(self.DE10), q.board_for_idcode(self.DE2), q.board_for_idcode('0')),
                         ('de10_lite', 'de2_115', None))
        self.assertEqual((q.board_for_idcode('0x020f70dd'), q.normal_idcode(' 0x031050dd ')), ('de2_115', self.DE10))
        self.assertEqual(q.sof_name('de2_115'), 'n2l_de2_115.sof')
        self.assertTrue(all(p.endswith('/n2l_de2_115.sof') for p in q.sof_patterns('de2_115')))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / '.git').mkdir()
            out = root / 'workdir/run/output_files'; out.mkdir(parents=True)
            (out / 'n2l_de10_lite.sof').write_bytes(b'de10')
            self.assertIsNone(q.newest_sof(root, 'de2_115'))           # the other board's bitstream never qualifies
            self.assertIn('no n2l_de2_115.sof found', q.sof_status(root, board='de2_115')['detail'])
            self.assertEqual(q.sof_status(root, board='de10_lite')['board'], 'de10_lite')

    def test_mismatch_refuses_programming_before_any_tool_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            bin_dir = Path(tmp) / 'bin'; bin_dir.mkdir()
            marker = Path(tmp) / 'ran'
            for name in ('jtagconfig', 'quartus_sh', 'quartus_pgm'):
                fake_tool(bin_dir, name, f'touch {marker}\necho "Info (209011): Successfully performed operation(s)"\n')
            sof = Path(tmp) / 'n2l_de10_lite.sof'; sof.write_bytes(b'sof')
            for idcode, reason in ((self.DE2, 'board mismatch: selected de10_lite .031050DD. but the cable reports de2_115 .020F70DD.'),
                                   ('0BADF00D', 'reports an unknown device'), ('', 'detect the FPGA first')):
                with self.subTest(idcode=idcode), self.assertRaisesRegex(ValueError, reason):
                    q.program(step(), sof=sof, cable='USB-Blaster [1-1]', board='de10_lite', idcode=idcode, quartus_bin=bin_dir,
                              output=Path(tmp) / f'run-{idcode or "none"}')
            with self.assertRaisesRegex(ValueError, 'n2l_de2_115.sof required'):
                q.program(step(), sof=sof, cable='USB-Blaster [1-1]', board='de2_115', idcode=self.DE2, quartus_bin=bin_dir,
                          output=Path(tmp) / 'run-wrong-sof')
            self.assertFalse(marker.exists())
            result = q.program(step(), sof=sof, cable='USB-Blaster [1-1]', board='de10_lite', idcode=self.DE10.lower(),
                               quartus_bin=bin_dir, output=Path(tmp) / 'run-ok')
            self.assertEqual((result['status'], result['board'], result['idcode']), ('ok', 'de10_lite', self.DE10))
            self.assertTrue(marker.exists())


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
            with self.assertRaisesRegex(ValueError, 'board: auto, de10_lite or de2_115'):
                setup.validate({**base, 'board': 'de0_nano'}, root=Path(d))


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
            h.record('fpga', 0.4, True, 'USB-Blaster [USB-0]: 10M50DA', cable='USB-Blaster [USB-0]'); h.record('programmed', 38, True, 'n2l_de10_lite.sof programmed')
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
