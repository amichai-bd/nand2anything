"""Pure exact-inventory comparison of a cached full-compile log (fullcompile001: 91 subjects;
native02 at 053f9c5: 109 subjects); cannot grant native acceptance."""
import re

from src.nand2linux.tools.cached_warnings import WarningMismatch


def match_inventory(contract, log, *, returncode, stage_prefix):
    if contract.get('schema') != 'n2l.cached-native-full-warning-inventory.v1':
        raise WarningMismatch('wrong full-fit inventory schema')
    if returncode != 0:
        raise WarningMismatch('native tool exit is not zero')
    if not stage_prefix or not stage_prefix.endswith('/'):
        raise WarningMismatch('literal stage prefix required')
    actual=[]
    for raw in log.splitlines():
        line=raw.strip()
        if re.match(r'%?(?:Fatal |Internal )?Error(?:\s|:|\()',line,re.I):
            raise WarningMismatch('error diagnostic')
        if re.match(r'%?(?:Critical )?Warning(?:\s|:|\(|-)',line,re.I):
            match=re.fullmatch(r'Warning \((\d+)\): (.*)',line)
            if not match:
                raise WarningMismatch('unknown warning form')
            actual.append((int(match[1]),match[2].replace(stage_prefix,'')))
    expected=[(r['code'],r['message']) for r in contract['subjects']]
    # The population is the inventory's own: the sum of its per-code counts must
    # equal its subject list (91 for the historical fullcompile001, 109 for native02).
    total=sum(int(v) for v in contract['counts'].values())
    if len(expected)!=total or actual!=expected:
        raise WarningMismatch('new/missing/changed/duplicate/reordered warning')
    summary=f'Info (293000): Quartus Prime Full Compilation was successful. 0 errors, {total} warnings'
    if log.splitlines().count(summary)!=1:
        raise WarningMismatch('missing or changed terminal summary')
    versions=re.findall(r'^\s*Info: Version (.+)$',log,re.M)
    if not versions or any(not v.startswith('25.1std.0 Build 1129 ') for v in versions):
        raise WarningMismatch('unexpected native version')
    return {'status':'EXACT_INVENTORY_MATCH_ACCEPTANCE_PENDING','warnings':total,
            'unresolved_acceptance':list(contract['unresolved_acceptance'])}
