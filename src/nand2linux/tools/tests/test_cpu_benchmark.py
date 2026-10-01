"""Behavioral CPU benchmark checks; native timings are never target evidence."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[4]
SOURCE = ROOT / 'src/nand2linux/sw/demos/cpu_benchmark.c'


class CpuBenchmark(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        base = ROOT / 'workdir/CPU-PROFILE-02'
        base.mkdir(parents=True, exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(dir=base)
        cls.directory = Path(cls.temp.name)
        cls.native = cls.compile('native', SOURCE.read_text())
        # Accelerated wall-clock fixture exercises real profile loops, not sleeps.
        source = SOURCE.read_text().replace('clock_gettime(CLOCK_MONOTONIC, &ts)', 'fixture_clock(CLOCK_MONOTONIC, &ts)')
        source = source.replace('static int now(', '''static int fixture_clock(clockid_t id, struct timespec *ts) {
            static uint64_t ticks; (void)id; ticks+=10000000;
            ts->tv_sec=ticks/1000000000; ts->tv_nsec=ticks%1000000000; return 0;
        }
        static int now(''')
        cls.clock = cls.compile('clock', source)
        start = source.index('static uint64_t counter(')
        end = source.index('static int fixture_clock(', start)
        denied = source[:start] + '''static uint64_t counter(unsigned inst) {
            static unsigned calls; (void)inst;
            if (++calls==4) raise(SIGILL); /* denial at END snapshot */
            return 0x100000000ULL+calls;
        }
        ''' + source[end:]
        denied = denied.replace('counters = TARGET', 'counters = 1')
        cls.denied = cls.compile('denied', denied)
        cls.start_denied = cls.compile('start-denied', denied.replace('++calls==4', '++calls==1'))
        cls.dirty_denied = cls.compile('dirty-denied', denied.replace('++calls==4', '++calls==116'))
        cls.counted = cls.compile('counted', denied.replace('if (++calls==4) raise(SIGILL);', '++calls;'))
        bad = SOURCE.read_text().replace('if (g<WARM) return', 'if (g==0) raise(SIGILL);\n    if (g<WARM) return')
        cls.illegal = cls.compile('illegal', bad)
        close = SOURCE.read_text().replace('if (close(fd)) status=1;', 'close(fd); status=1;')
        cls.badclose = cls.compile('badclose', close)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    @classmethod
    def compile(cls, name, source):
        path = cls.directory / (name+'.c')
        path.write_text(source)
        binary = cls.directory / name
        subprocess.run(['cc', '-std=c11', '-Os', '-Wall', '-Wextra', '-Werror',
                        str(path), '-o', str(binary)], check=True, timeout=15)
        return binary

    def run_case(self, binary=None, profile='smoke', budget=None, name='report'):
        path = self.directory / name
        if path.exists() or path.is_symlink():
            path.unlink()
        args = [str(binary or self.native), name, profile]
        if budget is not None:
            args.append(str(budget))
        elif profile=='smoke':
            args.append('0')
        args.append('csr')
        p = subprocess.run(args, cwd=self.directory, capture_output=True, timeout=8)
        return p, path.read_text() if path.exists() else ''

    def test_all_cases_and_independent_checksum_oracles(self):
        p, report = self.run_case()
        self.assertEqual(p.returncode, 0, p.stderr)
        records = re.findall(r'^(.*?) variant=(\d+) param=(\d+)\n  samples=(\d+) work/sample=(\d+) checksum/sample=(\d+)', report, re.M)
        self.assertEqual(len(records), 47)
        for name, variant, param, samples, work, checksum in records:
            v, param, count = int(variant), int(param), int(work)
            self.assertEqual(int(samples), 1)
            if name.startswith('ALU'): expected = 10+16*count
            elif name.startswith('Load'): expected = 10+4*count
            elif name.startswith(('Branch', 'Jump')): expected = 10+count
            elif name == 'Multiply': expected = 10+count*1234567*17
            elif name == 'Divide': expected = 10+count*(1234567//17)
            elif name == 'Remainder': expected = 10+count*(1234567%17)
            elif name == 'Empty boundary': expected = 10
            elif name.startswith('Code'): expected = count*1024
            elif name == 'Sequential/chase': expected = sum(range(1024))
            else:
                limit = {'Warm reads': 4, 'Capacity bytes': param//16,
                         'Conflict lines': param, 'TLB pages': param,
                         'Read/store pressure': 512, 'History probes': 7}[name]
                addresses = []
                for i in range(count):
                    j = i % limit
                    if name == 'TLB pages': at = j*1028
                    elif name == 'Conflict lines': at = j*256
                    elif name == 'History probes': at = ([0,1,2,3,0,4,0] if v==0 else [0,1,2,3,3,4,0])[j]*256
                    else: at = j*4
                    addresses.append(at)
                values = {at: at+1 for at in addresses}
                if name == 'Read/store pressure' and v:
                    for at in addresses: values[at] += 1  # warmup
                expected = 0
                for at in addresses:
                    expected += values[at]
                    if name == 'Read/store pressure' and v: values[at] += 1
            self.assertEqual(int(checksum), expected & 0xffffffff, (name, v))
        self.assertEqual(report.count('cycles_total=N/A instret_total=N/A'), 47)
        self.assertIn('NATIVE FUNCTIONAL ONLY', report)
        self.assertIn('MEASUREMENTS_RECORDED suites=1', report)

    def test_summary_dimensions_and_safe_longest_path(self):
        p, _ = self.run_case(name='r'*60)
        rows = p.stdout.decode().replace('\x1b[2J\x1b[H','').splitlines()
        self.assertEqual(p.returncode, 0)
        self.assertLessEqual(len(rows), 28)
        self.assertTrue(all(len(row)<=79 and row.isascii() for row in rows), rows)

    def test_profiles_same_work_more_samples_and_budget_accounting(self):
        counts = []
        for profile, seconds in [('1m', 6), ('5m', 12), ('15m', 24)]:
            p, report = self.run_case(self.clock, profile, seconds)
            self.assertEqual(p.returncode, 0, p.stderr)
            samples = [int(x) for x in re.findall(r'  samples=(\d+)', report)]
            self.assertEqual(len(set(samples)), 1)
            counts.append(samples[0])
            self.assertIn('work/sample=1024', report)
            self.assertIn('caller-supplied setup allowance', report)
        self.assertLess(counts[0], counts[1])
        self.assertLess(counts[1], counts[2])
        p, report = self.run_case(self.clock, '1m', 3)
        # 42 cases*2 clocks*10ms fits measurement reserve on this fixture.
        self.assertIn(p.returncode, (0, 3))
        self.assertEqual(report.count('work/sample='), 47)
        slow = self.compile('slow', (self.directory/'clock.c').read_text().replace('ticks+=10000000', 'ticks+=100000000'))
        p, report = self.run_case(slow, '1m', 3)
        self.assertEqual(p.returncode, 3)
        self.assertIn('OVERRUN/INCOMPLETE', report)
        self.assertEqual(report.count('work/sample='), 47)

    def test_denied_end_counter_restarts_cleanly_and_kernel_sigill_fails(self):
        p, report = self.run_case(self.denied)
        self.assertEqual(p.returncode, 0, p.stderr)
        _, plain = self.run_case()
        self.assertEqual(re.findall(r'checksum/sample=(\d+)',report), re.findall(r'checksum/sample=(\d+)',plain))
        self.assertEqual(report.count('cycles_total=N/A instret_total=N/A'),47)
        p, start_report = self.run_case(self.start_denied)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(start_report.count("cycles_total=N/A instret_total=N/A"),47)
        p, dirty_report = self.run_case(self.dirty_denied)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertEqual(re.findall(r'checksum/sample=(\d+)',dirty_report), re.findall(r'checksum/sample=(\d+)',plain))
        p, _ = self.run_case(self.illegal)
        self.assertEqual(p.returncode, 128+4)

    def test_counter_ratios_are_visible_and_wide(self):
        p, report = self.run_case(self.counted)
        self.assertEqual(p.returncode,0,p.stderr)
        self.assertIn(b'0.333',p.stdout)
        self.assertEqual(report.count('IPC=0.333'),47)
        self.assertNotIn('cycles_total=N/A',report)

    def test_invalid_paths_profiles_and_missing_accounting(self):
        for args in [[], ['x'], ['x','1m'], ['x','1m','61'], ['x','5m','301'],
                     ['x','15m','901'], ['x','1m','2'], ['x','bogus'],
                     ['x','smoke','3'], ['bad path','smoke'], ['-x','smoke'], ['x'*61,'smoke']]:
            p = subprocess.run([str(self.native),*args], cwd=self.directory, capture_output=True, timeout=2)
            self.assertEqual(p.returncode,2,args)
        target=self.directory/'existing'; target.write_text('preserve')
        link=self.directory/'link'; link.symlink_to(target)
        for name in ['existing','link','missing/report']:
            p=subprocess.run([str(self.native),name,'smoke'],cwd=self.directory,capture_output=True,timeout=2)
            self.assertEqual(p.returncode,1)
        self.assertEqual(target.read_text(),'preserve')

    def test_output_and_close_failures_do_not_claim_saved(self):
        p, report = self.run_case(self.badclose)
        self.assertEqual(p.returncode,1)
        self.assertNotIn(b'Saved:',p.stdout)
        with open('/dev/full','wb') as full:
            p=subprocess.run([str(self.native),'full-report','smoke','0','csr'],cwd=self.directory,stdout=full,stderr=subprocess.PIPE,timeout=2)
        self.assertEqual(p.returncode,1)

    def test_raw_retention_populations_and_arithmetic(self):
        p, report = self.run_case(self.counted, '15m', 90)
        self.assertEqual(p.returncode, 0, p.stderr)
        raw = [line.split(',')[1:] for line in report.splitlines() if line.startswith('raw,') and not line.startswith('raw,group')]
        self.assertEqual(len(raw), 47*5)
        total = int(re.search(r'  samples=(\d+)', report)[1])
        self.assertGreater(total, 31)
        for i in range(47):
            rows = raw[i*5:(i+1)*5]
            self.assertEqual([int(row[2]) for row in rows],list(range(total-4,total+1)))
            for row in rows:
                self.assertEqual(len(row),20)
                self.assertEqual(row[3], '10000000')
                self.assertEqual(row[4:7], ['3','1','0.333'])
                self.assertTrue(all(int(x)>=0 for x in row[7:13]))
        self.assertEqual(report.count('median_retained=31'),47)
        self.assertEqual(report.count(f'raw_retained=5 total={total} dropped={total-5}'),47)
        self.assertLess(len(report.encode()),128*1024)
        self.assertIn('Zero switches does not exclude interrupts',report)

    def test_optional_accounting_absence_error_and_clock_reversal(self):
        original=SOURCE.read_text()
        missing=original.replace('getrusage(RUSAGE_SELF,u)', '(errno=ENOSYS,-1)')
        missing=missing.replace('static int usage(struct rusage *u) {', 'static int usage(struct rusage *u) { (void)u;')
        missing=missing.replace('clock_gettime(CLOCK_PROCESS_CPUTIME_ID,&ts)', '(errno=ENOSYS,-1)')
        # Initializing the unavailable timespec keeps compiler diagnostics useful.
        missing=missing.replace('struct rusage u0, u1;', 'struct rusage u0={0}, u1={0};')
        missing=missing.replace('struct timespec ts;', 'struct timespec ts={0};')
        binary=self.compile('missing-accounting',missing)
        p,report=self.run_case(binary)
        self.assertEqual(p.returncode,0,p.stderr)
        rows=[r.split(',') for r in report.splitlines() if r.startswith('raw,') and not r.startswith('raw,group')]
        self.assertEqual(len(rows),47)
        self.assertTrue(all(row[8:13]==['N/A']*5 for row in rows))
        bad=self.compile('bad-accounting',missing.replace('errno=ENOSYS','errno=EIO'))
        p,_=self.run_case(bad)
        self.assertEqual(p.returncode,1)
        self.assertNotIn(b'Saved:',p.stdout)
        reverse=original.replace('r->cpu_ns=cpu1-cpu0;', 'r->cpu_ns=cpu1-cpu0;')
        reverse=reverse.replace('if (cpu1<cpu0)', 'if (1)')
        p,_=self.run_case(self.compile('reversed-accounting',reverse))
        self.assertEqual(p.returncode,1)

    def test_worst_width_report_and_ring_math(self):
        source = '#define main benchmark_main\n'+SOURCE.read_text()+r'''
#undef main
int main(void) {
    struct statistics s={0};
    struct result r={0};
    r.cycles=UINT64_MAX; r.instructions=UINT64_MAX; r.cpu_ns=UINT64_MAX;
    r.voluntary=UINT64_MAX; r.involuntary=UINT64_MAX; r.minor=UINT64_MAX; r.major=UINT64_MAX;
    r.counter_data=1;
    mode=1; nr_events=4; r.pm.enabled=r.pm.running=UINT64_MAX;
    for (unsigned i=0;i<6;i++) r.pm.value[i]=UINT64_MAX;
    r.checksum=UINT32_MAX; r.work=1024; r.valid=r.cpu_valid=r.usage_valid=1;
    /* Deliberately distinct recent31/raw5 populations: 1..40. */
    for (unsigned i=1;i<=40;i++) { r.ns=i; accumulate(&s,&r); }
    if (median(&s)!=25 || s.minimum!=1 || s.maximum!=40 || s.ns!=820) return 9;
    s.samples=UINT32_MAX;
    s.valid=s.cpu_valid=s.usage_valid=s.samples;
    s.ns=s.cycles=s.instructions=s.minimum=s.maximum=UINT64_MAX;
    s.cpu_ns=s.voluntary=s.involuntary=s.minor=s.major=UINT64_MAX;
    for (unsigned i=0;i<WINDOW;i++) s.recent[i]=UINT64_MAX;
    for (unsigned i=0;i<RAW_WINDOW;i++) { s.raw[i]=r; s.raw[i].ns=UINT64_MAX; }
    report_fd=open("wide-report",O_WRONLY|O_CREAT|O_EXCL,0600);
    if (report_fd<0) return 8;
    for (unsigned g=0;g<GROUPS;g++) for (unsigned v=0;v<variants(g);v++) {
        detail(g,v,&s); if (raw_detail(report_fd,g,v,&s)) return 7;
    }
    return close(report_fd) ? 6 : 0;
}
'''
        binary=self.compile('wide',source)
        p=subprocess.run([str(binary)],cwd=self.directory,capture_output=True,timeout=3)
        self.assertEqual(p.returncode,0,p.stderr)
        report=(self.directory/'wide-report').read_text()
        self.assertEqual(len(re.findall(r'^raw,',report,re.M)),47*5)
        # Reserve >8KiB for fixed header/footer and optional perf metadata.
        self.assertLess(len(report.encode()),120*1024)

    def test_report_hard_cap_fails_without_success(self):
        small=self.compile('small-cap',SOURCE.read_text().replace('#define REPORT_LIMIT (128u*1024u)', '#define REPORT_LIMIT 4096u'))
        p,report=self.run_case(small)
        self.assertEqual(p.returncode,1)
        self.assertLessEqual(len(report),4096)
        self.assertNotIn(b'Saved:',p.stdout)

    def test_perf_modes_events_partial_data_and_no_fallback(self):
        source=SOURCE.read_text()
        a=source.index('/* SPDX-License-Identifier: MIT')
        b=source.index('/* END embedded perf.h */')
        header=source[a:b]
        fixture=(ROOT/'src/nand2linux/tools/tests/cpu_benchmark_perf_fixture.h').read_text()
        header=header.replace('#define N2L_PERF_MAX 6',fixture+'\n#define N2L_PERF_MAX 6')
        header=header.replace('syscall(SYS_perf_event_open','mock_open(SYS_perf_event_open')
        header=header.replace('ioctl(fd,','mock_ioctl(fd,').replace('ioctl(p->fd[0],','mock_ioctl(p->fd[0],')
        header=header.replace('read(p->fd[0],','mock_read(p->fd[0],')
        header=header.replace('pread(p->health_fd,','mock_health_read(p->health_fd,')
        header=header.replace('open("/sys/','mock_health_open("/sys/')
        header=header.replace('close(p->fd[i])','mock_close(p->fd[i])').replace('close(p->health_fd)','mock_close(p->health_fd)')
        source=source[:a]+header+source[b:]
        # Any attempted CSR fallback, even on native, is a failure.
        source=source.replace('static uint64_t counter(unsigned instructions) {', 'static uint64_t counter(unsigned instructions) { _exit(77);')
        for option,define in [('normal',''),('partial','#define MOCK_PARTIAL 1\n'),
                              ('health','#define MOCK_FAILURE 1\n'),('ioctl','#define MOCK_FAILURE 2\n'),
                              ('eof','#define MOCK_FAILURE 3\n')]:
            binary=self.compile('perf-'+option,define+source)
            for mode in ['task','cpu']:
                path='perf-'+option+'-'+mode
                p=subprocess.run([str(binary),path,'smoke','0',mode,'13,16,19,28'],cwd=self.directory,capture_output=True,timeout=3)
                report=(self.directory/path).read_text()
                if option in ['health','ioctl','eof']:
                    self.assertEqual(p.returncode,1,(option,p.stderr))
                    self.assertNotIn(b'Saved:',p.stdout)
                    continue
                self.assertEqual(p.returncode,0,p.stderr)
                rows=[r.split(',')[1:] for r in report.splitlines() if r.startswith('raw,') and not r.startswith('raw,group')]
                self.assertEqual(len(rows),47)
                for row in rows:
                    self.assertEqual(row[4:6],['300' if mode=='task' else '600','100'])
                    self.assertEqual(row[13:],['partial' if option=='partial' else 'complete','1000',
                                              '500' if option=='partial' else '1000','20','30','40','50'])
                    self.assertEqual(row[6], 'N/A' if option=='partial' else '0.333' if mode=='task' else '0.166')
                self.assertIn('event0 id=13 name=ICACHE_DEMAND_MISS unit=occurrences',report)
                self.assertIn('event2 id=19 name=DCACHE_WRITEBACK unit=lines',report)
                self.assertIn('event3 id=28 name=DCACHE_FILL_BLOCKED unit=cycles',report)
            if option=='normal':
                p=subprocess.run([str(binary),'default-task','smoke'],cwd=self.directory,capture_output=True,timeout=3)
                self.assertEqual(p.returncode,0,p.stderr)
                self.assertIn('Counter mode=task+kernel/firmware',(self.directory/'default-task').read_text())
        for extra in [['bad'],['task',''],['task','0'],['task','36'],['task','1,1'],
                      ['task','1,2,3,4,5'],['task','1,'],['task',',1'],['csr','1']]:
            p=subprocess.run([str(self.native),'invalid-perf','smoke','0',*extra],cwd=self.directory,capture_output=True,timeout=3)
            self.assertEqual(p.returncode,2,extra)

    def test_catalog_entry(self):
        catalog=json.loads((ROOT/'src/nand2linux/cfg/console_programs.json').read_text())
        program=next(p for p in catalog['programs'] if p['id']=='cpu-benchmark')
        self.assertEqual(program['source'],SOURCE.name)
        self.assertIn('remaining',program['controls'])


@unittest.skipUnless(os.environ.get('CPU_BENCH_ELF'), 'set CPU_BENCH_ELF and CPU_BENCH_TOOL_PREFIX for RV32 qualification')
class CpuBenchmarkTarget(unittest.TestCase):
    def test_static_elf_and_compiled_instruction_contract(self):
        from src.nand2linux.tools.n2l_workbench import validate_elf
        elf=Path(os.environ['CPU_BENCH_ELF'])
        prefix=os.environ['CPU_BENCH_TOOL_PREFIX']
        info=validate_elf(elf.read_bytes())
        self.assertGreater(info['bytes'],4100)
        dis=subprocess.check_output([prefix+'objdump','-d','-M','no-aliases',str(elf)],text=True,timeout=10)
        def body(name):
            text=dis.split('<'+name+'>:',1)[1].split('\n\n',1)[0]
            return [(int(a,16),op,args) for a,op,args in re.findall(r'^\s*([0-9a-f]+):\s+[0-9a-f]+\s+(\w+)\s+([^\n]+)',text,re.M)]
        for name,destinations in [('alu_ind',4),('alu_dep',1)]:
            instructions=body(name)
            adds=[args.split(',')[0] for _,op,args in instructions if op=='addi' and re.fullmatch(r'(\w+),\1,1',args)]
            self.assertEqual(len(adds),16,name)
            self.assertEqual(len(set(adds)),destinations,name)
            self.assertFalse(any(op in ('lw','sw','jal','jalr') for _,op,_ in instructions[:-1]),name)
        for name,gap in [('load0',0),('load1',1),('load3',3)]:
            instructions=body(name)
            loads=[i for i,(_,op,_) in enumerate(instructions) if op=='lw']
            self.assertEqual(len(loads),1)
            use=instructions[loads[0]+gap+1]
            self.assertEqual(use[1],'add')
            self.assertTrue(use[2].endswith(',t0'))
        for name,op in [('multiply','mul'),('divide','divu'),('remain_op','remu')]:
            self.assertEqual(sum(o==op for _,o,_ in body(name)),1)
        for name,op in [('taken','beq'),('untaken','bne'),('alternating','bne'),('direct','jal')]:
            address,_,args=next(i for i in body(name) if i[1]==op)
            target=int(args.split(',')[-1].split()[0],16)
            self.assertNotEqual(target,address+4,name)
        self.assertTrue(any(op=='jalr' and 't0' in args for _,op,args in body('indirect')))
        large=body('code_large')
        self.assertEqual(len(large),1025)
        self.assertTrue(all(op=='addi' and args=='a0,a0,1' for _,op,args in large[:-1]))
        self.assertEqual(large[-1][0]-large[0][0]+4,4100)


if __name__ == '__main__':
    unittest.main()
