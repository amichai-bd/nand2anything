"""Pinned external-import evidence admits only its original source and successful board gates."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import external_import as imp
import registry
from catalog import Catalog


class External(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root)
        self.reg = registry.load(directory=self.root / 'config')
        self.retained = self.root / 'retained'
        self.directory = self.retained / 'transfer-de2_115'
        self.directory.mkdir(parents=True)
        self.dest = self.root / 'catalog'
        self.source = 'a' * 40
        self.content = b'original source'
        self.sha = hashlib.sha256(self.content).hexdigest()
        self.inputs = dict(config=dict(board='de2_115', device='EP4CE115F29C7', project='n2d_de2_115',
                                      clock_hz=25000000, sources=['src/test.sv'], headers=[],
                                      settings='src/test.qsf', constraints='src/test.sdc'),
                           sha256={name: self.sha for name in ['src/test.sv','src/test.qsf','src/test.sdc']})
        self.evidence = dict(warning_summary=dict(stage='full_compile'), timing=[dict(slack_ns=0.1)],
                             minimum_slack_ns=0.1, resources={'M9Ks': {}}, reviewed_warnings=['reviewed'],
                             sdram_timing=dict(worst_margin_ns={'setup':0.2}))
        flow = self.reg.projects['n2d']['boards']['de2-115']['synthesis']['argv']
        self.summary = dict(source=self.source,name='de2_115',returncode=0,quartus_version='Version test',
                            command=['python3','-B',*flow])
        self.files = {'n2d_de2_115.sof':b'original image','inputs.json':json.dumps(self.inputs).encode(),
                      'evidence.json':json.dumps(self.evidence).encode(),
                      'de2_115.summary.json':json.dumps(self.summary).encode()}
        self.write()
        self.mock = patch.object(imp, 'source_bytes', return_value=self.content)
        self.mock.start(); self.addCleanup(self.mock.stop)

    def write(self):
        records={}
        for name, data in self.files.items():
            (self.directory / name).write_bytes(data)
            records['transfer-de2_115/'+name]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
        raw=json.dumps(dict(source=self.source,files=records)).encode()
        (self.retained/'retention-manifest.json').write_bytes(raw)
        self.pin=hashlib.sha256(raw).hexdigest()

    def stage(self, board='de2-115'):
        return imp.stage(self.retained,self.pin,board,self.dest,self.reg)

    def test_original_identity_and_revalidation(self):
        target=self.stage()
        rows=Catalog(self.reg,self.dest).images('de2-115')
        self.assertFalse(rows[0].reasons)
        self.assertEqual(rows[0].content['provenance']['source'],self.source)
        self.assertIn('external-import',rows[0].label)
        (target/'evidence.json').write_text('{}')
        self.assertTrue(Catalog(self.reg,self.dest).images('de2-115')[0].reasons)

    def test_missing_tampered_and_wrong_board_proofs(self):
        (self.directory/'inputs.json').unlink()
        with self.assertRaises(OSError):self.stage()
        self.write()
        (self.directory/'n2d_de2_115.sof').write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError,'proof'):self.stage()
        with self.assertRaises(OSError):self.stage('de10-lite')
        self.assertFalse((self.dest/'images').exists())

    def test_source_closure_and_failed_gate(self):
        with patch.object(imp,'source_bytes',return_value=b'different source'):
            with self.assertRaisesRegex(ValueError,'source/input'):self.stage()
        self.evidence['minimum_slack_ns']=-0.1
        self.files['evidence.json']=json.dumps(self.evidence).encode();self.write()
        with self.assertRaisesRegex(ValueError,'timing'):self.stage()

    def test_pinned_manifest_and_board_identity(self):
        self.inputs['config']['device']='wrong'
        self.files['inputs.json']=json.dumps(self.inputs).encode();self.write()
        with self.assertRaisesRegex(ValueError,'board/device'):self.stage()
        with self.assertRaisesRegex(ValueError,'manifest SHA'):
            imp.stage(self.retained,'0'*64,'de2-115',self.dest,self.reg)
