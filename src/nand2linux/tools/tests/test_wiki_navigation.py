"""Navigation/authority regression for the nand2linux documentation.

The current product entry points must resolve every relative link and assign authority to the canonical
platform contracts, and the canonical pages must describe the single `n2l_` implementation (no
`n2l_cached_` module names, no second profile, no `cached` source paths). Links are resolved against the
checked-in tree.
"""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
WIKI = ROOT / 'wiki/src/nand2linux'
CANONICAL_HAS = 'wiki/src/nand2linux/platform/HAS.md'
ENTRY_POINTS = ('src/nand2linux/README.md', 'wiki/src/nand2linux/README.md', 'wiki/README.md',
                'wiki/project/architecture.md', 'wiki/src/riscv/ownership.md', 'tools/README.md')
CANONICAL_PAGES = ('wiki/src/nand2linux/platform/HAS.md', 'wiki/src/nand2linux/platform/MAS.md',
                   'wiki/src/nand2linux/platform/DV.md', 'wiki/src/nand2linux/fpga/QUARTUS_WARNINGS.md',
                   'wiki/src/nand2linux/README.md', 'wiki/src/nand2linux/rtl-layout.md')
LINK_RE = re.compile(r'(?<!\!)\[([^\]]*)\]\(([^)\s]+)\)')


def resolve(file_rel, link):
    target = link.split('#', 1)[0]
    if not target or re.match(r'^[a-z]+:', link):
        return None
    parts = []
    for part in (Path(file_rel).parent / target).as_posix().split('/'):
        if part == '..':
            parts.pop()
        elif part not in ('', '.'):
            parts.append(part)
    return '/'.join(parts)


def paragraphs(text):
    block, start = [], 1
    for i, line in enumerate(text.split('\n'), 1):
        if line.strip():
            if not block:
                start = i
            block.append(line)
        elif block:
            yield start, '\n'.join(block)
            block = []
    if block:
        yield start, '\n'.join(block)


class NavigationAuthorityTests(unittest.TestCase):
    def test_entry_points_resolve_links_and_name_the_canonical_platform(self):
        for rel in ENTRY_POINTS:
            text = (ROOT / rel).read_text()
            targets = [resolve(rel, m.group(2)) for m in LINK_RE.finditer(text)]
            for start, para in paragraphs(text):
                for m in LINK_RE.finditer(para):
                    target = resolve(rel, m.group(2))
                    if target is None:
                        continue   # URL or in-page anchor
                    with self.subTest(file=rel, line=start, link=m.group(2)):
                        self.assertTrue((ROOT / target).exists(), f'{rel}: unresolved link {m.group(2)}')
            if rel != 'tools/README.md' and rel != 'wiki/README.md':
                self.assertIn(CANONICAL_HAS, targets, f'{rel}: current entry must link the canonical platform HAS')

    def test_canonical_pages_describe_one_implementation(self):
        for rel in CANONICAL_PAGES:
            text = (ROOT / rel).read_text()
            with self.subTest(page=rel):
                for i, line in enumerate(text.split('\n'), 1):
                    if 'n2l_cached_' in line and '`n2l_cached_`' not in line:
                        self.fail(f'{rel}:{i}: n2l_cached_ module name in canonical prose: {line.strip()[:80]}')
                    for token in ('sw/cached/', 'fpga/cached/', 'cached_boot.py'):
                        if token in line:
                            self.fail(f'{rel}:{i}: nonexistent cached path in canonical prose: {token}')
                self.assertNotIn('remains a separate profile', text)
        has = (ROOT / CANONICAL_HAS).read_text()
        self.assertIn('`n2l_` implementation', has)

    def test_no_history_archive_trees(self):
        self.assertFalse((WIKI / 'history').exists())
        self.assertFalse((ROOT / 'wiki/tools/history').exists())


if __name__ == '__main__':
    unittest.main()
