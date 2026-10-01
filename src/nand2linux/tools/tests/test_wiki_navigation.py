"""Navigation/authority regression for the nand2linux documentation (#102 E3 review finding).

The current product entry points must assign authority to the canonical platform contracts, every link into
a `history/` directory from those entry points must be qualified as historical/retained in its paragraph, the
canonical pages must not describe the retired names or a second profile, and every history page must open
with its relocation banner. Links are resolved against the checked-in tree.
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
RETAINED_BOARD_PAGES = ('wiki/src/nand2linux/fpga/HAS.md', 'wiki/src/nand2linux/fpga/MAS.md', 'wiki/src/nand2linux/fpga/DV.md')
LINK_RE = re.compile(r'(?<!\!)\[([^\]]*)\]\(([^)\s]+)\)')
QUALIFIER_RE = re.compile(r'historical|retained|history record', re.I)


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
    def test_entry_points_qualify_every_history_link_and_name_the_canonical_platform(self):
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
                        if '/history/' in target:
                            self.assertRegex(para, QUALIFIER_RE, f'{rel}:{start}: link into history/ without a historical/retained qualifier in its paragraph')
            if rel != 'tools/README.md' and rel != 'wiki/README.md':
                self.assertIn(CANONICAL_HAS, targets, f'{rel}: current entry must link the canonical platform HAS')

    def test_canonical_index_does_not_assign_the_board_to_the_retained_pages(self):
        text = (WIKI / 'README.md').read_text()
        for start, para in paragraphs(text):
            links = [resolve('wiki/src/nand2linux/README.md', m.group(2)) for m in LINK_RE.finditer(para)]
            if any(l in RETAINED_BOARD_PAGES for l in links):
                self.assertRegex(para, r'retained', f'index paragraph at line {start} links the retained board pages without saying so')
                self.assertNotRegex(para, r'\bown the (canonical )?board\b')

    def test_canonical_pages_describe_one_implementation(self):
        for rel in CANONICAL_PAGES:
            text = (ROOT / rel).read_text()
            if rel.endswith('rtl-layout.md'):
                text = text.split('\n## Historical', 1)[0]   # the historical mechanical map records the old names
            with self.subTest(page=rel):
                for i, line in enumerate(text.split('\n'), 1):
                    if 'n2l_cached_' in line and '`n2l_cached_`' not in line:
                        self.fail(f'{rel}:{i}: retired module name in canonical prose: {line.strip()[:80]}')
                    for token in ('sw/cached/', 'fpga/cached/', 'cached_boot.py'):
                        if token in line and 'pre-E1' not in line and 'history' not in line.lower():
                            self.fail(f'{rel}:{i}: retired path in canonical prose: {token}')
                self.assertNotIn('remains a separate profile', text)
        has = (ROOT / CANONICAL_HAS).read_text()
        self.assertIn('src/nand2linux/dv/retained/', has)
        self.assertIn('`n2l_` implementation', has)

    def test_history_pages_open_with_the_relocation_banner(self):
        pages = sorted((WIKI / 'history').rglob('*.md')) + sorted((ROOT / 'wiki/tools/history').rglob('*.md'))
        self.assertGreaterEqual(len(pages), 14)
        for page in pages:
            lines = page.read_text().split('\n')
            with self.subTest(page=page.relative_to(ROOT).as_posix()):
                self.assertTrue(lines[0].startswith('# '))
                self.assertTrue(lines[2].startswith('> **Historical record (#102 E3).**'), lines[2][:60])
        for page in RETAINED_BOARD_PAGES:
            lines = (ROOT / page).read_text().split('\n')
            self.assertTrue(lines[2].startswith('> **Retained board page'), page)


if __name__ == '__main__':
    unittest.main()
