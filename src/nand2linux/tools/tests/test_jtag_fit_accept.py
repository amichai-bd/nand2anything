"""JTAG CDC acceptance rejects masked, incomplete or mispaired paths."""
import copy
import hashlib
from pathlib import Path
import sys
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_n2l_fit_accept import accept, applied_sdc, timing_block, legacy_config


SDC = Path(__file__).resolve().parents[4] / 'src/nand2linux/fpga/n2l_de10_lite.sdc'
GUARD = '''proc n2l_jtag_required {collection description} {
    set synthesis [expr {[info exists ::TimeQuestInfo(nameofexecutable)] &&
                         $::TimeQuestInfo(nameofexecutable) eq "quartus_map"}]
    if {[get_collection_size $collection] == 0 && !$synthesis} {
        error "Missing JTAG timing collection: $description"
    }
    return $collection
}
'''


def sdc_guard_problems(text):
    """The presence check may skip only under quartus_map; fitter and STA stay fail-closed."""
    code = '\n'.join(line for line in text.splitlines() if not line.lstrip().startswith('#')) + '\n'
    problems = []
    if code.count(GUARD) != 1:
        problems.append('n2l_jtag_required differs from the pinned synthesis-only guard')
    rest = code.replace(GUARD, '', 1)
    for token in ('TimeQuestInfo', 'nameofexecutable', 'quartus_map', 'quartus_fit', 'quartus_sta', 'catch', 'error'):
        if token in rest:
            problems.append(f'{token} outside the pinned guard')
    if 'proc n2l_jtag_required' in rest:
        problems.append('n2l_jtag_required redefined')
    return problems


class JtagFitAcceptanceTests(unittest.TestCase):
    def test_sdc_presence_check_skips_only_synthesis(self):
        text = SDC.read_text()
        self.assertEqual(sdc_guard_problems(text), [])
        self.assertGreaterEqual(text.count('[n2l_jtag_required '), 12)
        widened = {
            'fitter skipped': text.replace('eq "quartus_map"', 'in {quartus_map quartus_fit}'),
            'inverted': text.replace('&& !$synthesis', '&& $synthesis'),
            'unconditional skip': text.replace('== 0 && !$synthesis', '== 0 && 0'),
            'missing-name default skips': text.replace('[info exists ::TimeQuestInfo(nameofexecutable)] &&',
                                                       '![info exists ::TimeQuestInfo(nameofexecutable)] ||'),
            'error demoted': text.replace('error "Missing JTAG', 'post_message "Missing JTAG'),
            'caught elsewhere': text.replace('remove_clock [n2l_jtag_required', 'catch {remove_clock [n2l_jtag_required', 1),
            'second stage-dependent path': text + '\nif {$::TimeQuestInfo(nameofexecutable) eq "quartus_sta"} {}\n',
            'redefined later': text + '\n' + GUARD.replace('!$synthesis', '0'),
        }
        for name, candidate in widened.items():
            with self.subTest(mutation=name):
                self.assertNotEqual(candidate, text)
                self.assertTrue(sdc_guard_problems(candidate))

    def test_native_qsf_aliases_cannot_add_or_redirect_sources(self):
        before = ('set_global_assignment -name RESERVE_ALL_UNUSED_PINS "AS INPUT TRI-STATED"\n'
                  'set_global_assignment -name SDC_FILE top.sdc\n'
                  'set_global_assignment -name SYSTEMVERILOG_FILE ../rtl/top.sv\n'
                  'set_global_assignment -name VHDL_FILE vendor/sld_hub.vhd -library altera_sld\n').encode()
        metadata = ('\nset_global_assignment -name LAST_QUARTUS_VERSION "25.1std.0 Lite Edition"\n'
                    'set_global_assignment -name RESERVE_ALL_UNUSED_PINS_NO_OUTPUT_GND "AS INPUT TRI-STATED"\n')
        work = '/workdir/frozen/project'
        rows = [f'set_global_assignment -name {kind} "//wsl.localhost/Test{work}/{name}"{extra}' for kind,name,extra in (
            ('SDC_FILE','src/fpga/top.sdc',''),('SYSTEMVERILOG_FILE','src/rtl/top.sv',''),
            ('VHDL_FILE','src/fpga/vendor/sld_hub.vhd',' -library altera_sld'))]
        after = before + (metadata + '\n'.join(rows)).encode()
        cfg={'qsf_mutation_dispositions':[{'snapshot_sha256':'0'*64,'before_sha256':hashlib.sha256(before).hexdigest(),
             'after_sha256':hashlib.sha256(after).hexdigest(),'quartus_version':'test','fitted_unused_pin_setting':'tri','same_file_aliases':True}]}
        def check(candidate, context=work):
            # Even repinning arbitrary new bytes must not authorize new semantics.
            cfg['qsf_mutation_dispositions'][0]['after_sha256']=hashlib.sha256(candidate).hexdigest()
            return accept.exact_qsf_disposition(cfg,'0'*64,before,candidate,'test','tri',context,'src/fpga/top.qsf')
        self.assertTrue(check(after))
        for candidate in (after.replace(b'/src/rtl/top.sv',b'/src/rtl/other.sv'),
                          after.replace(b'//wsl.localhost/',b'//external/'),
                          after.replace(b'-library altera_sld',b'-library other'),
                          before+(metadata+'\n'.join(rows[::-1])).encode(),
                          after+b'\nset_global_assignment -name SDC_FILE extra.sdc',
                          before+(metadata+'\n'.join(rows[:-1])).encode()):
            self.assertFalse(check(candidate))
        self.assertFalse(check(after, '/workdir/other/project'))

    def test_scalar_stage_pair_and_held_bus_clocks(self):
        cfg = accept.load_config()
        for chain in [c for c in cfg['cdc_chains'] if c['label'].startswith('jtag_')]:
            scalar = 'stage_pair' in chain
            pairs = [('x|' + chain['from'].lstrip('*'), 'x|' + chain['to'].lstrip('*'))] if scalar else [
                ('x|' + chain['from'].lstrip('*').replace('[*]', f'[{b}]'),
                 'x|' + chain['to'].lstrip('*').replace('[*]', f'[{b}]')) for b in range(chain['bits'])]
            # Asterisks in the hierarchy selector represent the typed instance prefix.
            pairs = [(s.replace('*','').replace('|u_', '|module:u_'), d.replace('*','').replace('|u_', '|module:u_')) for s,d in pairs]
            ep = {f'cdc_{chain["label"]}_from':[s for s,d in pairs], f'cdc_{chain["label"]}_to':[d for s,d in pairs]}
            launch, latch = chain.get('launch',chain.get('clock')), chain.get('latch',chain.get('clock'))
            def check(rows):
                result = accept.Acceptance(cfg)
                result.accept_cdc_chain(chain, accept.parse_timing_reports(''.join(rows)), 'setup','test',ep)
                return result.failures
            rows = [timing_block('setup','1.000',s,d,launch,latch) for s,d in pairs]
            with self.subTest(chain=chain['label']):
                self.assertEqual(check(rows), [])
                self.assertTrue(check(rows[:-1]))
                self.assertTrue(check([timing_block('setup','-0.001',s,d,launch,latch) for s,d in pairs]))
                self.assertTrue(check([timing_block('setup','1.000',s,d,'wrong',latch) for s,d in pairs]))
                self.assertTrue(check([timing_block('setup','1.000','unrelated',d,launch,latch) for s,d in pairs]))
                if not scalar:
                    self.assertTrue(check([timing_block('setup','1.000',s,pairs[(i+1)%len(pairs)][1],launch,latch) for i,(s,d) in enumerate(pairs)]))

    def test_exact_register_cuts_and_both_delay_bounds(self):
        cfg = legacy_config()
        cfg['sdc'].update(copy.deepcopy({k:accept.load_config()['sdc'][k] for k in ('max_delays','min_delays','false_paths')}))
        # Render only the IO part of the contract; the JTAG rows are inserted below as
        # independently authored reports rather than by the shared fixture renderer.
        io_only = copy.deepcopy(cfg)
        io_only['sdc'].update(max_delays=[], min_delays=[])
        io_only['sdc']['false_paths']['register_rows'] = []
        parsed = accept.parse_applied_sdc(applied_sdc(io_only))
        parsed['Set False Path'] += [dict(row) for row in cfg['sdc']['false_paths']['register_rows']]
        for title,key in [('Set Maximum Delay','max_delays'),('Set Minimum Delay','min_delays')]:
            parsed[title]=[{'From Flags':'-from','From':f'[get_registers {{{s["from"]}}}]','Through':'','To Flags':'-to',
                            'To':f'[get_registers {{{s["to"]}}}]','Delay':s['value']} for s in cfg['sdc'][key]]
        def check(rows):
            result=accept.Acceptance(cfg);result.accept_applied_sdc(rows,'test')
            return result.failures+result.blocked
        self.assertEqual(check(parsed),[])
        for change in ('missing_min','broader_from','cut_stage1','duplicate_cut','wrong_max','through','legacy_title'):
            bad=copy.deepcopy(parsed)
            if change=='missing_min':bad['Set Minimum Delay'].pop()
            if change=='broader_from':bad['Set Maximum Delay'][0]['From']='[get_registers {*}]'
            if change=='cut_stage1':bad['Set False Path'][-1]['To']=bad['Set False Path'][-1]['To'].replace('[0]','[1]')
            if change=='duplicate_cut':bad['Set False Path'].append(bad['Set False Path'][-1])
            if change=='wrong_max':bad['Set Maximum Delay'][0]['Delay']='800.000'
            if change=='through':bad['Set Maximum Delay'][0]['Through']='[get_nets {*}]'
            if change=='legacy_title':bad['Set Max Delay']=bad.pop('Set Maximum Delay')
            with self.subTest(change=change):self.assertTrue(check(bad))

    def test_cross_domain_uncertainty_is_exact_per_analysis(self):
        cfg = legacy_config()
        pair = ('u_n2l_de10_pll|u_altpll|auto_generated|pll1|clk[0]', 'jtag_tck')
        cfg['sdc']['uncertainty_pairs'] = {'->'.join(pair): {'setup': '0.110', 'hold': '0.080'}}
        edges = [(f, t) for f in ('-rise_from', '-fall_from') for t in ('-rise_to', '-fall_to')]
        def check(setup, hold):
            rows = [{'From': pair[0], 'To': pair[1], 'From Flags': f, 'To Flags': t, 'Flags': flag, 'Uncertainty': value}
                    for f, t in edges for flag, value in (('-setup', setup), ('-hold', hold))]
            result = accept.Acceptance(cfg)
            result.accept_applied_sdc({'Set Clock Uncertainty': rows}, 'test')
            return [m for m in result.failures + result.blocked if 'uncertainty' in m]
        self.assertEqual(check('0.110', '0.080'), [])
        self.assertTrue(check('0.080', '0.110'))
        self.assertTrue(check('0.110', '0.110'))

    def test_reset_arc_classes_are_exact(self):
        cfg = accept.load_config()
        contract = cfg['reset_timing_paths']
        soc = cfg['clock_roles']['soc']
        groups = {d.rsplit('|', 1)[0]: d for d in contract['destinations']}
        row = lambda s, d, launch, latch: {'From Node': s, 'To Node': d, 'Launch Clock': launch, 'Latch Clock': latch, 'Slack': '5.000'}
        rows = [row(s, d, soc, soc) for s in contract['sources_by_check']['recovery'] for d in groups.values()]
        for c in [c for c in contract['classes'] if 'recovery' in c['checks']]:
            rows += [row(s, c['destinations'][0], c['launch'], c['latch']) for s in c['sources']]
        counts = {('test', 'recovery'): len(cfg['sta_summary']['recovery'])}
        def check(paths):
            contract['reported_paths'] = len(paths)
            result = accept.Acceptance(cfg)
            result.accept_recovery_removal({'paths': paths}, counts, 'recovery', 'test')
            return result.failures
        self.assertEqual(check(rows), [])
        scan = [i for i, r in enumerate(rows) if r['Latch Clock'] == 'jtag_tck']
        cases = {
            # A JTAG-latched arc with the SoC latch clock is neither SoC contract nor class.
            'wrong_latch': (lambda b: b[scan[0]].update({'Latch Clock': soc}), 'outside contract'),
            'first_stage_destination': (lambda b: b[scan[0]].update({'To Node': b[scan[0]]['To Node'].replace('[1]', '[0]')}), 'outside contract'),
            'missing_class_source': (lambda b: b.pop(scan[0]), 'jtag_scan_reset_assert'),
            'foreign_source': (lambda b: b[scan[0]].update({'From Node': contract['destinations'][0]}), 'outside contract'),
            'negative_slack': (lambda b: b[scan[0]].update({'Slack': '-0.001'}), 'not finite positive'),
        }
        for change, (mutate, reason) in cases.items():
            bad = copy.deepcopy(rows)
            mutate(bad)
            with self.subTest(change=change):
                self.assertTrue(any(reason in m for m in check(bad)), check(bad))

class ResetGroupCoverageTests(unittest.TestCase):
    """Reset destination-group coverage comes from the untruncated per-group report."""

    def setUp(self):
        self.cfg = accept.load_config()
        self.contract = self.cfg['reset_timing_paths']
        self.clock = self.contract['clock']
        self.source = self.contract['group_report']['sources'][0]
        by_group = {}
        for d in self.contract['destinations']:
            by_group.setdefault(d.rsplit('|', 1)[0], []).append(d)
        # One reset register per group plus one register without a reset arc.
        self.groups = [(g, sorted(by_group[g][:1] + [g + '|no_reset_q'])) for g in self.contract['destination_groups']]

    def render(self, check, slack='70.000', drop=None):
        results, reports = {}, []
        for index, (group, members) in enumerate(self.groups):
            marks = [(m, not m.endswith('no_reset_q') and group != drop) for m in members]
            results[index] = marks
            reports.append(accept.parse_timing_reports(''.join(
                timing_block(check, slack, self.source, m, self.clock, self.clock) for m, timed in marks if timed)))
        return results, reports

    def failures(self, check='recovery', groups=None, results=None, reports=None, **kw):
        results_default, reports_default = self.render(check, **kw)
        acc = accept.Acceptance(self.cfg)
        acc.accept_reset_groups(groups or self.groups, results if results is not None else results_default,
                                reports if reports is not None else reports_default, check, 'slow_85')
        return acc.failures

    def test_every_group_timed_passes_both_checks(self):
        for check in ('recovery', 'removal'):
            self.assertEqual(self.failures(check), [], check)

    def test_group_missing_from_per_group_report_fails(self):
        data = self.contract['destination_groups'][-1]
        self.assertTrue(any('no timed path' in f and data in f for f in self.failures(drop=data)))
        # The group absent from the inventory, or its results/blocks out of step, also fail.
        self.assertTrue(any('inventory' in f for f in self.failures(groups=self.groups[:-1])))
        results, reports = self.render('recovery')
        results[0] = results[0][:-1]
        self.assertTrue(any('PATH/NOPATH results' in f for f in self.failures(results=results, reports=reports)))
        results, reports = self.render('recovery')
        reports[0] = reports[0] * 2
        self.assertTrue(any('report blocks' in f for f in self.failures(results=results, reports=reports)))

    def test_negative_slack_wrong_source_clock_or_destination_fail(self):
        self.assertTrue(any('not finite positive' in f for f in self.failures(slack='-0.001')))
        results, reports = self.render('recovery')
        reports[0][0]['paths'][0]['From Node'] = reports[0][0]['path_summary']['From Node'] = 'foreign|q'
        self.assertTrue(any('undeclared source' in f for f in self.failures(results=results, reports=reports)))
        results, reports = self.render('recovery')
        reports[0][0]['paths'][0]['Latch Clock'] = reports[0][0]['path_summary']['Latch Clock'] = 'jtag_tck'
        self.assertTrue(any('clocks' in f for f in self.failures(results=results, reports=reports)))
        results, reports = self.render('recovery')
        other = self.groups[1][1][0]
        reports[0][0]['paths'][0]['To Node'] = reports[0][0]['path_summary']['To Node'] = other
        self.assertTrue(any('not the declared destination' in f for f in self.failures(results=results, reports=reports)))

    def worst_rows(self, skip_group):
        sources = self.contract['sources_by_check']['recovery']
        rows = [{'From Node': s, 'To Node': d, 'Launch Clock': self.clock, 'Latch Clock': self.clock, 'Slack': '72.000'}
                for d in self.contract['destinations'] if d.rsplit('|', 1)[0] != skip_group for s in sources]
        for c in [c for c in self.contract['classes'] if 'recovery' in c['checks']]:
            rows += [{'From Node': s, 'To Node': c['destinations'][0], 'Launch Clock': c['launch'],
                      'Latch Clock': c['latch'], 'Slack': '11.000'} for s in c['sources']]
        return rows

    def test_group_only_past_worst_200_passes_and_worst_slack_still_checked(self):
        data = self.contract['destination_groups'][-1]
        rows = self.worst_rows(skip_group=data)
        counts = {('slow_85', 'recovery'): len(self.cfg['sta_summary']['recovery'])}

        def worst_failures(cfg, paths):
            cfg['reset_timing_paths']['reported_paths'] = len(paths)
            acc = accept.Acceptance(cfg)
            acc.accept_recovery_removal({'paths': paths}, counts, 'recovery', 'slow_85')
            return acc.failures
        self.assertEqual(worst_failures(copy.deepcopy(self.cfg), rows), [])
        self.assertEqual(self.failures(), [])  # the per-group report still times the group
        # Without a per-group report the truncated list alone cannot prove coverage.
        legacy = copy.deepcopy(self.cfg)
        del legacy['reset_timing_paths']['group_report']
        self.assertTrue(any('missing reset destination group coverage' in f for f in worst_failures(legacy, rows)))
        bad = copy.deepcopy(rows)
        bad[0]['Slack'] = '-0.001'
        self.assertTrue(any('not finite positive' in f for f in worst_failures(copy.deepcopy(self.cfg), bad)))
        foreign = copy.deepcopy(rows)
        foreign[0]['To Node'] = 'n2l_soc:u_n2l_soc|other:u_other|q'
        self.assertTrue(worst_failures(copy.deepcopy(self.cfg), foreign))

    def test_parsers_fail_closed(self):
        good = 'GROUP 0 {a|b} 2\nMEMBER 0 {a|b|x}\nMEMBER 0 {a|b|y}\n'
        self.assertEqual(accept.parse_reset_groups(good), [('a|b', ['a|b|x', 'a|b|y'])])
        for bad in (good.replace(' 2\n', ' 3\n'), good + 'MEMBER 0 {a|b|y}\n', good + 'GROUP 2 {c} 0\n', good + 'junk\n'):
            with self.assertRaises(ValueError):
                accept.parse_reset_groups(bad)
        self.assertEqual(accept.parse_reset_group_results('PATH 0 {a|b|x}\nNOPATH 0 {a|b|y}\n'),
                         {0: [('a|b|x', True), ('a|b|y', False)]})
        with self.assertRaises(ValueError):
            accept.parse_reset_group_results('MAYBE 0 {a|b|x}\n')

    def test_audit_renders_group_reports_only_for_the_live_contract(self):
        tcl = accept.render_audit_tcl(self.cfg)
        for index, group in enumerate(self.contract['destination_groups']):
            self.assertIn(f'puts $rg [list GROUP {index} {{{group}}} [llength $members]]', tcl)
        self.assertIn('get_timing_paths -$check -to $target -npaths 1', tcl)
        self.assertIn('reset_group_${label}_${check}_${index}.rpt', tcl)
        legacy = copy.deepcopy(self.cfg)
        del legacy['reset_timing_paths']['group_report']
        self.assertNotIn('reset_group', accept.render_audit_tcl(legacy))


if __name__ == '__main__':
    unittest.main()
