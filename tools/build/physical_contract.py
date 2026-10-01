"""Pure approval contract for trusted physical-action adapters.

Adapters own the finite action registry and collect fresh identity, hash and
ownership observations. This module does not probe, hash files, lock resources,
execute commands or grant permission. Consumers must store the launch-confirmed
preview and revalidate it with fresh adapter observations before each action.
"""
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import re
from .campaign_resources import valid_resource


@dataclass(frozen=True)
class Action:
    """One trusted adapter's resolved action, never a user-supplied command.

    Required artifact/tool names refer to the supplied hash mappings. The
    executable at argv[0] is always required, including a Python launcher;
    adapters also declare nested native tools and relevant script inputs.
    """
    id: str
    owner: str
    spec: str
    argv: tuple[str, ...]
    resources: tuple[str, ...]
    effects: tuple[str, ...]
    timeout: float
    safe_cancel: str
    required_images: tuple[str, ...] = ()
    required_inputs: tuple[str, ...] = ()
    required_tools: tuple[str, ...] = ()


def _text(value, field):
    if not isinstance(value, str) or not value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError(f'{field} must be nonempty text without controls')


def _names(value, field, *, nonempty=False):
    if not isinstance(value, (list, tuple)) or (nonempty and not value):
        raise ValueError(f'{field} must be an ordered sequence')
    for item in value:
        _text(item, field)
    if len(set(value)) != len(value):
        raise ValueError(f'{field} contains duplicate identities')


def _hashes(value, field):
    if not isinstance(value, dict):
        raise ValueError(f'{field} must be a hash mapping')
    for name, digest in value.items():
        _text(name, field)
        if not isinstance(digest, str) or re.fullmatch('[0-9a-f]{64}', digest) is None:
            raise ValueError(f'{field} contains a missing or malformed SHA-256')


def _action(action):
    if not isinstance(action, Action):
        raise ValueError('registered action must be an Action descriptor')
    for name in ('id', 'owner', 'spec'):
        _text(getattr(action, name), name)
    if not isinstance(action.argv, (tuple, list)) or not action.argv:
        raise ValueError('argv must be a nonempty argument sequence, never shell text')
    for arg in action.argv:
        _text(arg, 'argv')
    for name in ('resources', 'effects', 'required_images', 'required_inputs', 'required_tools'):
        _names(getattr(action, name), name, nonempty=name in ('resources', 'effects'))
    if not all(valid_resource(item) for item in action.resources):
        raise ValueError('resources must be canonical namespaced identities without controls')
    try:
        finite_timeout = type(action.timeout) in (int, float) and math.isfinite(action.timeout)
    except OverflowError:
        finite_timeout = False
    if not finite_timeout or action.timeout <= 0:
        raise ValueError('timeout must be finite and positive')
    if action.safe_cancel not in ('safe-boundary', 'finish-active'):
        raise ValueError('safe_cancel must name the adapter cancellation boundary')


def _digest(plan):
    """Canonical JSON also detaches caller-owned mutable containers."""
    encoded = json.dumps(plan, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(encoded.encode()).hexdigest(), json.loads(encoded)


def preview(registry, action_ids, *, campaign_id, device, images, tools, inputs, ownership):
    """Build an ordered preview from registered IDs and adapter observations.

    Registry and observations must come from trusted adapters, not request JSON.
    A busy/unknown resource remains visible here; validation refuses admission.
    Ownership maps stable resource identities to ``free``, ``busy``, ``unknown``
    (unresolved) or ``unobserved`` (no live acquisition attempted). Observations
    have their own integrity digest, separate from immutable launch intent.
    Device identity is exactly ``device``, ``cable`` and ``chain``. Artifact and
    tool mappings bind names/paths to lowercase SHA-256 digests of observed bytes.
    """
    if not isinstance(registry, dict) or not registry:
        raise ValueError('a finite registered action mapping is required')
    for key, action in registry.items():
        _action(action)
        if key != action.id:
            raise ValueError('registered action identity mismatch')
    _names(action_ids, 'action_ids', nonempty=True)
    if any(identity not in registry for identity in action_ids):
        raise ValueError('unknown physical action')
    _text(campaign_id, 'campaign_id')
    if not isinstance(device, dict) or set(device) != {'device', 'cable', 'chain'}:
        raise ValueError('device, cable and chain identities are required')
    for name, value in device.items():
        _text(value, name)
    for name, value in (('images', images), ('tools', tools), ('inputs', inputs)):
        _hashes(value, name)
    actions = [registry[identity] for identity in action_ids]
    resources = sorted({resource for action in actions for resource in action.resources})
    if not isinstance(ownership, dict) or set(ownership) != set(resources):
        raise ValueError('ownership must cover exactly the selected resources')
    if any(value not in ('free', 'busy', 'unknown', 'unobserved') for value in ownership.values()):
        raise ValueError('invalid resource ownership observation')
    for action in actions:
        for name, required, values in (
                ('images', action.required_images, images),
                ('inputs', action.required_inputs, inputs),
                ('tools', (action.argv[0], *action.required_tools), tools)):
            if any(key not in values for key in required):
                raise ValueError(f'{action.id}: missing required {name}')
    plan = dict(kind='physical', campaign_id=campaign_id,
                actions=[asdict(action) for action in actions], resources=resources, device=device,
                images=images, tools=tools, inputs=inputs, ownership=ownership)
    observation_digest, detached = _digest(plan)
    digest, _ = _digest({key: value for key, value in plan.items() if key != 'ownership'})
    return detached | {'digest': digest, 'observation_digest': observation_digest}


def validate_approval(approved, registry, action_ids, **observations):
    """Return the fresh exact plan or refuse it without any side effects.

    ``approved`` is the server-stored launch confirmation, not a fresh client
    assertion. Re-derive the candidate from the trusted registry: self-hashing a
    substituted command never makes it eligible. Callers establish real exclusive
    ownership and handle check/use races; a ``free`` observation is not a lock.
    No plan comparison constitutes evidence of physical success or a safe stop.
    """
    current = preview(registry, action_ids, **observations)
    if not isinstance(approved, dict) or set(approved) != set(current):
        raise ValueError('missing or malformed physical approval')
    stored = {key: value for key, value in approved.items() if key not in ('digest', 'observation_digest')}
    try:
        observation_digest, _ = _digest(stored)
        digest, _ = _digest({key: value for key, value in stored.items() if key != 'ownership'})
    except (TypeError, ValueError, OverflowError) as error:
        raise ValueError('malformed physical approval') from error
    if (approved['observation_digest'] != observation_digest
            or approved['digest'] != digest or digest != current['digest']):
        raise ValueError('physical approval changed; review and confirm a new launch')
    initial = approved['ownership']
    if (not isinstance(initial, dict) or set(initial) != set(current['ownership'])
            or any(value not in ('free', 'unobserved') for value in initial.values())):
        raise ValueError('initial busy or unresolved ownership requires a new launch')
    blocked = [name for name, status in current['ownership'].items() if status != 'free']
    if blocked:
        raise ValueError('physical resource busy or ownership unknown: ' + ', '.join(blocked))
    return current
