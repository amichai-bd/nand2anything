"""Catalog previews never launch tools, reserve resources or create output."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools.build import physical_actions as actions


class PhysicalActionsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '.git').mkdir()
        tool = self.root / 'fake-tool'
        tool.write_bytes(b'not executable; preview must never run this')
        sof = self.root / 'image.sof'
        sof.write_bytes(b'fake image')
        def pinned(path):
            return dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        self.binding = dict(uart='COM7', programmer=dict(
            programmer=pinned(tool), jtagconfig=pinned(tool),
            cable='TestCable [USB-0]', chain=[dict(idcode='031050DD', name='10M50DA')],
            device_position=1, device='10M50DAF484C7G', sof=pinned(sof),
            timeout_seconds=60, discovery_timeout_seconds=5))
        self.path = self.root / 'binding.json'
        self.path.write_text(json.dumps(self.binding))

    def preview(self):
        return actions.preview(self.root, actions.PROGRAM, self.path, campaign_id='a' * 32)

    def test_passive_exact_preview_never_infers_free_ownership(self):
        with patch('subprocess.Popen', side_effect=AssertionError('must not execute')):
            result = self.preview()
        self.assertFalse((self.root / 'workdir').exists())
        self.assertEqual(result['kind'], 'physical')
        self.assertEqual(result['physical_plan']['ownership']['uart:COM7'], 'unobserved')
        self.assertFalse(result['available'])
        self.assertEqual(result['physical_plan']['actions'][0]['argv'], result['jobs'][0]['argv'])
        self.assertEqual(result, self.preview())

    def test_binding_bytes_and_port_bind_the_preview(self):
        original = self.preview()['id']
        self.binding['uart'] = 'COM8'
        self.path.write_text(json.dumps(self.binding))
        self.assertNotEqual(original, self.preview()['id'])

    def test_no_command_injection_or_noncanonical_port(self):
        for port in ('com7', 'COM7\n', '/dev/ttyS0', '', None):
            self.binding['uart'] = port
            self.path.write_text(json.dumps(self.binding))
            with self.subTest(port=port), self.assertRaises(ValueError):
                self.preview()
        self.binding['uart'] = 'COM7'
        self.binding['argv'] = ['arbitrary-command']
        self.path.write_text(json.dumps(self.binding))
        with self.assertRaises(ValueError):
            self.preview()

    def test_duplicate_keys_unknown_actions_and_missing_inputs_rejected(self):
        self.path.write_text('{"uart":"COM7","uart":"COM8","programmer":{}}')
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            self.preview()
        with self.assertRaisesRegex(ValueError, 'unsupported'):
            actions.preview(self.root, 'physical:flash', self.path)
        self.path.unlink()
        with self.assertRaises(FileNotFoundError):
            self.preview()

    def test_catalog_explicit_unsupported_gates(self):
        entries = actions.actions()
        self.assertEqual(len({entry['id'] for entry in entries}), len(entries))
        self.assertTrue(entries[0]['available'])
        self.assertTrue(all(not entry['available'] and entry['reason'] for entry in entries[1:]))
        self.assertTrue(all(entry['id'].startswith('physical:') for entry in entries))

    def test_existing_cooperative_owner_is_visible_without_native_probe(self):
        directory = self.root / 'workdir/n2l-console-owners'
        directory.mkdir(parents=True)
        guard = directory / 'COM7.json'
        guard.write_text(json.dumps(dict(state='OPEN', owner='external-console')))
        with patch('subprocess.Popen', side_effect=AssertionError('no native probe')):
            result = self.preview()
        self.assertEqual(result['physical_plan']['ownership']['uart:COM7'], 'busy')
        self.assertFalse(result['available'])
        self.assertEqual(json.loads(guard.read_text())['owner'], 'external-console')

    def test_native_bound_preview_is_available_but_never_acquires(self):
        self.binding['programmer'].update(native_python=self.binding['programmer']['programmer'],
                                         wsl_distro='Ubuntu')
        self.path.write_text(json.dumps(self.binding))
        with patch('subprocess.Popen', side_effect=AssertionError('no launch without confirmation')):
            result = self.preview()
        self.assertTrue(result['available'])
        self.assertEqual(result['jobs'][0]['missing_prerequisites'], [])
        self.assertFalse((self.root / 'workdir').exists())
