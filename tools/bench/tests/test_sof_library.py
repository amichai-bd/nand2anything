"""Durable library admission: original proofs, atomic visibility and unsafe files."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import registry
from catalog import Catalog, canonical, digest
from sof_library import Library, make_record, utc
from retained_library import capture


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.reg = registry.load(directory=self.root / 'config')
        self.lib = Library(self.root / 'library')
        self.image = b'fake SOF; no physical claims'
        flow = self.reg.projects['n2d']['boards']['de2-115']['synthesis']
        self.receipt = dict(schema_version=1, project='n2d', board='de2-115', device='EP4CE115F29C7',
                            commit='a'*40, image='original.sof', image_sha256=digest(self.image),
                            flow=flow['argv'], job='original-job', built=1234,
                            gate=dict(verdict='pass', exit_status=0, checks=flow.get('checks', [])))

    def data(self):
        proofs = {'receipt.json': canonical(self.receipt)}
        record = make_record('n2d', 'de2-115', 'EP4CE115F29C7', 'a'*40, self.image, proofs,
                             dict(kind='queue-schema1', tool='original schema1'), built_at=utc(1234))
        return record, self.image, proofs

    def rows(self, board='de2-115'):
        return Catalog(self.reg, self.root/'legacy', self.lib).images(board)

    def test_invalid_dates_are_isolated_from_valid_neighbor(self):
        self.lib.publish(*self.data(), self.reg)
        for value in (1e100, -1e100, float('inf'), float('-inf'), float('nan'),
                      True, False, '1234', None, 10**400):
            with self.subTest(value=value):
                record, image, proofs = self.data()
                receipt = dict(self.receipt, built=value)
                proofs['receipt.json'] = json.dumps(receipt).encode()
                record['files']['receipt.json'] = digest(proofs['receipt.json'])
                raw = canonical(record)
                target = self.lib.root/'n2d/de2-115'/('invalid-' + digest(raw))
                target.mkdir()
                (target/'provenance').mkdir()
                (target/'manifest.json').write_bytes(raw)
                (target/'image.sof').write_bytes(image)
                (target/'provenance/receipt.json').write_bytes(proofs['receipt.json'])
                rows = self.rows()
                self.assertEqual(sum(not row.reasons for row in rows), 1)
                self.assertTrue(next(row for row in rows if row.reasons).reasons)
        for value in (0, -1, 1234.5):
            self.assertTrue(utc(value).endswith('Z'))

    def test_lock_contention_has_finite_deadline(self):
        import fcntl
        import os
        self.lib.root.mkdir()
        fd = os.open(self.lib.root/'.publish.lock', os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
            with self.assertRaisesRegex(TimeoutError, 'deadline'):
                self.lib.publish(*self.data(), self.reg, lock_timeout=0)
        finally:
            os.close(fd)
        self.assertEqual(self.rows(), [])

    def test_immutable_duplicate_and_durable_receipt(self):
        data = self.data()
        target = self.lib.publish(*data, self.reg)
        self.assertEqual(self.lib.publish(*data, self.reg), target)
        self.assertEqual((target/'provenance/receipt.json').read_bytes(), data[2]['receipt.json'])
        row = self.rows()[0]
        self.assertFalse(row.reasons)
        self.assertEqual(row.view()['built_at'], utc(1234))
        self.assertEqual(row.view()['source'], 'a'*40)
        self.receipt['job'] = 'different-job-same-name-and-image'
        other = self.lib.publish(*self.data(), self.reg)
        self.assertNotEqual(other, target)
        self.assertEqual(len(self.rows()), 2)

    def test_tamper_missing_proof_and_wrong_board_refuse(self):
        target = self.lib.publish(*self.data(), self.reg)
        before = self.rows()[0].id
        self.assertTrue(self.rows('de10-lite')[0].reasons)
        (target/'image.sof').write_bytes(b'changed')
        self.assertTrue(self.rows()[0].reasons)
        self.assertNotEqual(self.rows()[0].id, before)
        (target/'image.sof').write_bytes(self.image)
        (target/'provenance/receipt.json').unlink()
        self.assertTrue(self.rows()[0].reasons)

    def test_bare_sof_visible_never_filename_trusted(self):
        self.lib.root.mkdir()
        (self.lib.root/'n2d_de2-115_passed.sof').write_bytes(self.image)
        row = self.rows()[0]
        self.assertFalse(row.view()['eligible'])
        self.assertEqual(row.project, 'unknown')

    def test_failed_publication_has_no_visible_record(self):
        with patch('sof_library.os.fsync', side_effect=OSError('disk failure')):
            with self.assertRaisesRegex(OSError, 'disk failure'):
                self.lib.publish(*self.data(), self.reg)
        self.assertEqual(self.rows(), [])

    def test_final_directory_flush_failure_rolls_back(self):
        import os
        original = os.fsync
        def fail_parent(fd):
            if Path(os.readlink(f'/proc/self/fd/{fd}')) == self.lib.root/'n2d/de2-115':
                from ownership import Refused
                with self.assertRaises(Refused):
                    self.rows()  # no observer sees a record before its final durable commit
                raise OSError('parent flush failed')
            return original(fd)
        with patch('sof_library.os.fsync', side_effect=fail_parent):
            with self.assertRaisesRegex(OSError, 'parent flush'):
                self.lib.publish(*self.data(), self.reg)
        self.assertEqual(self.rows(), [])

    def test_invalid_gate_and_path_refuse_before_publication(self):
        self.receipt['gate']['exit_status'] = False
        with self.assertRaisesRegex(ValueError, 'gate'):
            self.lib.publish(*self.data(), self.reg)
        with self.assertRaisesRegex(ValueError, 'path'):
            make_record('n2d','de2-115','EP4CE115F29C7','a'*40,self.image,{'../escape':b'x'}, {})
        self.assertEqual(self.rows(), [])

    def test_symlink_refused_and_hidden_pending_not_listed(self):
        self.lib.root.mkdir()
        (self.lib.root/'image.sof').symlink_to(self.root/'external')
        self.assertTrue(self.rows()[0].reasons)
        pending = self.lib.root/'.pending-test'
        pending.mkdir()
        (pending/'partial.sof').write_bytes(b'partial')
        self.assertEqual(len(self.rows()), 1)


class RetainedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.reg = registry.load(directory=self.root/'config')
        self.source = 'b'*40
        self.source_data = b'original measured source bytes'
        self.prefix = 'original-mario/n2m_de2_115'
        self.inputs = dict(config=dict(project='n2m_de2_115',device='EP4CE115F29C7',clock_hz=25000000,
                                      sources=['src/a.sv'],headers=[],settings='src/a.qsf',constraints='src/a.sdc'),
                           sha256={p:digest(self.source_data) for p in ('src/a.sv','src/a.qsf','src/a.sdc')})
        self.evidence = dict(schema='n2m-fit-evidence/1',device='EP4CE115F29C7',ignored_constraints=0,
                             unconstrained={'Clocks':0},timing=[{'slack_ns':0.1}],minimum_slack_ns=0.1,
                             resources={'memory':1},reviewed_warnings=['original review'],
                             sdram_timing={'worst_margin_ns':{'setup':0.1}})
        self.files = {
            self.prefix+'/output_files/n2m_de2_115.sof':b'mario image',
            self.prefix+'/inputs.json':canonical(self.inputs),
            self.prefix+'/evidence.json':canonical(self.evidence),
            self.prefix+'/source.json':canonical(dict(source_sha=self.source,quartus_version='Version historical')),
            self.prefix+'/output_files/n2m_de2_115.flow.rpt':b'Flow report\nSun Oct 18 08:47:18 2026\nVersion historical',
            'provenance/mario-fit-driver/de2_115.summary.json':canonical(dict(source=self.source,board='de2_115',
                returncode=0,command=['python3','-B',*self.reg.projects['n2m']['boards']['de2-115']['synthesis']['argv']]))}
        for name in self.inputs['sha256']:
            self.files[self.prefix+'/'+name] = self.source_data
        for name in ('src/nand2mario/tools/n2m_quartus.py','src/nand2mario/cfg/n2m_quartus.json'):
            self.files['provenance/measured-tools/original-mario/'+name] = self.source_data
        self.source_map = {'src/nand2mario/cfg/n2m_de2_115_quartus.json': canonical(self.inputs['config'])}
        self.write()

    def write(self):
        for name, data in self.files.items():
            path = self.root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        raw = canonical(dict(schema='retained-operational-files/1',files={p:digest(b) for p,b in self.files.items()}))
        (self.root/'retention-manifest.json').write_bytes(raw)
        self.pin=digest(raw)

    def capture(self, **kwargs):
        return capture(self.root,self.pin,'retained-616','n2m','de2-115',self.reg,
                       source_reader=kwargs.get('source_reader',lambda source,name:self.source_map.get(name,self.source_data)),clock=lambda:2000)

    def test_original_identity_date_and_tool_limit_survive_without_git(self):
        record,image,proofs=self.capture()
        self.assertEqual(record['source'],self.source)
        self.assertIsNone(record['built_at'])
        self.assertEqual(record['build_date_text'],'Sun Oct 18 08:47:18 2026')
        self.assertEqual(record['imported_at'],utc(2000))
        self.assertIn('not established',record['provenance']['limitations'][0])
        lib=Library(self.root/'published')
        lib.publish(record,image,proofs,self.reg)
        with patch('retained_library.source_bytes', side_effect=AssertionError('must not need author git')):
            self.assertFalse(lib.images('de2-115',self.reg)[0].reasons)

    def test_wrong_effective_board_configuration_is_not_admitted(self):
        self.source_map['src/nand2mario/cfg/n2m_de2_115_quartus.json']=canonical(
            dict(self.inputs['config'], clock_hz=50000000))
        with self.assertRaisesRegex(ValueError,'configuration differs'):
            self.capture()

    def test_original_617_format_remains_distinct(self):
        prefix = 'transfer-de2_115'
        inputs = dict(self.inputs, config=dict(self.inputs['config'], project='n2d_de2_115', board='de2_115'))
        evidence = dict(self.evidence, warning_summary={'stage':'full_compile'})
        summary = dict(source=self.source, name='de2_115', returncode=0, quartus_version='Version original617',
                       command=['python3','-B',*self.reg.projects['n2d']['boards']['de2-115']['synthesis']['argv']])
        files = {prefix+'/n2d_de2_115.sof':b'older Doom',prefix+'/inputs.json':canonical(inputs),
                 prefix+'/evidence.json':canonical(evidence),prefix+'/de2_115.summary.json':canonical(summary)}
        for name,data in files.items():
            path=self.root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(data)
        raw=canonical(dict(source=self.source, files={name:{'sha256':digest(data),'bytes':len(data)}
                                                      for name,data in files.items()}))
        (self.root/'retention-manifest.json').write_bytes(raw)
        config=dict(inputs['config']);config.pop('board');config['boards']={'de2_115':{}}
        sources={'src/nand2doom/cfg/n2d_quartus.json':canonical(config),
                 'src/nand2doom/tools/quartus.py':b'BOARD_DEFAULTS = {}'}
        record,image,proofs=capture(self.root,digest(raw),'retained-617','n2d','de2-115',self.reg,
                                   source_reader=lambda source,name:sources.get(name,self.source_data),clock=lambda:2000)
        self.assertEqual(record['provenance']['kind'],'retained-617')
        self.assertIsNone(record['built_at'])
        lib=Library(self.root/'published')
        lib.publish(record,image,proofs,self.reg)
        self.assertFalse(lib.images('de2-115',self.reg)[0].reasons)
        self.assertNotIn('receipt.json',proofs)

    def test_missing_tamper_source_and_gate_proofs(self):
        with self.assertRaisesRegex(ValueError,'source does not match'):
            self.capture(source_reader=lambda source,name:b'changed')
        (self.root/self.prefix/'inputs.json').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'mismatched'):
            self.capture()
        self.write()
        self.evidence['minimum_slack_ns']=-1
        self.files[self.prefix+'/evidence.json']=canonical(self.evidence)
        self.write()
        with self.assertRaisesRegex(ValueError,'timing gate'):
            self.capture()
        (self.root/self.prefix/'source.json').unlink()
        with self.assertRaises(OSError):
            self.capture()


if __name__ == '__main__':
    unittest.main()
