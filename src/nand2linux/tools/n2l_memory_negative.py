"""Qualify only #361's two deliberately injected concurrent-assertion errors.

The canonical $error severity is preserved. This is separate from the shared
expected-$fatal oracle; an unrelated error, warning, timeout or successful
simulation cannot satisfy this witness.
"""
import argparse
from pathlib import Path
import re

NAMES = ('cross_response_owner', 'cross_reinit_overrun')


def qualifies(text, name, compile_status, test_status):
    if (name not in NAMES or type(compile_status) is not int or type(test_status) is not int
            or compile_status != 0 or test_status in (0,75,124,130)):
        return False
    if '%Warning' in text or '%Fatal' in text:
        return False
    errors = [line for line in text.splitlines() if '%Error' in line]
    if len(errors) != 2:
        return False
    hierarchy = f'n2l_sdram_fast_fixture.u_crossing.{name}'
    expected = (r'\[\d+\] %Error: n2l_sdram_crossing\.sv:(\d+): Assertion failed in ' +
                re.escape(hierarchy) + ': N2A_ASSERT ' + re.escape(hierarchy+'.'+name) + ' failed')
    match = re.fullmatch(expected,errors[0])
    if not match:
        return False
    stop = re.fullmatch(r'%Error: ([^\s:]+):(\d+): Verilog \$stop',errors[1])
    return bool(stop and Path(stop[1]).name == 'n2l_sdram_crossing.sv' and stop[2] == match[1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--log',type=Path,required=True)
    parser.add_argument('--assertion',choices=NAMES,required=True)
    parser.add_argument('--compile-status',type=int,required=True)
    parser.add_argument('--test-status',type=int,required=True)
    args=parser.parse_args()
    if not qualifies(args.log.read_text(),args.assertion,args.compile_status,args.test_status):
        parser.error('exact intended assertion witness absent; negative acceptance rejected')
    print(f'qualified negative PASS: {args.assertion}; compile0 / intentional test{args.test_status}')


if __name__=='__main__':
    main()
