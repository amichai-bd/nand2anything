"""CI selection (declared rules plus the static import graph) and the bounded executor."""
import contextlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools/ci'))
import ci  # noqa: E402
from regression import Entry  # noqa: E402  (tools/build is on sys.path through ci)

CONFIG = ci.load_config()
ENTRIES, _, _ = ci.regress.load(ROOT)
POOL = ci.candidates(ENTRIES, CONFIG)
GRAPH = ci.build_graph()
UNITTEST = ('import unittest\n'
            'class T(unittest.TestCase):\n'
            '    {}\n'
            '    def test_it(self): pass\n'
            'unittest.main()')


def chosen(*paths, pool=POOL, graph=GRAPH):
    return ci.select(list(paths), CONFIG, pool, graph).reasons


def suites(reasons):
    # test_ci.py names many repository paths literally, so it reads as their consumer.
    return {k for k in reasons if k.startswith('python:') and k != 'python:tools/ci/tests/test_ci.py'}


def entry(path, area='infra'):
    return Entry(id=f'python:{path}', area=area, level='level0', argv=('x',), timeout=1)


class Configuration(unittest.TestCase):
    def test_pool_is_every_python_entry_without_exclusions(self):
        python = {e.id for e in ENTRIES if e.id.startswith('python:')}
        self.assertEqual(python - set(CONFIG['excluded']), set(POOL))
        self.assertTrue(all(why.strip() for why in CONFIG['excluded'].values()))
        self.assertIn('python:tools/ci/tests/test_ci.py', POOL)
        self.assertIn('python:tools/build/tests/test_regress_cli.py', POOL)  # level1
        self.assertIn('python:tools/build/tests/test_campaign.py', POOL)  # unregistered

    def test_module_with_level1_and_unregistered_importers(self):
        reasons = chosen('tools/build/regress.py')
        for test in ('test_regress_cli', 'test_campaign', 'test_campaign_preview'):
            self.assertIn(f'python:tools/build/tests/{test}.py', reasons, test)

    def test_stale_exclusion_is_rejected(self):
        config = dict(CONFIG, excluded={'python:gone/test_x.py': 'removed'})
        with self.assertRaisesRegex(ValueError, 'gone/test_x.py'):
            ci.candidates(ENTRIES, config)

    def test_rules_name_real_checks_and_suites(self):
        for rule in CONFIG['rules']:
            for token in rule['select']:
                if token.startswith('check:'):
                    self.assertIn(token[6:], CONFIG['checks'], token)
                if token.startswith('suite:'):
                    self.assertIn(token[6:], POOL, token)

    def test_glob(self):
        match = lambda g, p: bool(ci.glob_regex(g).match(p))
        self.assertTrue(match('**/*.py', 'a.py'))
        self.assertTrue(match('**/*.py', 'tools/x/y.py'))
        self.assertFalse(match('src/*/cfg/x', 'src/a/b/cfg/x'))
        self.assertTrue(match('src/nand2doom/**', 'src/nand2doom/cfg/a.json'))


class Selection(unittest.TestCase):
    def test_docs_only_selects_only_the_always_check(self):
        files = {'t/test_a.py': 'DOC = "wiki/other.md"\n', 't/helper.py': ''}
        graph = ci.ImportGraph(list(files), files.__getitem__)
        pool = {'python:t/test_a.py': entry('t/test_a.py')}
        reasons = chosen('AGENTS.md', 'wiki/tools/style/PRD.md', '.agents/skills/x/SKILL.md',
                         pool=pool, graph=graph)
        self.assertEqual({'check:whitespace'}, set(reasons))

    def test_docs_named_by_a_suite_select_it(self):
        for doc, suite in (('wiki/src/nand2doom/fpga/MAS.md', 'src/nand2doom/tools/tests/test_n2d_timing.py'),
                           ('.agents/skills/herdr-orchestration/SKILL.md',
                            'src/nand2linux/tools/tests/test_n2l_console_doctor.py')):
            reasons = chosen(doc)
            self.assertIn(f'python:{suite}', reasons, doc)
            self.assertIn('path referenced', reasons[f'python:{suite}'])
            self.assertNotIn('check:py-compile', reasons)

    def test_module_loaded_by_path(self):
        files = {'t/test_t.py': 'spec_from_file_location("m", ROOT / "src/p/tools/mid.py")\n',
                 'src/p/tools/mid.py': 'spec_from_file_location("q", HERE / "leaf.py")\n',
                 'src/p/tools/leaf.py': '', 'src/q/tools/leaf.py': '',
                 't/test_u.py': 'subprocess.run([sys.executable, "tools/x/run_me.py"])\n',
                 'tools/x/run_me.py': ''}
        graph = ci.ImportGraph(list(files), files.__getitem__)
        self.assertEqual(['t/test_t.py', 'src/p/tools/mid.py', 'src/p/tools/leaf.py'],
                         graph.chain('t/test_t.py', 'src/p/tools/leaf.py'))
        self.assertIsNone(graph.chain('t/test_t.py', 'src/q/tools/leaf.py'))
        self.assertEqual(['t/test_u.py', 'tools/x/run_me.py'], graph.chain('t/test_u.py', 'tools/x/run_me.py'))
        reasons = chosen('src/nand2doom/tools/quartus.py')
        self.assertIn('src/nand2doom/tools/n2d_timing.py -> src/nand2doom/tools/quartus.py',
                      reasons['python:src/nand2doom/tools/tests/test_n2d_timing.py'])

    def test_single_module_selects_its_importers_only(self):
        reasons = chosen('tools/evidence/evidence.py')
        self.assertEqual({'python:tools/evidence/tests/test_evidence.py'}, suites(reasons))
        self.assertIn('check:py-compile', reasons)
        self.assertIn('import/load tools/evidence/tests/test_evidence.py -> tools/evidence/evidence.py',
                      reasons['python:tools/evidence/tests/test_evidence.py'])

    def test_transitive_import(self):
        files = {'t/test_a.py': 'import mid\n', 't/mid.py': 'from pkg import leaf\n',
                 'pkg/leaf.py': 'import json\n', 'pkg/__init__.py': '', 't/test_b.py': 'import os\n'}
        graph = ci.ImportGraph(list(files), files.__getitem__)
        pool = {e.id: e for e in (entry('t/test_a.py'), entry('t/test_b.py'))}
        reasons = chosen('pkg/leaf.py', pool=pool, graph=graph)
        self.assertEqual({'python:t/test_a.py'}, suites(reasons))
        self.assertIn('t/test_a.py -> t/mid.py -> pkg/leaf.py', reasons['python:t/test_a.py'])

    def test_relative_import(self):
        files = {'p/__init__.py': '', 'p/tests/__init__.py': '', 'p/core.py': '',
                 'p/tests/test_c.py': 'from .. import core\n'}
        graph = ci.ImportGraph(list(files), files.__getitem__)
        self.assertEqual(['p/tests/test_c.py', 'p/core.py'], graph.chain('p/tests/test_c.py', 'p/core.py'))

    def test_unimported_module_falls_back_to_its_area(self):
        files = {'src/nand2mario/tools/lone.py': '', 'src/nand2mario/tools/tests/test_m.py': 'import os\n'}
        graph = ci.ImportGraph(list(files), files.__getitem__)
        pool = {'python:src/nand2mario/tools/tests/test_m.py': entry('src/nand2mario/tools/tests/test_m.py', 'mario')}
        reasons = chosen('src/nand2mario/tools/lone.py', pool=pool, graph=graph)
        self.assertIn('area mario fallback', reasons['python:src/nand2mario/tools/tests/test_m.py'])

    def test_project_cfg_selects_registry_and_consumers(self):
        reasons = chosen('src/nand2doom/cfg/n2d_quartus.json')
        self.assertIn('check:registry', reasons)
        self.assertLessEqual({'doom', 'mario'}, {POOL[k].area for k in suites(reasons)})
        self.assertIn('python:src/nand2mario/tools/tests/test_n2m_board.py', reasons)

    def test_rtl_selects_style_check_and_area(self):
        reasons = chosen('src/nand2linux/rtl/core/n2l_alu.sv')
        self.assertIn('check:rtl-style:nand2linux', reasons)
        self.assertNotIn('check:rtl-style:nand2doom', reasons)
        self.assertEqual({'linux', 'infra'}, {POOL[k].area for k in suites(reasons)})
        self.assertIn('python:tools/style/tests/test_rtl_style.py', reasons)

    def test_unknown_shared_and_ci_self_paths_select_everything(self):
        everything = set(POOL) | {f'check:{n}' for n in CONFIG['checks']}
        for path, why in (('newdir/file.txt', 'no rule matches'), ('cfg/targets.json', 'no rule matches'),
                          ('src/common/rtl/macros.vh', 'shared RTL'),
                          ('.github/workflows/ci.yml', 'CI-self'), ('cfg/ci.json', 'CI-self'),
                          ('tools/ci/ci.py', 'CI-self')):
            reasons = chosen(path)
            self.assertEqual(everything, set(reasons), path)
            self.assertIn(why, reasons['python:tools/evidence/tests/test_evidence.py'], path)

    def test_literal_path_reference_selects_the_reader(self):
        files = {'t/test_r.py': 'DATA = "src/nand2tetris/x/data.json"\n', 't/test_s.py': ''}
        graph = ci.ImportGraph(list(files), files.__getitem__)
        pool = {e.id: e for e in (entry('t/test_r.py'), entry('t/test_s.py'))}
        reasons = chosen('src/nand2tetris/x/data.json', pool=pool, graph=graph)
        self.assertIn('path referenced by t/test_r.py', reasons['python:t/test_r.py'])
        self.assertNotIn('python:t/test_s.py', reasons)

    def history(self, tmp, base, head):
        """A two-commit repository; returns the base commit."""
        git = lambda *a: subprocess.run(['git', '-C', tmp, *a], check=True, capture_output=True, text=True)
        git('init', '-q')
        git('config', 'user.email', 't@example.invalid')
        git('config', 'user.name', 't')
        for files in (base, head):
            for path in git('ls-files').stdout.split():
                Path(tmp, path).unlink()
            for path, text in files.items():
                Path(tmp, path).parent.mkdir(parents=True, exist_ok=True)
                Path(tmp, path).write_text(text)
            git('add', '-A')
            git('commit', '-qm', 'c')
        return git('rev-parse', 'HEAD^').stdout.strip()

    def test_deleted_module_keeps_its_base_importers_across_areas(self):
        test = {'src/nand2mario/tools/tests/test_q.py': 'from src.nand2doom.tools import mid\n'}
        base = {**test, 'src/nand2doom/tools/mid.py': 'from src.nand2linux.tools import leaf\n',
                'src/nand2linux/tools/leaf.py': ''}
        head = {**test, 'src/nand2doom/tools/mid.py': ''}
        with tempfile.TemporaryDirectory() as tmp:
            graph = ci.build_graph(Path(tmp), base=self.history(tmp, base, head))
            self.assertIsNone(ci.build_graph(Path(tmp)).chain('src/nand2mario/tools/tests/test_q.py',
                                                             'src/nand2linux/tools/leaf.py'))
        pool = {'python:src/nand2mario/tools/tests/test_q.py': entry('src/nand2mario/tools/tests/test_q.py', 'mario')}
        reasons = chosen('src/nand2linux/tools/leaf.py', pool=pool, graph=graph)
        self.assertIn('test_q.py -> src/nand2doom/tools/mid.py -> src/nand2linux/tools/leaf.py',
                      reasons['python:src/nand2mario/tools/tests/test_q.py'])

    def test_renamed_module_selects_base_and_head_importers(self):
        base = {'tools/x/tests/test_old.py': 'from tools.x import leaf\n', 'tools/x/leaf.py': '',
                'tools/x/tests/test_new.py': ''}
        head = {'tools/x/tests/test_old.py': '', 'tools/x/tests/test_new.py': 'from tools.x import leaf2\n',
                'tools/x/leaf2.py': ''}
        with tempfile.TemporaryDirectory() as tmp:
            graph = ci.build_graph(Path(tmp), base=self.history(tmp, base, head))
        pool = {e.id: e for e in (entry('tools/x/tests/test_old.py'), entry('tools/x/tests/test_new.py'))}
        reasons = chosen('tools/x/leaf.py', 'tools/x/leaf2.py', pool=pool, graph=graph)
        self.assertIn('import/load tools/x/tests/test_old.py -> tools/x/leaf.py', reasons['python:tools/x/tests/test_old.py'])
        self.assertIn('import/load tools/x/tests/test_new.py -> tools/x/leaf2.py', reasons['python:tools/x/tests/test_new.py'])

    def test_unavailable_base_graph_selects_everything(self):
        error = subprocess.CalledProcessError(128, ['git', 'merge-base'])
        with mock.patch.object(ci, 'merge_base', side_effect=error), \
                mock.patch.object(ci, 'changed_paths', return_value=['wiki/a.md']), \
                mock.patch.object(ci, 'build_graph', return_value=GRAPH), \
                mock.patch.object(ci.regress, 'load', return_value=(ENTRIES, None, None)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, ci.main(['select', '--diff', 'A', 'B']))
        self.assertIn('select python:tools/evidence/tests/test_evidence.py  <- all: base import graph unavailable',
                      out.getvalue())

    def test_diff_reads_both_sides_of_a_rename(self):
        with tempfile.TemporaryDirectory() as tmp:
            git = lambda *a: subprocess.run(['git', '-C', tmp, *a], check=True, capture_output=True)
            git('init', '-q')
            git('config', 'user.email', 't@example.invalid')
            git('config', 'user.name', 't')
            (Path(tmp) / 'old.md').write_text('x\n')
            git('add', '.')
            git('commit', '-qm', 'a')
            git('mv', 'old.md', 'new.md')
            git('commit', '-qm', 'b')
            self.assertEqual(['new.md', 'old.md'], ci.changed_paths('HEAD^', 'HEAD', Path(tmp)))


class Workflow(unittest.TestCase):
    """The exact command line ci.yml builds for each event parses and selects."""

    def setUp(self):
        for name, value in (('build_graph', GRAPH), ):
            patcher = mock.patch.object(ci, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(ci.regress, 'load', return_value=(ENTRIES, None, None))
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(ci, 'merge_base', return_value='BASE')
        patcher.start()
        self.addCleanup(patcher.stop)

    def workflow_argv(self, event):
        text = (ROOT / '.github/workflows/ci.yml').read_text()
        script = text.split('        run: |\n', 1)[1]
        script = '\n'.join(line[10:] for line in script.splitlines())
        script = 'nice() { shift 2; printf "%s\\n" "$@"; }\n' + script
        result = subprocess.run(['bash', '-ec', script], env=dict(os.environ, EVENT=event),
                                capture_output=True, text=True, check=True)
        argv = result.stdout.split('\n')[:-1]
        self.assertEqual(['python3', '-B', 'tools/ci/ci.py', 'run'], argv[:4])
        return argv[4:]

    def test_every_event_runs_a_valid_command(self):
        for event, full in (('pull_request', False), ('push', True), ('workflow_dispatch', True)):
            args = self.workflow_argv(event)
            self.assertEqual(['--diff', 'HEAD^1', 'HEAD'], args[args.index('--diff'):args.index('--diff') + 3])
            self.assertEqual(full, '--all' in args, event)
            selection = ci.Selection()
            with mock.patch.object(ci, 'changed_paths', return_value=['wiki/a.md']), \
                    mock.patch.object(ci, 'select', return_value=selection) as select, \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(0, ci.main(['select', *args]), event)
            self.assertEqual('requested --all' if full else None, select.call_args.kwargs['everything'])

    def test_all_without_diff_skips_only_range_checks(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, ci.main(['select', '--all']))
        self.assertIn('skip check:whitespace: no --diff range', out.getvalue())
        self.assertIn('select check:registry', out.getvalue())
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            ci.main(['select'])


class Execution(unittest.TestCase):
    def item(self, tmp, name, code, timeout=5, unittest_rule=True):
        return ci.run_item(name, (sys.executable, '-c', code), Path(tmp), timeout, unittest_rule)

    def test_pass_fail_skip_and_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual('PASS', self.item(tmp, 'ok', UNITTEST.format(''))[1])
            _, result, _, log = self.item(tmp, 'bad', 'raise SystemExit("boom")')
            self.assertEqual('FAIL', result)
            self.assertIn('boom', log.read_text())
            self.assertEqual('SKIPPED', self.item(tmp, 'skip', UNITTEST.format('@unittest.skip("no tool")'))[1])
            self.assertEqual('SKIPPED', self.item(tmp, 'none', 'print("Ran 0 tests in 0s")')[1])
            self.assertEqual('PASS', self.item(tmp, 'check', 'pass', unittest_rule=False)[1])
            result, seconds = self.item(tmp, 'slow', 'import time; time.sleep(30)', timeout=0.5)[1:3]
            self.assertEqual('TIMEOUT', result)
            self.assertLess(seconds, 10)

    def test_compile_reports_syntax_errors(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as out:
            good, bad = Path(tmp, 'good.py'), Path(tmp, 'bad.py')
            good.write_text('x = 1\n')
            bad.write_text('def (\n')
            self.assertEqual(0, ci.compile_files([str(good)]))
            self.assertEqual(1, ci.compile_files([str(good), str(bad)]))
            self.assertFalse(Path(tmp, '__pycache__').exists())
        self.assertIn('bad.py:1:', out.getvalue())

    def test_run_exits_nonzero_on_failure_and_writes_summary(self):
        bad = Entry(id='python:bad', area='infra', level='level0',
                    argv=(sys.executable, '-c', 'raise SystemExit(3)'), timeout=30)
        good = Entry(id='python:ok', area='infra', level='level0',
                     argv=(sys.executable, '-c', UNITTEST.format('')), timeout=30)
        selection = ci.Selection()
        selection.add('python:ok', 'because ok')
        selection.add('python:bad', 'because bad')
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(ci, 'candidates', return_value={'python:ok': good, 'python:bad': bad}), \
                mock.patch.object(ci, 'changed_paths', return_value=[]), \
                mock.patch.object(ci, 'build_graph'), \
                mock.patch.object(ci, 'select', return_value=selection), \
                mock.patch.dict(os.environ, {'GITHUB_STEP_SUMMARY': f'{tmp}/summary.md'}), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(1, ci.main(['run', '--diff', 'A', 'B', '--jobs', '1', '--logs', tmp]))
            self.assertIn('| FAIL |', Path(f'{tmp}/summary.md').read_text())
        self.assertIn('ci-gate: 1 passed, 1 failed', out.getvalue())
        self.assertIn('select python:bad  <- because bad', out.getvalue())


if __name__ == '__main__':
    unittest.main()
