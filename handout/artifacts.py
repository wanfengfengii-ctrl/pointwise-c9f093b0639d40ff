"""Opaque-but-self-contained pieces forwarded between the two stations.

The staff operator relays these JSON objects verbatim over HTTP; each station
still validates kind, batch binding and the business facts it carries.
"""
from lessons.sessions import BusinessError, require_text
from handout.store import POLICIES

LOAD_KIND = 'handout-load'
SWITCH_KIND = 'handout-switch'
CONFIRMATION_KIND = 'handout-confirmation'


def _object(payload, field):
    if not isinstance(payload, dict):
        raise BusinessError(400, 'invalid_artifact', f'{field} must be a JSON object')
    return payload


def _string_list(value, field, *, nonempty=True):
    if not isinstance(value, list) or (nonempty and not value):
        raise BusinessError(400, 'invalid_field', f'{field} must be a nonempty string array')
    items = []
    seen = set()
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise BusinessError(400, 'invalid_field', f'{field} entries must be nonblank strings')
        if item in seen:
            raise BusinessError(400, 'invalid_field', f'{field} must not contain duplicates')
        seen.add(item)
        items.append(item)
    return tuple(items)


def _receipt(value, field):
    receipt = _object(value, field)
    for key in ('release_id', 'lesson_id', 'draft_id', 'sample_rate', 'samples', 'witnesses'):
        if key not in receipt:
            raise BusinessError(400, 'invalid_artifact', f'{field} is missing {key}')
    require_text(receipt['release_id'], f'{field}.release_id')
    samples = receipt['samples']
    if not isinstance(samples, list) or not samples or not all(
        type(sample) is int for sample in samples
    ):
        raise BusinessError(400, 'invalid_artifact', f'{field}.samples must be a nonempty integer list')
    return receipt


def validate_policy(value):
    if value not in POLICIES:
        raise BusinessError(400, 'invalid_policy', 'policy must be "branch" or "classroom"')
    return value


def build_load(*, batch_id, policy, receipt, delegated):
    return {
        'kind': LOAD_KIND,
        'batch_id': batch_id,
        'policy': policy,
        'original_release_id': receipt['release_id'],
        'receipt': receipt,
        'delegated': list(delegated),
    }


def parse_load(payload, path_batch_id):
    artifact = _object(payload, 'load')
    if artifact.get('kind') != LOAD_KIND:
        raise BusinessError(400, 'invalid_artifact', 'load piece has the wrong kind')
    batch_id = require_text(artifact.get('batch_id'), 'load.batch_id')
    if batch_id != path_batch_id:
        raise BusinessError(409, 'artifact_mismatch', 'load piece belongs to another batch')
    policy = validate_policy(artifact.get('policy'))
    receipt = _receipt(artifact.get('receipt'), 'load.receipt')
    delegated = _string_list(artifact.get('delegated'), 'load.delegated')
    if receipt['release_id'] != artifact.get('original_release_id'):
        raise BusinessError(409, 'artifact_mismatch', 'load original release id disagrees with receipt')
    return {
        'batch_id': batch_id, 'policy': policy, 'receipt': receipt,
        'delegated': delegated, 'artifact': artifact,
    }


def build_switch(*, batch_id, replace_id, policy, receipt):
    return {
        'kind': SWITCH_KIND,
        'batch_id': batch_id,
        'replace_id': replace_id,
        'policy': policy,
        'correction_release_id': receipt['release_id'],
        'receipt': receipt,
    }


def parse_switch(payload, path_batch_id):
    artifact = _object(payload, 'switch')
    if artifact.get('kind') != SWITCH_KIND:
        raise BusinessError(400, 'invalid_artifact', 'switch piece has the wrong kind')
    batch_id = require_text(artifact.get('batch_id'), 'switch.batch_id')
    if batch_id != path_batch_id:
        raise BusinessError(409, 'artifact_mismatch', 'switch piece belongs to another batch')
    replace_id = require_text(artifact.get('replace_id'), 'switch.replace_id')
    policy = validate_policy(artifact.get('policy'))
    receipt = _receipt(artifact.get('receipt'), 'switch.receipt')
    if receipt['release_id'] != artifact.get('correction_release_id'):
        raise BusinessError(409, 'artifact_mismatch', 'switch correction release id disagrees with receipt')
    return {
        'batch_id': batch_id, 'replace_id': replace_id, 'policy': policy,
        'receipt': receipt, 'artifact': artifact,
    }


def build_confirmation(*, batch_id, replace_id, policy, entries):
    return {
        'kind': CONFIRMATION_KIND,
        'batch_id': batch_id,
        'replace_id': replace_id,
        'policy': policy,
        'entries': entries,
    }


def parse_confirmation(payload, path_batch_id):
    artifact = _object(payload, 'confirmation')
    if artifact.get('kind') != CONFIRMATION_KIND:
        raise BusinessError(400, 'invalid_artifact', 'confirmation piece has the wrong kind')
    batch_id = require_text(artifact.get('batch_id'), 'confirmation.batch_id')
    if batch_id != path_batch_id:
        raise BusinessError(409, 'artifact_mismatch', 'confirmation piece belongs to another batch')
    replace_id = require_text(artifact.get('replace_id'), 'confirmation.replace_id')
    policy = validate_policy(artifact.get('policy'))
    entries = artifact.get('entries')
    if not isinstance(entries, list) or not entries:
        raise BusinessError(400, 'invalid_artifact', 'confirmation.entries must be a nonempty list')
    return {
        'batch_id': batch_id, 'replace_id': replace_id, 'policy': policy,
        'entries': entries, 'artifact': artifact,
    }


def canonical(value):
    import json
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
