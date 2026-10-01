"""Exact issue88 provenance-line substitution, not a comment-normalizing waiver."""
import hashlib
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[4]
PKG = 'src/nand2linux/rtl/core/n2l_pkg.sv'
# #167 (shared host window): line 18 now names the #167 map digest (NEW_MAP, the
# description-only 7d225ac9 revision); OLD_MAP is the #88 pin
# it replaced (memory_map_pin.json previous_sha256). OLD_PKG is the current package with OLD_MAP
# substituted back on line 18, so the same-length single-occurrence property stays exact.
OLD_PKG = 'c9b5c41eedfe853bd9acae1e70c881ac4433bd3b0658b8d2dbc0988f0ed16be1'
NEW_PKG = '406ba7ee8e11a595779a4ab108f3ab7376b0a161145f79cdb67669b51ee438d5'
OLD_MAP = b'e09820300ca42cd4131bca2e607c81b6763bee5403df9d7c6296744c3411d1d3'
NEW_MAP = b'7d225ac94f624fe44bbe8aa66b8305bb56a6d45ef87acb64db8465d013c18c01'


def check_substitution(data):
    assert hashlib.sha256(data).hexdigest() == NEW_PKG
    assert data.count(NEW_MAP) == 1 and OLD_MAP not in data
    offset = data.index(NEW_MAP)
    assert data[:offset].count(b'\n') == 17
    assert data.splitlines()[17].lstrip().startswith(b'// Transferred upstream-generated values')
    old = data[:offset]+OLD_MAP+data[offset+len(NEW_MAP):]
    assert len(old) == len(data)
    assert [i for i,b in enumerate(old) if b == 10] == [i for i,b in enumerate(data) if b == 10]
    assert hashlib.sha256(old).hexdigest() == OLD_PKG


class MapProvenance(unittest.TestCase):
    def test_exact_same_length_line18_substitution(self):
        check_substitution((ROOT/PKG).read_bytes())

    def test_other_comments_tokens_lines_duplicates_and_old_bytes_rejected(self):
        data = (ROOT/PKG).read_bytes()
        for bad in (data+b'// harmless?\n', data.replace(b'RV_XLEN = 32', b'RV_XLEN = 31'),
                    data.replace(b'\n', b'\r\n', 1), data.replace(NEW_MAP, OLD_MAP),
                    data.replace(NEW_MAP, NEW_MAP+NEW_MAP), data.replace(NEW_MAP, b'0'*64)):
            with self.subTest(sha=hashlib.sha256(bad).hexdigest()):
                with self.assertRaises(AssertionError): check_substitution(bad)
