"""RTL mutation check of the n2l_tlb_inval target (platform/DV.md
"Selective TLB invalidation").

Each mutant is a one-site textual change of src/nand2linux/rtl/ls/n2l_tlb.sv
written below workdir/; the n2l_tlb_inval target is rebuilt against it
through a generated one-target registry, and the mutant must FAIL (the
scoreboard or an assertion catches it). The unmutated source must pass.

    python3 -m src.nand2linux.dv.ls.tlb_mutants [--plan] [--only NAME]

Exit status 0 only when the original passes and every mutant fails. Run
each build behind the host budget gate.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
TLB = 'src/nand2linux/rtl/ls/n2l_tlb.sv'
TARGET = 'n2l_tlb_inval'
OUT = 'workdir/tlb_mutants'

# name -> (exact original text, replacement); each must occur exactly once
MUTANTS = {
    # The address match ignored: rs1 forms drop everything they would drop
    # without an address (over-invalidation)
    'no_address_match': ('(!inval.by_addr ||', '(1\'b1 ||'),
    # The address match never true: rs1 forms drop nothing (stale entries)
    'address_never_matches': ('(!inval.by_addr ||\n                 ((entries_Q1H[i].vpn',
                              '(!inval.by_addr ||\n                 (1\'b0 && (entries_Q1H[i].vpn'),
    # The G filter removed: rs2 forms and satp writes drop global entries
    'no_global_filter': ('!(inval.nonglobal_only && entries_Q1H[i].pte_flags',
                         '!(1\'b0 && entries_Q1H[i].pte_flags'),
    # The request cycle's lookup mask removed (stale hit at T+1)
    'no_lookup_mask': ('assign result.match     = |match_vec && !inval.valid;',
                       'assign result.match     = |match_vec;'),
}


def variant(name):
    text = (ROOT / TLB).read_text()
    if name == 'original':
        return text
    old, new = MUTANTS[name]
    assert text.count(old) == 1, (name, text.count(old))
    return text.replace(old, new)


def registry(name):
    base = json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())['targets'][TARGET]
    source = f'{OUT}/{name}/{TLB}'
    path = ROOT / source
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(variant(name))
    target = dict(base, sources=[source if s == TLB else s for s in base['sources']])
    reg = ROOT / OUT / name / 'targets.json'
    reg.write_text(json.dumps({'schema_version': json.loads((ROOT / 'src/nand2linux/cfg/targets.json').read_text())['schema_version'],
                               'targets': {TARGET: target}}, indent=2))
    return reg.relative_to(ROOT)


def run(name, action):
    reg = registry(name)
    cmd = [sys.executable, 'tools/build/build.py', '--registry', str(reg),
           '--workdir', f'{OUT}/{name}/build', action, TARGET]
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    (ROOT / OUT / name / 'run.log').write_text(result.stdout + result.stderr)
    return result.returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--plan', action='store_true', help='write the mutants and plan only')
    parser.add_argument('--only', choices=['original', *MUTANTS])
    args = parser.parse_args(argv)
    names = [args.only] if args.only else ['original', *MUTANTS]
    ok = True
    for name in names:
        rc = run(name, 'plan' if args.plan else 'test')
        want_pass = name == 'original' or args.plan
        verdict = (rc == 0) == want_pass
        ok &= verdict
        print(f'{name}: rc={rc} {"as required" if verdict else "WRONG"}'
              f' ({"must pass" if want_pass else "must fail"})')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
