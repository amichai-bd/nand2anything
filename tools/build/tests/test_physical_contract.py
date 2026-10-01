"""Data-only physical approval tests; no devices, filesystem or subprocesses."""
import copy
from dataclasses import replace
import hashlib
import json
import unittest

from tools.build.physical_contract import Action, preview, validate_approval


class PhysicalContractTests(unittest.TestCase):
    def setUp(self):
        self.action = Action('board:program', 'shared', 'wiki/tools/build/SPEC.md',
                             ('/tools/python', 'program.py', 'image.sof'),
                             ('jtag:serial-1',), ('replace volatile FPGA image',),
                             120, 'finish-active', ('image.sof',), ('program.py',),
                             ('/vendor/programmer',))
        self.registry = {self.action.id: self.action}
        self.ids = [self.action.id]
        self.facts = dict(campaign_id='campaign-1',
                          device=dict(device='device-1', cable='serial-1', chain='1:device-1'),
                          images={'image.sof': '1' * 64},
                          tools={'/tools/python': '2' * 64, '/vendor/programmer': '3' * 64},
                          inputs={'program.py': '4' * 64}, ownership={'jtag:serial-1': 'free'})

    def plan(self, **facts):
        return preview(self.registry, self.ids, **(self.facts | facts))

    def test_exact_plan_and_detached_canonical_json(self):
        approved = self.plan()
        self.assertEqual(approved['kind'], 'physical')
        self.assertEqual(approved['resources'], ['jtag:serial-1'])
        self.assertEqual(approved['actions'][0]['safe_cancel'], 'finish-active')
        fresh = validate_approval(approved, self.registry, self.ids, **self.facts)
        self.assertEqual(approved, fresh)
        reordered = dict(reversed(list(self.facts.items())))
        self.assertEqual(approved, preview(self.registry, self.ids, **reordered))
        self.facts['device']['cable'] = 'different'
        self.assertEqual(approved['device']['cable'], 'serial-1')

    def test_device_hash_campaign_and_action_drift_require_new_approval(self):
        approved = self.plan()
        mutations = [('campaign_id', 'campaign-2')]
        for field in ('device', 'images', 'tools', 'inputs'):
            for key in self.facts[field]:
                changed = self.facts[field] | {key: 'changed' if field == 'device' else 'a' * 64}
                mutations.append((field, changed))
        for field, value in mutations:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate_approval(approved, self.registry, self.ids, **(self.facts | {field: value}))
        for field, value in (('argv', ('/tools/python', 'different.py')),
                             ('effects', ('new disruption',)), ('timeout', 60),
                             ('safe_cancel', 'safe-boundary'), ('owner', 'other')):
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_approval(approved, {self.action.id: replace(self.action, **{field: value})},
                                  self.ids, **self.facts)

    def test_order_and_unknown_duplicate_or_substituted_actions(self):
        second = replace(self.action, id='board:inspect', argv=('/tools/python', 'inspect.py'),
                         safe_cancel='safe-boundary')
        registry = self.registry | {second.id: second}
        ids = [self.action.id, second.id]
        approved = preview(registry, ids, **self.facts)
        self.assertEqual(approved['resources'], ['jtag:serial-1'])
        with self.assertRaises(ValueError):
            validate_approval(approved, registry, ids[::-1], **self.facts)
        for bad in ([], ['unknown'], [self.action.id] * 2, 'sh -c arbitrary'):
            with self.subTest(ids=bad), self.assertRaises(ValueError):
                preview(registry, bad, **self.facts)
        tampered = copy.deepcopy(approved)
        tampered['actions'][0]['argv'] = ['sh', '-c', 'unregistered command']
        payload = {key: value for key, value in tampered.items() if key != 'digest'}
        tampered['digest'] = hashlib.sha256(json.dumps(payload, sort_keys=True,
                                                      separators=(',', ':')).encode()).hexdigest()
        with self.assertRaises(ValueError):
            validate_approval(tampered, registry, ids, **self.facts)

    def test_busy_or_unknown_at_launch_and_execution_never_admitted(self):
        free = self.plan()
        for status in ('busy', 'unknown'):
            facts = self.facts | {'ownership': {'jtag:serial-1': status}}
            visible = preview(self.registry, self.ids, **facts)
            self.assertEqual(visible['ownership']['jtag:serial-1'], status)
            for approved in (free, visible):
                with self.subTest(status=status), self.assertRaises(ValueError):
                    validate_approval(approved, self.registry, self.ids, **facts)
            with self.assertRaises(ValueError):
                validate_approval(visible, self.registry, self.ids, **self.facts)

    def test_missing_malformed_inputs_and_identity_fail_closed(self):
        invalid = [('campaign_id', ''), ('device', {}), ('ownership', {}),
                   ('ownership', {'jtag:serial-1': None})]
        for field in ('images', 'tools', 'inputs'):
            invalid.append((field, {}))
            for digest in (None, '', 'a' * 63, 'G' * 64, float('nan')):
                invalid.append((field, {key: digest for key in self.facts[field]}))
        for key in self.facts['device']:
            invalid.append(('device', self.facts['device'] | {key: ''}))
        for field, value in invalid:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                self.plan(**{field: value})

    def test_conditional_launch_binds_intent_but_requires_fresh_ownership(self):
        approved = self.plan(ownership={'jtag:serial-1': 'unobserved'})
        self.assertEqual(approved['digest'], self.plan()['digest'])
        self.assertNotEqual(approved['observation_digest'], self.plan()['observation_digest'])
        current = validate_approval(approved, self.registry, self.ids, **self.facts)
        self.assertEqual(current['ownership'], {'jtag:serial-1': 'free'})
        for status in ('unobserved', 'unknown', 'busy'):
            with self.subTest(status=status), self.assertRaises(ValueError):
                validate_approval(approved, self.registry, self.ids,
                                  **(self.facts | {'ownership': {'jtag:serial-1': status}}))
        corrupted = copy.deepcopy(approved)
        corrupted['ownership']['jtag:serial-1'] = 'free'
        with self.assertRaises(ValueError):
            validate_approval(corrupted, self.registry, self.ids, **self.facts)

    def test_invalid_descriptors_and_nonfinite_bounds(self):
        invalid = [('timeout', value) for value in (True, None, 0, -1, float('nan'), float('inf'), 10 ** 1000)]
        invalid += [('argv', 'sh -c command'), ('argv', ()), ('argv', ('tool\x00',)),
                    ('resources', ()), ('resources', ('same', 'same')), ('effects', ()),
                    ('safe_cancel', True), ('safe_cancel', 'kill'), ('owner', ''), ('spec', '')]
        for field, value in invalid:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                preview({self.action.id: replace(self.action, **{field: value})}, self.ids, **self.facts)
        for registry in ({'wrong-id': self.action}, {self.action.id: {'argv': ['tool']}}):
            with self.assertRaises(ValueError):
                preview(registry, self.ids, **self.facts)

    def test_missing_or_corrupt_stored_approval(self):
        valid = self.plan()
        for bad in (None, {}, valid | {'digest': '0' * 64}, valid | {'extra': 'value'},
                    valid | {'actions': [float('nan')]}):
            with self.subTest(approval=bad), self.assertRaises(ValueError):
                validate_approval(bad, self.registry, self.ids, **self.facts)


if __name__ == '__main__':
    unittest.main()
