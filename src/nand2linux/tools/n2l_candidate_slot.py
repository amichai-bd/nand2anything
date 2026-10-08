"""Externally hash-approved candidate slot entry point; default is offline preview.

Validate the lexical manifest and complete candidate/driver source identity
BEFORE importing the ignored driver. No transport or device implementation.
"""
import argparse
from dataclasses import replace
import importlib.util
import json
from pathlib import Path

from . import n2l_dma_candidate as candidate

SCHEMA = 'n2l.capture-slot.v1'
ARGUMENTS = ('profile', 'binding_root', 'approved_sha256', 'confirmation', 'port',
             'cable', 'idcode', 'nonce', 'output', 'whole_seconds')
PRECONDITIONS = ('sole_owner', 'quiet_writers', 'no_queued_input', 'safe_foreground')


def read_slot(path, approved_sha256):
    raw = candidate._read(path, 2 << 20)
    if candidate._sha(raw) != approved_sha256:
        raise ValueError('externally reviewed exact slot manifest SHA required')
    slot = candidate._json(raw)
    candidate._keys(slot, ('schema', 'profile_sha256', 'ignored_sources', 'arguments', 'preconditions'))
    if slot['schema'] != SCHEMA:
        raise ValueError('unknown candidate slot schema')
    candidate._keys(slot['arguments'], ARGUMENTS)
    a = slot['arguments']
    if any(not isinstance(a[k], str) or not a[k] for k in ARGUMENTS if k != 'whole_seconds') or type(a['whole_seconds']) is not int or a['whole_seconds'] != 900:
        raise ValueError('explicit slot arguments and900s bound required')
    candidate._keys(slot['preconditions'], PRECONDITIONS)
    if any(not isinstance(v, str) or not v.strip() for v in slot['preconditions'].values()):
        raise ValueError('external quiet-writer/sole-owner precondition evidence required')
    candidate.lexical_path(a['profile']); candidate.lexical_path(a['binding_root'])
    candidate.lexical_path(a['output'])
    if a['approved_sha256'] != slot['profile_sha256']:
        raise ValueError('slot candidate profile differs')
    prepared, plan = candidate.read_plan(a['profile'], a['approved_sha256'], a['binding_root'],
                                         loader_ready=True, seconds=500.0)
    p = candidate._json(candidate._read(a['profile']))
    if slot['ignored_sources'] != p['ignored_sources'] or a['confirmation'] != plan['confirmation']:
        raise ValueError('slot driver sources or confirmation differ')
    return slot, prepared, plan


def load_driver(slot):
    # Verification above checked the ignored bytes; repeat immediately before
    # execution, retaining the supplied lexical paths rather than resolving them.
    a = slot['arguments']
    candidate.verify(a['profile'], a['approved_sha256'], a['binding_root'])
    path = candidate.ROOT/candidate.IGNORED_SOURCES[0]
    spec = importlib.util.spec_from_file_location('n2l_qualified_candidate_driver', path)
    driver = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(driver)
    return driver


def qualified_plan(path, approved_sha256):
    slot, prepared, plan = read_slot(path, approved_sha256)
    plan = dict(plan, slot_manifest_sha256=approved_sha256,
                slot_manifest_path=str(candidate.lexical_path(path)))
    plan['confirmation'] = candidate._sha(json.dumps(
        {k:v for k,v in plan.items() if k != 'confirmation'},
        sort_keys=True, separators=(',', ':')).encode())
    admission = replace(prepared.candidate, slot_path=str(candidate.lexical_path(path)),
                        slot_sha256=approved_sha256)
    return slot, candidate.dma.Prepared(prepared.images, prepared.source_sha256, admission), plan


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--slot-manifest', type=Path, required=True)
    parser.add_argument('--approved-slot-sha256', required=True)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--confirmation')
    parser.add_argument('--slot-id')
    parser.add_argument('--jp5-3v3-confirmed', action='store_true')
    a = parser.parse_args(argv)
    slot, prepared, plan = qualified_plan(a.slot_manifest, a.approved_slot_sha256)
    if a.confirmation is not None and a.confirmation != plan['confirmation']:
        raise ValueError('stale slot plan confirmation')
    arguments = dict(slot['arguments'], confirmation=plan['confirmation'])
    args = [x for k,v in arguments.items() for x in ('--'+k.replace('_','-'), str(v))]
    if a.execute:
        if not a.slot_id or not a.jp5_3v3_confirmed or a.confirmation != plan['confirmation']:
            raise ValueError('separate assigned physical slot and renewed voltage check required')
        args += ['--execute', '--slot-id', a.slot_id, '--jp5-3v3-confirmed']
    return load_driver(slot).main(args, slot=(slot, prepared, plan))


if __name__ == '__main__':
    main()
