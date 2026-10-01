"""The #102 consolidation map is a tracked inventory, not prose: every row must agree with the tree.

Checked here, offline: schema and disposition vocabulary; every listed path is present at
exactly one of its allowed locations for its disposition (pending or done, never both, never
neither); retired product RTL has an interim path under the verification-only retained tree;
no #87-owned path carries a #102 disposition other than keep; every registry target row names
a target that exists in its registry or has an obligation row whose status permits deletion;
every retire target has an obligation row; covered rows cite hashed evidence; canonical `to`
paths carry no cached qualifier. The map never authorises deletion by itself.
"""
import copy
import hashlib
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
MAP = ROOT / 'src/nand2linux/cfg/consolidation_map.json'
DISPOSITIONS = {'canonical', 'retire', 'retire-in-rebuild', 'port', 'keep', 'history', 'rewrite', 'merge', 'regenerate'}
DELETABLE = {'covered', 'covered (witnessed at 43d2b57)', 'covered-by-design', 'superseded-interface'}
OBLIGATION_STATUSES = DELETABLE | {'partially covered', 'PENDING', 'PENDING (surviving invariant)',
                                   'PENDING (N2L1 part) / superseded-interface (N2A1 certificate part)', 'keep'}


def exists(rel):
    return (ROOT / rel).exists()


def check_retirement(record):
    """Immutable reviewed C4 set; the map is the sole path/hash inventory."""
    assert record['source_commit'] == '2c7faf110bf2ee6ff01d73cad474224c4fb8f06c'
    encoded = json.dumps(record['files'], sort_keys=True, separators=(',', ':')).encode()
    assert hashlib.sha256(encoded).hexdigest() == 'c56b5997b1f60ed0ff2cb79fb07e010ec14441438d873cf6b412103ac47d9c16'
    assert len(record['files']) == 115  # 114 approved paths plus recipe-inventory rewrite
    extra = record['additional_main_removals']
    encoded = json.dumps(extra, sort_keys=True, separators=(',', ':')).encode()
    assert hashlib.sha256(encoded).hexdigest() == '9ca9e7fde91d28b6641b328f9fecf3e3b349ea434c6dcc95b997c8a60f40af57'


def evidence_identity_valid(ev):
    """Metadata syntax only; raw-file authentication remains an execution audit."""
    return (isinstance(ev, dict)
            and isinstance(ev.get('path'), str) and bool(ev['path'].strip())
            and isinstance(ev.get('note'), str) and bool(ev['note'].strip())
            and isinstance(ev.get('sha256'), str)
            and re.fullmatch(r'[0-9a-f]{64}', ev['sha256']) is not None
            and isinstance(ev.get('commit'), str)
            and re.fullmatch(r'[0-9a-f]{7,40}', ev['commit']) is not None)


def check_reset_evidence(row):
    """C4 metadata boundary only; raw authentication belongs to execution review."""
    assert row['target']=='n2l_board_clock_reset' and row['status']=='covered'
    evidence=row['retained_evidence']
    assert all(evidence_identity_valid(e) for e in evidence)
    matches=[e for e in evidence if e['path'].endswith('slot102resetsyncbehavior01/result.json')]
    assert len(matches)==1
    assert matches[0]['commit']=='aa2b7efa41c208049917a7543e9f44e56a591bf7'
    assert matches[0]['sha256']=='329926dc3bbb99f3507079a8938f4afbd4da0e81f818e5e8394ca51c3b55803a'
    assert any(e['sha256']=='04350bc8ed87a642eae0c0ee7593edf2d5b14052dff7576f1133fa93ad658524' for e in evidence)
    assert 'XML-copy discrepancy remains unresolved' in row['canonical_successor']
    assert 'not physical reset, analog PLL loss/recovery, metastability or a new whole-SoC reset proof' in row['canonical_successor']
    assert 'not standalone deletion authority' in row['dependency_before_deletion']


class ConsolidationMapTests(unittest.TestCase):
    def test_retirement_inventory_is_exact_reviewed_set(self):
        record = self.m['retired_at_c4']
        check_retirement(record)
        for path in (*record['files'], *record['additional_main_removals']['files']):
            self.assertFalse(exists(path), path)
        for kind in ('extra', 'hash', 'drop'):
            bad = copy.deepcopy(record)
            key = next(iter(bad['files']))
            if kind == 'extra':
                bad['files']['src/nand2linux/rtl/core/n2l_cpu.sv'] = '0' * 64
            elif kind == 'hash':
                bad['files'][key] = '0' * 64
            else:
                del bad['files'][key]
            with self.assertRaises(AssertionError):
                check_retirement(bad)
        for kind in ('extra', 'hash', 'drop', 'baseline'):
            bad = copy.deepcopy(record)
            extra = bad['additional_main_removals']
            key = next(iter(extra['files']))
            if kind == 'extra':
                extra['files']['bin/n2l_linux'] = '0' * 64
            elif kind == 'hash':
                extra['files'][key] = '0' * 64
            elif kind == 'baseline':
                extra['source_commit'] = '0' * 40
            else:
                del extra['files'][key]
            with self.assertRaises(AssertionError):
                check_retirement(bad)

    def test_reset_qualification_preserves_execution_and_limits(self):
        row=next(r for r in self.m['obligations'] if r['target']=='n2l_board_clock_reset')
        check_reset_evidence(row)
        mutations=[lambda r:r.update(status='partially covered'),
            lambda r:r['retained_evidence'].pop(1),
            lambda r:r['retained_evidence'][1].update(commit='19cd65e'),
            lambda r:r['retained_evidence'][1].update(sha256='0'*64),
            lambda r:r['retained_evidence'].pop(0),
            lambda r:r.update(canonical_successor='all reset requirements passed'),
            lambda r:r.update(dependency_before_deletion='delete now')]
        for mutate in mutations:
            bad=copy.deepcopy(row);mutate(bad)
            with self.assertRaises(AssertionError):check_reset_evidence(bad)

    def test_c6_software_evidence_is_scoped_to_executed_head(self):
        row=next(r for r in self.m['steps'] if r['id']=='C6')
        evidence=row['retained_evidence']
        self.assertEqual(len(evidence),2)
        self.assertTrue(all(evidence_identity_valid(r) for r in evidence))
        self.assertEqual({r['commit'] for r in evidence},{'1095fa024f77d377ff7e04b4098be7e966dfef85'})
        self.assertIn('Linux driver',row['description'])
        self.assertIn('Independent C4',row['gate'])

    @classmethod
    def setUpClass(cls):
        cls.m = json.loads(MAP.read_text())
        cls.files = cls.m['files']
        cls.by_path = {e['path']: e for e in cls.files}

    def test_schema_and_vocabulary(self):
        m = self.m
        self.assertEqual(m['schema'], 'n2l.consolidation-map.v1')
        self.assertEqual(m['issue'], 102)
        for key in ('owner_decision', 'reconciled_at', 'rule', 'dispositions', 'steps', 'excluded_paths', 'files',
                    'registry_targets', 'external_references', 'obligations'):
            self.assertIn(key, m)
        self.assertEqual(set(m['dispositions']), DISPOSITIONS)
        self.assertEqual({e['disposition'] for e in self.files} - DISPOSITIONS, set())
        self.assertEqual(len(self.by_path), len(self.files), 'duplicate path rows')
        self.assertEqual([s['id'] for s in m['steps']], ['R0', 'C5', 'C3', 'C4', 'G2', 'G3', 'G5', 'C6', 'C8', 'C10'])
        for s in m['steps']:
            self.assertTrue(s['description'] and s['gate'], s['id'])
        self.assertIn('REQUIRED', ''.join(s['description'] for s in m['steps'] if s['id'] in ('G2', 'G3', 'G5', 'C8')))

    def _destination_is_a_retiring_row(self, to):
        """A canonical `to` may currently hold the retained file of another row that is itself
        slated for retire/rewrite/port/merge: the collision is resolved by R0 (RTL) or by the
        retiring row's own step, never by overwriting."""
        other = self.by_path.get(to)
        if other is None:
            return False
        if other['disposition'] == 'history':
            return bool(other['to']) and other['to'] != other['path']   # recorded page moving to history/
        return other['disposition'] in ('retire', 'rewrite', 'port', 'merge')

    def test_every_row_is_at_exactly_one_allowed_location(self):
        check_retirement(self.m['retired_at_c4'])
        owned = set(self.m['excluded_paths']['issue87_owned'])
        for e in self.files:
            with self.subTest(path=e['path']):
                d = e['disposition']
                here = exists(e['path'])
                if d in ('keep', 'history', 'rewrite', 'regenerate', 'merge'):
                    if e.get('owner') == 'issue87' or e['path'] in owned:
                        continue   # #87-owned; present only on the #87 branch
                    # the file exists until its own step (merge/regenerate) replaces it in place
                    self.assertTrue(here or (e['to'] and exists(e['to'])), 'missing')
                elif d in ('canonical', 'retire-in-rebuild') or (d == 'port' and e['to'] and e['to'] != e['path']):
                    self.assertTrue(e['to'], 'canonical row without a destination')
                    if e['to'] == e['path']:
                        self.assertTrue(here, 'in-place canonical file missing')
                        continue
                    there = exists(e['to'])
                    if here and there:
                        self.assertTrue(self._destination_is_a_retiring_row(e['to']),
                                        f'destination {e["to"]} occupied by a file that is not a retiring row')
                    else:
                        self.assertTrue(here != there, 'neither the pending nor the done location exists')
                elif d == 'port':
                    self.assertTrue(here, 'ported oracle must stay')
                elif d == 'retire':
                    resolved = e.get('interim', e['path'])
                    if resolved in self.m.get('retired_at_c4', {}).get('files', {}):
                        self.assertFalse(exists(resolved), 'C4 retired file must not return')
                        if e.get('interim') and here:
                            owners = [c for c in self.files if c['disposition'] in ('canonical', 'retire-in-rebuild')
                                      and c['to'] == e['path'] and not exists(c['path'])]
                            self.assertEqual(len(owners), 1, 'reoccupied path must retain its canonical owner')
                        continue
                    interim = e.get('interim')
                    if e['path'].startswith('src/nand2linux/rtl/') or interim:
                        # relocated verbatim into the retained tree: product RTL at R0, or a retained DV file
                        # whose path a canonical file takes at C5 (recorded `collision`)
                        explicit = interim and (interim.startswith(('src/nand2linux/dv/retained/', 'wiki/src/nand2linux/history/'))
                                                or Path(interim).name.startswith(('retained_', 'test_retained_')))
                        self.assertTrue(explicit, 'a displaced retained file needs an explicit DV-only identity')
                        if not e['path'].startswith('src/nand2linux/rtl/'):
                            self.assertIn('collision', e)
                        self.assertIn(Path(interim).name, (Path(e['path']).name, 'retained_' + Path(e['path']).name,
                                                          Path(e['path']).name.replace('test_', 'test_retained_', 1)))
                        self.assertEqual(Path(interim).parent.name, Path(e['path']).parent.name)
                        self.assertTrue(exists(interim), 'retired RTL must live at its interim path (deletion only at C4)')
                        if here:
                            # after C5 the canonical file occupies the retired file's original path:
                            # allowed only when a canonical row's destination is exactly this path and
                            # that canonical row's own (qualified) path is gone
                            owners = [c for c in self.files if c['disposition'] in ('canonical', 'retire-in-rebuild')
                                      and c['to'] == e['path'] and not exists(c['path'])]
                            self.assertEqual(len(owners), 1, f'{e["path"]} occupied by something that is not the completed canonical rename')
                    elif e['path'] in self.m.get('retired_at_r0', {}):
                        # the retained Quartus profile's files: retired with a stated justification, no oracle
                        self.assertEqual(e.get('retired_at'), 'R0')
                        if 'reoccupied_by' in e:
                            # the canonical file of the same name took the freed path at C5: the map names its
                            # canonical row, whose own (qualified) path must be gone
                            owner = self.by_path[e['reoccupied_by']]
                            self.assertEqual((owner['disposition'], owner['to']), ('canonical', e['path']))
                            self.assertTrue(here != exists(owner['path']), 'canonical file at exactly one of its two paths')
                        else:
                            self.assertFalse(here, 'a file retired at R0 must not return')
                    else:
                        # retire rows without interim stay until C4 deletes them under their obligation row
                        self.assertTrue(here or self._deletion_permitted_for(e['path']), 'retired file missing without a deletable obligation')

    def _deletion_permitted_for(self, path):
        for row in self.m['obligations']:
            if row['test'].split('::')[0].replace('.', '/') + '.py' == path or Path(path).name in (row.get('top', '') + '.sv',):
                return row['status'] in DELETABLE
        return False

    def test_issue87_paths_are_excluded_from_every_change(self):
        owned = set(self.m['excluded_paths']['issue87_owned'])
        self.assertGreaterEqual(len(owned), 13)
        for p in owned:
            row = self.by_path.get(p)
            if row is not None:
                self.assertEqual(row['disposition'], 'keep', p)
        for e in self.files:
            if e['disposition'] != 'keep':
                self.assertNotIn(e['path'], owned)
                if e['to']:
                    self.assertNotIn(e['to'], owned)

    def test_canonical_targets_drop_the_cached_qualifier(self):
        for e in self.files:
            if e['disposition'] == 'canonical':
                with self.subTest(path=e['path']):
                    self.assertTrue(e['to'])
                    self.assertNotIn('cached', Path(e['to']).name)
                    self.assertNotIn('/cached/', e['to'])
        for t in self.m['registry_targets']:
            if t['disposition'] == 'canonical':
                self.assertNotIn('cached', t['to'], t['target'])

    def test_shared_regfile_obligation_names_its_actual_dut(self):
        row = next(r for r in self.m['obligations']
                   if r['target'] == 'n2l_shared_regfile_consumer')
        registry = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())
        target = registry['targets'][row['target']]
        fixture = ROOT / 'src/nand2linux/dv/platform/n2l_shared_regfile_consumer.sv'
        self.assertEqual(row['dut_module'], 'n2a_rv32_regfile')
        self.assertRegex(fixture.read_text(),
                         rf'\b{re.escape(row["dut_module"])}\s+shared_register_file\s*\(')
        self.assertIn('src/common/rtl/n2a_rv32_regfile.sv', target['sources'])
        self.assertNotIn('src/nand2linux/rtl/core/n2l_regfile.sv', target['sources'])
        self.assertEqual(row['status'], 'keep')
        self.assertEqual(row['retained_evidence'], [])

    def test_registry_targets_and_obligations_agree(self):
        registries = {}
        for reg in ('src/nand2linux/cfg/targets.json', 'src/nand2linux/cfg/cached/targets.json'):
            if exists(reg):
                registries[reg] = set(json.loads((ROOT / reg).read_text())['targets'])
        merged = set().union(*registries.values()) if registries else set()
        obligations = {r['target']: r for r in self.m['obligations']}
        self.assertEqual({r['status'] for r in obligations.values()} - OBLIGATION_STATUSES, set())
        for t in self.m['registry_targets']:
            with self.subTest(target=t['target']):
                present = t['target'] in merged or (t.get('to') in merged)
                if t['disposition'] in ('retire', 'port', 'keep'):
                    row = obligations.get(t['target'])
                    self.assertIsNotNone(row, 'retire/port/keep target without an obligation row')
                    if not present:
                        self.assertIn(row['status'], DELETABLE, 'target removed while its obligation is not deletable')
                else:
                    self.assertTrue(present, 'canonical target missing from every registry')
        for row in obligations.values():
            if row['status'] in DELETABLE and row['status'] != 'superseded-interface':
                if row['status'] != 'covered-by-design':
                    self.assertTrue(row['retained_evidence'], row['target'])
                    for ev in row['retained_evidence']:
                        self.assertTrue(evidence_identity_valid(ev), (row['target'], ev))

    def test_evidence_identity_rejects_malformed_metadata(self):
        valid = {'path': 'workdir/actual/result.json', 'note': 'Historical execution, not a new run',
                 'sha256': 'a' * 64, 'commit': 'b' * 40}
        self.assertTrue(evidence_identity_valid(valid))
        for field, value in (('path', ''), ('path', None), ('note', ' '),
                             ('sha256', 'a' * 63), ('sha256', 'a' * 65),
                             ('sha256', 'a' * 64 + '\n'), ('sha256', 'G' * 64),
                             ('commit', 'b' * 6), ('commit', 'b' * 41),
                             ('commit', 'b' * 40 + '\n'), ('commit', None)):
            with self.subTest(field=field, value=value):
                self.assertFalse(evidence_identity_valid({**valid, field: value}))


if __name__ == '__main__':
    unittest.main()
