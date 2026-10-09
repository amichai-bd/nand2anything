"""Qualify only the intentional concurrent ERROR witnesses of MC crossing DV."""
import argparse
from pathlib import Path
import re

ASSERTIONS = {
    'mc_cross_fetch_overrun': ('n2l_mc_crossing.sv', 'u_crossing'),
    'mc_cross_fill_overrun': ('n2l_mc_crossing.sv', 'u_crossing'),
    'mc_cross_data_overrun': ('n2l_mc_crossing.sv', 'u_crossing'),
    'mem_ctrl_physical_take_initialized': ('n2l_mem_ctrl.sv', 'u_mc'),
    'mem_ctrl_wr_ready_honoured': ('n2l_mem_ctrl.sv', 'u_mc'),
}


def qualifies(text, name, compile_status, test_status):
    if (name not in ASSERTIONS or type(compile_status) is not int or type(test_status) is not int
            or compile_status != 0 or test_status in (0, 75, 124, 130, 137, 143)):
        return False
    if '%Warning' in text or '%Fatal' in text:
        return False
    errors = [line for line in text.splitlines() if '%Error' in line]
    if len(errors) != 2:
        return False
    file, instance = ASSERTIONS[name]
    hierarchy = f'n2l_mc_cross_fixture.{instance}.{name}'
    expected = (r'\[\d+\] %Error: ' + re.escape(file) + r':(\d+): Assertion failed in ' +
                re.escape(hierarchy) + ': N2A_ASSERT ' + re.escape(hierarchy+'.'+name) + ' failed')
    match = re.fullmatch(expected, errors[0])
    if not match:
        return False
    stop = re.fullmatch(r'%Error: ([^\s:]+):(\d+): Verilog \$stop', errors[1])
    return bool(stop and Path(stop[1]).name == file and stop[2] == match[1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--log', type=Path, required=True)
    parser.add_argument('--assertion', choices=ASSERTIONS, required=True)
    parser.add_argument('--compile-status', type=int, required=True)
    parser.add_argument('--test-status', type=int, required=True)
    args = parser.parse_args()
    if not qualifies(args.log.read_text(), args.assertion, args.compile_status, args.test_status):
        parser.error('exact intended assertion absent; negative witness rejected')
    print(f'qualified negative PASS: {args.assertion}; compile0 / intentional test{args.test_status}')


if __name__ == '__main__':
    main()
