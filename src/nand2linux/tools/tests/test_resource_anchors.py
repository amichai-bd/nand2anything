"""Source-only guard for `__file__`-anchored resource paths in the nand2linux Python trees.

Relocating a test module (#102 C5/E1) changes what `Path(__file__).resolve().parents[N]` names; a wrong
N reads a resource that does not exist and the cocotb test fails before any stimulus. These tests
evaluate the real expressions (not their spelling) against the checked-in tree.
"""
import ast
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
RETAINED_LOADER = 'src/nand2linux/dv/retained/fpga/test_loader.py'
RETAINED_REGISTRY = ROOT / 'src/nand2linux/cfg/targets.json'


def _parents_anchor(node):
    """N when `node` is `Path(__file__).resolve().parents[N]`, else None."""
    if not (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Attribute)
            and node.value.attr == 'parents' and isinstance(node.slice, ast.Constant)):
        return None
    call = node.value.value
    if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == 'resolve'):
        return None
    inner = call.func.value
    if not (isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name) and inner.func.id == 'Path'
            and len(inner.args) == 1 and isinstance(inner.args[0], ast.Name) and inner.args[0].id == '__file__'):
        return None
    return node.slice.value


_PATH_ATTRS = {'resolve', 'parent', 'parents'}


def _pure_path_expression(node, known):
    """True when `node` only combines known Path names, `Path(__file__)`, `.resolve()/.parent/.parents[N]`,
    string literals and `/`: evaluating it touches no file."""
    if isinstance(node, ast.Constant):
        return isinstance(node.value, (str, int))
    if isinstance(node, ast.Name):
        return node.id in known
    if isinstance(node, ast.BinOp):
        return isinstance(node.op, ast.Div) and _pure_path_expression(node.left, known) and _pure_path_expression(node.right, known)
    if isinstance(node, ast.Attribute):
        return node.attr in _PATH_ATTRS and _pure_path_expression(node.value, known)
    if isinstance(node, ast.Subscript):
        return _pure_path_expression(node.value, known) and isinstance(node.slice, ast.Constant)
    if isinstance(node, ast.Call) and not node.keywords:
        if isinstance(node.func, ast.Name):
            return node.func.id == 'Path' and all(_pure_path_expression(a, known) for a in node.args)
        return isinstance(node.func, ast.Attribute) and node.func.attr == 'resolve' and not node.args \
            and _pure_path_expression(node.func.value, known)
    return False


def _module_namespace(path, tree):
    """Evaluate the module-level `NAME = <pure path expr>` assignments with `__file__` bound to the real file."""
    namespace = {'Path': Path, '__file__': str(path)}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and _pure_path_expression(node.value, set(namespace)):
            value = eval(compile(ast.Expression(node.value), str(path), 'eval'), dict(namespace))
            if isinstance(value, Path) and value.is_absolute():
                namespace[node.targets[0].id] = value
    return namespace


class RetainedLoaderBoardPathTests(unittest.TestCase):
    def test_retired_loader_is_not_a_live_resource(self):
        self.assertFalse((ROOT / RETAINED_LOADER).exists())
        registry = json.loads(RETAINED_REGISTRY.read_text())['targets']
        self.assertFalse(any(t.get('test_module') == 'src.nand2linux.dv.retained.fpga.test_loader'
                             for t in registry.values()))


class AnchoredResourcePathTests(unittest.TestCase):
    def test_negative_path_probe_never_excludes_resource_reads(self):
        self.assertTrue(_pure_path_expression(ast.parse("ROOT / 'absent.c'", mode='eval').body, {'ROOT'}))
        for expression in ("(ROOT / 'absent.c').read_text()", "open(ROOT / 'absent.c')"):
            self.assertFalse(_pure_path_expression(ast.parse(expression, mode='eval').body, {'ROOT'}))

    def test_every_file_anchored_resource_path_exists(self):
        files = subprocess.run(['git', 'ls-files', '--', ':(glob)src/nand2linux/**/*.py', ':(glob)src/common/dv/**/*.py'],
                               cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
        self.assertTrue(all(f.endswith('.py') for f in files), files[:3])
        self.assertIn('src/nand2linux/dv/fpga/test_loader.py', files)
        checked = 0
        for rel in files:
            path = ROOT / rel
            tree = ast.parse(path.read_text(errors='replace'), rel)
            namespace = _module_namespace(path, tree)
            # explicit existence probes (`(...).exists()`, assertFalse(...) of a retired file) are not resource reads
            probed = {id(call.func.value) for call in ast.walk(tree) if isinstance(call, ast.Call)
                      and isinstance(call.func, ast.Attribute) and call.func.attr in ('exists', 'is_file', 'is_dir')}
            # A literal path used as assertNotIn(str(path), argv) is an explicit
            # negative-name probe, not a resource read. Never exclude read_text
            # or other IO calls nested in a negative assertion.
            for call in ast.walk(tree):
                if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                        and call.func.attr == 'assertNotIn' and call.args):
                    arg = call.args[0]
                    if (isinstance(arg, ast.Call) and isinstance(arg.func, ast.Name)
                            and arg.func.id == 'str' and len(arg.args) == 1
                            and _pure_path_expression(arg.args[0], set(namespace))):
                        probed.update(id(node) for node in ast.walk(arg))
            for node in ast.walk(tree):
                if id(node) in probed:
                    continue
                if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) and isinstance(node.right, ast.Constant) \
                        and isinstance(node.right.value, str):
                    left = node.left
                    n = _parents_anchor(left)
                    if n is not None:
                        base = path.resolve().parents[n]
                    elif isinstance(left, ast.Name) and isinstance(namespace.get(left.id), Path):
                        base = namespace[left.id]
                    else:
                        continue
                    target = base / node.right.value
                    with self.subTest(file=rel, line=node.lineno, target=str(target)):
                        self.assertTrue(base.is_relative_to(ROOT), f'anchor escapes the repository: {base}')
                        if any(ch in node.right.value for ch in '{}*') or node.right.value.startswith('workdir/'):
                            continue   # templates/globs and output locations: not a checked-in resource
                        self.assertTrue(target.exists(), f'{rel}:{node.lineno} names a missing resource {target}')
                    checked += 1
                elif _parents_anchor(node) is not None:
                    base = path.resolve().parents[_parents_anchor(node)]
                    with self.subTest(file=rel, line=node.lineno):
                        self.assertTrue(base.is_relative_to(ROOT), f'anchor escapes the repository: {base}')
        self.assertGreater(checked, 0)


if __name__ == '__main__':
    unittest.main()
