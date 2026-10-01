import sqlite3
from types import SimpleNamespace
import unittest

from tools.build import campaign_resources as resources


class ResourceTests(unittest.TestCase):
    def test_legacy_automated_campaigns_keep_cpu_hold(self):
        self.assertEqual(resources.resources({}), frozenset(('host:cpu',)))

    def test_physical_hold_does_not_block_unrelated_cpu(self):
        device = resources.resources(dict(kind='physical', resources=['jtag:board1', 'uart:COM7']))
        self.assertFalse(resources.conflicts(device, resources.resources({})))
        self.assertTrue(resources.conflicts(device, frozenset(('uart:COM7',))))
        self.assertFalse(resources.conflicts(device, frozenset(('jtag:board2',))))

    def test_unknown_physical_identity_holds_everything(self):
        for declared in (None, [], '', [''], [' uart:COM7'], [None],
                         ['uart:COM7\0'], ['uart:COM7\x85'], ['uart:'], ['unnamespaced']):
            with self.subTest(declared=declared):
                held = resources.resources(dict(kind='physical', resources=declared))
                self.assertTrue(resources.conflicts(held, frozenset(('host:cpu',))))

    def test_invalid_explicit_kind_does_not_become_legacy_cpu(self):
        for kind in (None, '', 'physcial', 1):
            held = resources.resources(dict(kind=kind, resources=['uart:COM7']))
            self.assertTrue(resources.conflicts(held, frozenset(('uart:COM7',))))

    def test_persistent_hold_lookup_does_not_change_evidence(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        db.execute('CREATE TABLE campaigns(id TEXT,preview TEXT,hold INTEGER)')
        db.executemany('INSERT INTO campaigns VALUES(?,?,?)', [
            ('device', '{"kind":"physical","resources":["uart:COM7"]}', 1),
            ('done', '{}', 0),
        ])
        store = SimpleNamespace(db=db)
        before = [tuple(row) for row in db.execute('SELECT * FROM campaigns')]
        self.assertEqual(resources.held_campaigns(store, frozenset(('host:cpu',))), [])
        self.assertEqual(resources.held_campaigns(store, frozenset(('uart:COM7',))), ['device'])
        self.assertEqual(before, [tuple(row) for row in db.execute('SELECT * FROM campaigns')])


if __name__ == '__main__':
    unittest.main()
