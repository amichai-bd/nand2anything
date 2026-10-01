"""Resource-specific campaign quarantine in the shared history store.

Legacy automated campaigns consume host CPU. Physical campaigns must name
their device resources; missing or malformed physical identity is a global
hold, never an assumption that the device is free.
"""
import json


CPU = 'host:cpu'
UNKNOWN = '*'


def valid_resource(value):
    return (isinstance(value, str) and bool(value) and value == value.strip()
            and ':' in value and all(value.split(':', 1))
            and not any(ord(c) < 32 or 127 <= ord(c) <= 159 for c in value))


def resources(preview):
    if 'kind' not in preview or preview.get('kind') == 'automated':
        return frozenset((CPU,))
    if preview.get('kind') != 'physical':
        return frozenset((UNKNOWN,))
    declared = preview.get('resources')
    if (not isinstance(declared, list) or not declared
            or any(not valid_resource(item) for item in declared)):
        return frozenset((UNKNOWN,))
    return frozenset(declared)


def conflicts(first, second):
    return bool(UNKNOWN in first or UNKNOWN in second or first & second)


def held_campaigns(store, requested):
    """Read holds only. Never reconcile processes, release resources or replay."""
    blocked = []
    for row in store.db.execute('SELECT id,preview FROM campaigns WHERE hold=1'):
        try:
            declared = resources(json.loads(row['preview']))
        except (TypeError, ValueError, AttributeError):
            declared = frozenset((UNKNOWN,))
        if conflicts(requested, declared):
            blocked.append(row['id'])
    return blocked
