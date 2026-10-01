"""Validate the historical #90 Linux profile migration without compiling HDL.

This checks source tokens at the pinned #90 merge commit against its baseline,
not behavioral or synthesis equivalence and not the current working tree. Both
commits must be available locally; no fetch, external source, or compiler is
invoked. Later style refactors (#96) are covered by their own checks.
"""
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[3]
MAP = ROOT / 'src/nand2linux/cfg/rtl_migration.json'
# Merge commit of #90: the last tree the mechanical map describes exactly.
MIGRATED_COMMIT = '5575335493149d1834be162a7f78703bd45e4e23'
LEX = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|[A-Za-z_$][\w$]*|\s+|.', re.S)


def tokens(source):
    return [m[0] for m in LEX.finditer(source)
            if not m[0].isspace() and not m[0].startswith(('//', '/*'))]


def mapped_source(source, mapping, profile):
    for row in mapping['files']:
        source = source.replace(row['old'], row['new'])
    for old, new in mapping.get('common_paths', {}).items():
        source = source.replace(old, new)
    names = mapping['cached_identifiers'] if profile == 'cached' else {}
    return ''.join(names.get(m[0], m[0]) for m in LEX.finditer(source))


def validate_map(mapping):
    old, new = set(), set()
    for row in mapping['files']:
        if row['old'] in old or row['new'] in new:
            raise ValueError('duplicate source or destination')
        old.add(row['old']); new.add(row['new'])
        path = Path(row['new'])
        if path.parent.as_posix() != 'src/nand2linux/rtl' or not path.name.startswith('n2l_'):
            raise ValueError('destination is not flat/prefixed')
        if row['profile'] not in ('cached', 'retained'):
            raise ValueError('unknown profile')
        if row['profile'] == 'cached' and not path.name.startswith('n2l_cached_'):
            raise ValueError('cached identity lost')
        if row['profile'] == 'retained' and row['symbols'] != {s:s for s in row['symbols']}:
            raise ValueError('retained symbol changed')
    return new


def expand_nba(source):
    """Expand only the centrally specified assignment macro for token checking."""
    matches = list(LEX.finditer(source))
    edits = []
    for index, token in enumerate(matches):
        if token[0] != 'N2A_NBA' or index == 0 or matches[index-1][0] != '`':
            continue
        j = index + 1
        while matches[j][0].isspace():
            j += 1
        if matches[j][0] != '(':
            raise ValueError('malformed NBA invocation')
        begin = matches[j].end()
        depth, comma = 1, None
        j += 1
        while j < len(matches):
            value = matches[j][0]
            if value in ('(', '[', '{'):
                depth += 1
            elif value in (')', ']', '}'):
                depth -= 1
            if value == ',' and depth == 1:
                if comma is not None:
                    raise ValueError('too many NBA arguments')
                comma = matches[j]
            if depth == 0:
                break
            j += 1
        if depth != 0 or comma is None:
            raise ValueError('malformed NBA arguments')
        q = source[begin:comma.start()]
        d = source[comma.end():matches[j].start()]
        # Extra concatenation grouping protects commas in macro arguments.
        if d.strip().startswith('({') and d.strip().endswith('})'):
            d = d.strip()[1:-1]
        edits.append((matches[index-1].start(), matches[j].end(), q+' <= '+d))
    for start, end, value in reversed(edits):
        source = source[:start] + value + source[end:]
    return source


def compare(before, after, mapping, profile):
    expected = mapped_source(before, mapping, profile)
    after = expand_nba(after)
    header = '`include "src/common/rtl/macros.vh"\n'
    if header not in expected and after.startswith(header):
        after = after[len(header):]
    if tokens(expected) != tokens(after):
        raise ValueError('non-mechanical token change')


def macro_definitions(source, root, predefined=(), commit=None):
    """Read this header subset: object/function defines, includes and if guards.

    Included headers come from `commit` when given (the pinned historical
    tree), otherwise from the working tree. This verifies bodies/formals/
    dependencies, not a full HDL preprocessor.
    """
    definitions = {name: (None, '') for name in predefined}

    def include_text(path):
        if commit is None:
            return (root/path).read_text()
        return show(commit, path, root).decode()

    def read(text):
        active, stack = True, []
        for line in text.replace('\\\n', '').splitlines():
            line = line.strip()
            guard = re.match(r'`(ifdef|ifndef)\s+(\w+)', line)
            if guard:
                condition = guard[2] in definitions
                if guard[1] == 'ifndef':
                    condition = not condition
                stack.append((active, condition))
                active = active and condition
            elif line.startswith('`else'):
                parent, condition = stack[-1]
                active = parent and not condition
            elif line.startswith('`endif'):
                active, _ = stack.pop()
            elif active:
                include = re.match(r'`include\s+"([^"]+)"', line)
                define = re.match(r'`define\s+(\w+)(\([^)]*\))?(.*)', line)
                if include:
                    read(include_text(include[1]))
                elif define:
                    arguments = None if define[2] is None else tuple(x.strip() for x in define[2][1:-1].split(','))
                    definitions[define[1]] = (arguments, define[3].strip())
        if stack:
            raise ValueError('unbalanced header guards')
    read(source)
    return definitions


def legacy_alias_table(header_text):
    """Alias -> central macro, read from each thin adapter of the pinned legacy header.

    Every function-like define must be exactly one call of a central macro with
    the same formals; the header's include-guard object define is skipped.
    Fail closed on any other shape or count.
    """
    aliases = {}
    for name, formals, body in re.findall(r'`define\s+(\w+)(\([^)]*\))?[ \t]*([^\n]*)', header_text):
        if not formals:
            continue
        call = re.fullmatch(r'`(\w+)\((.*)\)\s*', body)
        if not call or call[2].replace(' ', '') != formals[1:-1].replace(' ', ''):
            raise ValueError('non-thin legacy adapter: ' + name)
        aliases[name] = call[1]
    if len(aliases) != 12 or len(set(aliases.values())) != 12:
        raise ValueError('unexpected legacy adapter table: ' + repr(sorted(aliases)))
    return aliases


def guard_names(root, commit):
    """The conditional-inclusion switches of the pinned common headers: exactly two."""
    names = set()
    for path in ('src/common/rtl/macros.vh', 'src/common/rtl/assertion_macros.vh'):
        try:
            text = show(commit, path, root).decode()
        except subprocess.CalledProcessError as error:
            raise ValueError(f'pinned header missing at {commit[:8]}: {path}; unexpected header guard names') from error
        objects = set(re.findall(r'`define\s+(\w+)\s*$', text, flags=re.M))
        names |= set(re.findall(r'`(?:ifdef|ifndef)\s+(\w+)', text)) - objects
    if len(names) != 2 or 'SYNTHESIS' not in names:
        raise ValueError('unexpected header guard names: ' + repr(sorted(names)))
    return 'SYNTHESIS', (names - {'SYNTHESIS'}).pop()


def compare_legacy_header(before, after, root=ROOT, commit=MIGRATED_COMMIT):
    """Compare the #90 thin legacy header with its baseline at the pinned commit.

    Both headers and the common headers they include are read at that commit,
    so later common changes (#94 canonical names, diagnostic labels) do not
    alter this historical result. The legacy names and the historical
    assertion-disable switch are derived from the pinned headers themselves,
    never spelled in this tool.
    """
    aliases = legacy_alias_table(after)
    reverse = {value: key for key, value in aliases.items()}
    synthesis, disable_switch = guard_names(root, commit)
    for flags in ((), (synthesis,), (disable_switch,), (synthesis, disable_switch)):
        old = macro_definitions(before, root, flags, mapping_commit(root))
        new = macro_definitions(after, root, flags, commit)
        for name, central in aliases.items():
            args, body = old[name]
            new_args, adapter = new[name]
            expected_adapter = '`'+central+'('+', '.join(args)+')'
            if new_args != args or tokens(adapter) != tokens(expected_adapter):
                raise ValueError('non-thin legacy adapter: '+name)
            central_args, central_body = new[central]
            normalized = re.sub(r'`(\w+)', lambda m:'`'+reverse.get(m[1], m[1]), central_body)
            if args != central_args or tokens(body) != tokens(normalized):
                raise ValueError('changed compatible macro body: '+name)
        # The private history dependency must be the exact original reset flop.
        if disable_switch not in flags:
            history = reverse['N2A_COMPAT_DFF_RST'] if 'N2A_COMPAT_DFF_RST' in reverse else None
            if history is None:
                raise ValueError('history flop adapter missing')
            args, body = new['N2A_COMPAT_DFF_RST']
            if args != old[history][0] or tokens(body) != tokens(old[history][1]):
                raise ValueError('changed assertion history sampling')


def mapping_commit(root=ROOT):
    return json.loads((root/'src/nand2linux/cfg/rtl_migration.json').read_text())['base_commit']


def show(commit, path, root=ROOT):
    return subprocess.check_output(['git', 'show', commit+':'+path], cwd=root)


def validate(root=ROOT, mapping=None, commit=MIGRATED_COMMIT):
    mapping = mapping or json.loads(MAP.read_text())
    expected = validate_map(mapping)
    listing = subprocess.check_output(
        ['git', 'ls-tree', '-r', '--name-only', commit, 'src/nand2linux/rtl'], cwd=root).decode()
    actual = {p for p in listing.split() if p.endswith(('.sv', '.svh', '.vh'))}
    if actual != expected:
        raise ValueError('missing or unmapped HDL: ' + repr(actual ^ expected))
    for row in mapping['files']:
        before = show(mapping['base_commit'], row['old'], root)
        if hashlib.sha256(before).hexdigest() != row['sha256']:
            raise ValueError('baseline hash mismatch: ' + row['old'])
        after = show(commit, row['new'], root).decode()
        if row['new'].endswith('/n2l_cached_macros.svh'):   # historical #90 basename; this validator reads pinned commits only
            compare_legacy_header(before.decode(), after, root)
        else:
            compare(before.decode(), after, mapping, row['profile'])
    return {'status':'PASS_MECHANICAL_TOKENS', 'files':len(expected), 'base':mapping['base_commit'],
            'migrated':commit}


def historical_bytes(path, root=ROOT):
    """Read old evidence at its recorded baseline, never as current-run proof."""
    mapping = json.loads((root / 'src/nand2linux/cfg/rtl_migration.json').read_text())
    return subprocess.check_output(['git', 'show', mapping['base_commit']+':'+path], cwd=root)


if __name__ == '__main__':
    print(json.dumps(validate(), sort_keys=True))
