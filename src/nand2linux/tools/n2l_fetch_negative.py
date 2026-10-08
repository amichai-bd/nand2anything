"""Qualify only the fixed8+2 invalid-HIT cancel's canonical $error witness."""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
TARGET = 'n2l_icache_cancel_hit_negative'
NAME = 'icache_tq_cancel_answering_miss'
HIERARCHY = f'n2l_icache_cancel_fixture.dut.gen_fetch_tq.u_rv_icache_tq.{NAME}'


def qualifies(text, compile_status, test_status):
    if (type(compile_status) is not int or type(test_status) is not int or
        compile_status != 0 or test_status in (0,75,124,130) or
        '%Warning' in text or '%Fatal' in text):
        return False
    errors=[line for line in text.splitlines() if '%Error' in line]
    if len(errors)!=2:
        return False
    expected=(r'\[\d+\] %Error: n2l_icache_tq\.sv:(\d+): Assertion failed in '+
              re.escape(HIERARCHY)+': N2A_ASSERT '+re.escape(HIERARCHY+'.'+NAME)+' failed')
    match=re.fullmatch(expected,errors[0])
    stop=re.fullmatch(r'%Error: ([^\s:]+):(\d+): Verilog \$stop',errors[1])
    return bool(match and stop and Path(stop[1]).name=='n2l_icache_tq.sv' and stop[2]==match[1])


def owned_run(command,log):
    with log.open('w') as f:
        proc=subprocess.Popen(['setsid','--wait','timeout','-k','30','600',*command],cwd=ROOT,
                              stdout=f,stderr=subprocess.STDOUT)
        group=proc.pid
        code=proc.wait()
    remaining=[]
    for path in Path('/proc').iterdir():
        if path.name.isdigit():
            try:
                if os.getpgid(int(path.name))==group and os.getsid(int(path.name))==group:
                    remaining.append(int(path.name))
            except ProcessLookupError:
                pass
    if remaining:
        os.killpg(group,signal.SIGKILL)
    return dict(code=code,group=group,leftovers=remaining)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--workdir',type=Path)
    args=parser.parse_args()
    out=args.output.resolve()
    if not out.is_relative_to(ROOT/'workdir'):
        parser.error('output must remain under this checkout workdir')
    build_out=(args.workdir or out/'build').resolve()
    if not build_out.is_relative_to(ROOT/'workdir'):
        parser.error('build workdir must remain under this checkout workdir')
    out.mkdir(parents=True,exist_ok=True)
    common=Path(subprocess.check_output(['git','rev-parse','--path-format=absolute','--git-common-dir'],cwd=ROOT,text=True).strip())
    budget=common.parent/'workdir/host-budget.sh'
    receipts={}
    for action in ('compile','test'):
        subprocess.run([str(budget),'--compile'],check=True)
        if action=='test':subprocess.run([str(budget),'--jobs','1'],check=True)
        command=[sys.executable,'tools/build/build.py','--workdir',str(build_out),action,TARGET]
        receipts[action]=owned_run(command,out/(action+'.out'))
        if action=='compile' and receipts[action]['code']:
            raise SystemExit('negative compile failed; no qualification')
    log=(build_out/'cocotb'/TARGET/'test.log').read_text()
    accepted=(not any(r['leftovers'] for r in receipts.values()) and
              qualifies(log,receipts['compile']['code'],receipts['test']['code']))
    (out/'qualification.json').write_text(json.dumps(dict(accepted=accepted,receipts=receipts),indent=2)+'\n')
    if not accepted:raise SystemExit('exact invalid-HIT cancellation witness absent')
    print('FETCH_INVALID_HIT_CANCEL PASS: exact canonical $error, clean compile, intentional test failure')


if __name__=='__main__':main()
