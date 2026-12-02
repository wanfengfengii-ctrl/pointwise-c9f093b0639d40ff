"""Business operations for controlled handout batches and station pickups.

State machine (classroom ledger):

* ``original`` -- batch opened, load piece issued; classroom hands R1 only to
  non-delegated students, delegated R1 handling lives at the branch.
* ``pending``  -- one replacement accepted (R2); non-delegated students may
  first-take R2 at the classroom; delegated classroom first-take waits (202).
* ``complete`` -- a branch confirmation accounting for every delegated student
  has been verified; the published ``policy`` decides where residual R2
  first-takes are allowed.

The branch ledger follows the forwarded load/switch pieces and keeps its own
first-execution records. Delivery is established when the local transaction
commits; a lost HTTP reply never undoes it.
"""
from dataclasses import asdict
import json
import os

from lessons.sessions import BusinessError, require_text, transaction
from release.receipts import decode_receipt
from release.store import get_release
from handout import artifacts
from handout.store import (
    BatchRow,
    get_batch,
    get_branch_batch,
    get_pickup,
    get_student_pickup,
    insert_batch,
    insert_branch_batch,
    insert_pickup,
    list_student_pickups,
    mark_branch_switched,
    update_batch_complete,
    update_batch_replace,
)


class HandoutWaiting(Exception):
    """Raised when a first-pickup or switch cannot succeed yet (HTTP 202)."""

    def __init__(self, payload):
        super().__init__(payload.get('status', 'waiting'))
        self.payload = payload


def json_native(value):
    return json.loads(json.dumps(value, ensure_ascii=False))


def receipt_dict(releases, release_id):
    record = get_release(releases, release_id)
    if record is None:
        raise BusinessError(404, 'no_release', 'no signed release has this number')
    return json_native(asdict(decode_receipt(record.payload))), record


def _payload_object(payload):
    if not isinstance(payload, dict):
        raise BusinessError(400, 'invalid_json', 'body must be a UTF-8 JSON object')
    return payload


def _exact_fields(payload, *fields):
    if payload.keys() != set(fields):
        raise BusinessError(400, 'invalid_fields',
                            'request requires exactly: ' + ', '.join(fields))


def _student_list(value, field):
    if not isinstance(value, list) or not value:
        raise BusinessError(400, 'invalid_field', f'{field} must be a nonempty student id array')
    result = []
    seen = set()
    for student_id in value:
        require_text(student_id, f'{field} entry')
        if student_id in seen:
            raise BusinessError(400, 'invalid_field', f'{field} must not contain duplicates')
        seen.add(student_id)
        result.append(student_id)
    return tuple(result)


def resolve_policy(payload):
    if 'policy' in payload:
        policy = payload['policy']
    else:
        policy = os.environ.get('POINTWISE_HANDOUT_POLICY', 'branch')
    if not isinstance(policy, str) or policy not in ('branch', 'classroom'):
        raise BusinessError(400, 'invalid_policy', 'policy must be "branch" or "classroom"')
    return policy


# ---------------------------------------------------------------------------
# Classroom: open a batch
# ---------------------------------------------------------------------------

def create_batch(handout, releases, payload):
    _payload_object(payload)
    allowed = {'batch_id', 'release_id', 'students', 'delegated', 'policy'}
    if not set(payload) <= allowed:
        raise BusinessError(400, 'invalid_fields', 'unknown field in batch creation')
    batch_id = require_text(payload.get('batch_id'), 'batch_id')
    release_id = require_text(payload.get('release_id'), 'release_id')
    students = _student_list(payload.get('students'), 'students')
    delegated = _student_list(payload.get('delegated'), 'delegated')
    delegated_set = set(delegated)
    if not delegated_set.issubset(set(students)):
        raise BusinessError(400, 'invalid_field', 'delegated students must be a subset of students')
    policy = resolve_policy(payload)

    with transaction(handout, write=True):
        existing = get_batch(handout, batch_id)
        if existing is not None:
            same = (
                existing.original_release_id == release_id
                and existing.students == students
                and existing.delegated == delegated
                and existing.policy == policy
            )
            if not same:
                raise BusinessError(409, 'batch_conflict',
                                    'batch number already names another roster or original release')
            return {'batch_id': batch_id, 'load': existing.load_artifact}

        receipt, record = receipt_dict(releases, release_id)
        if not record.controlled:
            raise BusinessError(409, 'not_controlled',
                                'a handout batch requires a controlled original release')
        load = artifacts.build_load(
            batch_id=batch_id, policy=policy, receipt=receipt, delegated=delegated,
        )
        row = BatchRow(
            batch_id=batch_id, lesson_id=record.lesson_id,
            original_release_id=release_id, replace_id=None,
            correction_release_id=None, policy=policy, state='original',
            students=students, delegated=delegated, load_artifact=load,
            switch_artifact=None, confirmation_artifact=None, confirmed=None,
        )
        insert_batch(handout, row)
    return {'batch_id': batch_id, 'load': load}


# ---------------------------------------------------------------------------
# Branch: install the original piece
# ---------------------------------------------------------------------------

def load_batch(handout, path_batch_id, payload):
    _payload_object(payload)
    _exact_fields(payload, 'load')
    parsed = artifacts.parse_load(payload['load'], path_batch_id)
    bid = parsed['batch_id']
    with transaction(handout, write=True):
        existing = get_branch_batch(handout, bid)
        if existing is not None:
            if artifacts.canonical(existing.load_artifact) != artifacts.canonical(parsed['artifact']):
                raise BusinessError(409, 'load_conflict',
                                    'batch already has a different load piece installed')
            return {'batch_id': bid}
        insert_branch_batch(
            handout, batch_id=bid, policy=parsed['policy'], delegated=parsed['delegated'],
            load_artifact=parsed['artifact'], original_receipt=parsed['receipt'],
        )
    return {'batch_id': bid}


# ---------------------------------------------------------------------------
# Classroom: accept the one correction
# ---------------------------------------------------------------------------

def replace_batch(handout, releases, path_batch_id, payload):
    _payload_object(payload)
    _exact_fields(payload, 'replace_id', 'release_id')
    replace_id = require_text(payload.get('replace_id'), 'replace_id')
    correction_id = require_text(payload.get('release_id'), 'release_id')

    with transaction(handout, write=True):
        batch = get_batch(handout, path_batch_id)
        if batch is None:
            raise BusinessError(404, 'unknown_batch', 'handout batch was not found')

        if batch.replace_id is not None:
            if batch.replace_id == replace_id and batch.correction_release_id == correction_id:
                return {
                    'batch_id': batch.batch_id,
                    'replace_id': batch.replace_id,
                    'state': batch.state,
                    'switch': batch.switch_artifact,
                }
            raise BusinessError(409, 'replace_conflict',
                                'each batch can be replaced at most once; parameters conflict')

        receipt, record = receipt_dict(releases, correction_id)
        if not record.controlled:
            raise BusinessError(409, 'not_controlled',
                                'the corrected release must be a controlled release')
        if record.lesson_id != batch.lesson_id:
            raise BusinessError(409, 'lesson_mismatch',
                                'the corrected release must belong to the same lesson as the original')
        if correction_id == batch.original_release_id:
            raise BusinessError(409, 'same_release',
                                'the corrected release must have a different release number')
        switch = artifacts.build_switch(
            batch_id=batch.batch_id, replace_id=replace_id,
            policy=batch.policy, receipt=receipt,
        )
        update_batch_replace(
            handout, batch.batch_id, replace_id, correction_id, switch,
        )
        state = 'pending'
    return {'batch_id': batch.batch_id, 'replace_id': replace_id,
            'state': state, 'switch': switch}


# ---------------------------------------------------------------------------
# Branch: apply the switch and produce the confirmation
# ---------------------------------------------------------------------------

def switch_batch(handout, path_batch_id, payload):
    _payload_object(payload)
    _exact_fields(payload, 'switch')
    parsed = artifacts.parse_switch(payload['switch'], path_batch_id)
    bid = parsed['batch_id']

    with transaction(handout, write=True):
        branch = get_branch_batch(handout, bid)
        if branch is None:
            # The original piece has not been installed yet; the staff operator
            # may retry the same switch after loading. Nothing is committed.
            raise HandoutWaiting({
                'batch_id': bid,
                'replace_id': parsed['replace_id'],
                'status': 'awaiting_load',
            })

        if branch.switched:
            if branch.replace_id == parsed['replace_id']:
                return {
                    'batch_id': bid,
                    'replace_id': branch.replace_id,
                    'confirmation': branch.confirmation_artifact,
                }
            raise BusinessError(409, 'switch_conflict',
                                'branch already switched this batch with another replace')

        if parsed['policy'] != branch.policy:
            raise BusinessError(409, 'artifact_mismatch',
                                'switch policy disagrees with the published batch policy')

        r1_receipt = branch.original_receipt
        r2_receipt = parsed['receipt']
        local_pickups = list_student_pickups(handout, bid)
        old_by_student = {row.student_id: row for row in local_pickups}

        entries = []
        confirmed = {}
        for student_id in branch.delegated:
            old = old_by_student.get(student_id)
            if old is not None:
                # Established old-version first execution at this station wins:
                # keep the real R1 receipt and terminate every other old claim.
                confirmed[student_id] = r1_receipt
                entries.append({
                    'student_id': student_id,
                    'kind': 'receipt',
                    'pickup_id': old.pickup_id,
                    'site': old.site,
                    'release_id': old.release_id,
                    'receipt': r1_receipt,
                })
            else:
                # No old first execution: the residual first-take site is the
                # policy announced for the whole service at switch time.
                confirmed[student_id] = branch.policy
                entries.append({
                    'student_id': student_id,
                    'kind': 'site',
                    'pickup_site': branch.policy,
                })

        confirmation = artifacts.build_confirmation(
            batch_id=bid, replace_id=parsed['replace_id'],
            policy=branch.policy, entries=entries,
        )
        mark_branch_switched(
            handout, branch, parsed['artifact'], r2_receipt,
            confirmation, confirmed,
        )
    return {'batch_id': bid, 'replace_id': parsed['replace_id'],
            'confirmation': confirmation}


# ---------------------------------------------------------------------------
# Classroom: verify the branch accounting and close the batch
# ---------------------------------------------------------------------------

def confirm_batch(handout, releases, path_batch_id, payload):
    _payload_object(payload)
    _exact_fields(payload, 'confirmation')
    parsed = artifacts.parse_confirmation(payload['confirmation'], path_batch_id)
    bid = parsed['batch_id']

    with transaction(handout, write=True):
        batch = get_batch(handout, bid)
        if batch is None:
            raise BusinessError(404, 'unknown_batch', 'handout batch was not found')
        if batch.replace_id is None or batch.state == 'original':
            raise BusinessError(409, 'no_replace', 'batch has no accepted replacement to confirm')

        if batch.state == 'complete':
            if artifacts.canonical(batch.confirmation_artifact) == artifacts.canonical(parsed['artifact']):
                return {'batch_id': bid, 'replace_id': batch.replace_id, 'state': 'complete'}
            raise BusinessError(409, 'confirmation_conflict',
                                'batch already completed with another confirmation')

        if parsed['replace_id'] != batch.replace_id:
            raise BusinessError(409, 'artifact_mismatch',
                                'confirmation replace id does not match the accepted replacement')
        if parsed['policy'] != batch.policy:
            raise BusinessError(409, 'artifact_mismatch',
                                'confirmation policy disagrees with the published batch policy')

        r1_receipt, _ = receipt_dict(releases, batch.original_release_id)
        delegated = set(batch.delegated)
        accounted = {}
        for entry in parsed['entries']:
            if not isinstance(entry, dict):
                raise BusinessError(400, 'invalid_artifact', 'confirmation entries must be objects')
            student_id = require_text(entry.get('student_id'), 'confirmation.student_id')
            if student_id not in delegated:
                raise BusinessError(409, 'artifact_mismatch',
                                    'confirmation accounts for a student outside the delegated roster')
            if student_id in accounted:
                raise BusinessError(409, 'artifact_mismatch',
                                    'confirmation accounts for the same student twice')
            kind = entry.get('kind')
            if kind == 'receipt':
                receipt = entry.get('receipt')
                if not isinstance(receipt, dict) or receipt.get('release_id') != r1_receipt['release_id']:
                    raise BusinessError(409, 'artifact_mismatch',
                                        'old-version confirmation must carry the original receipt')
                if receipt.get('samples') != r1_receipt['samples']:
                    raise BusinessError(409, 'artifact_mismatch',
                                        'old-version receipt samples do not match the signed original')
                accounted[student_id] = json_native(receipt)
            elif kind == 'site':
                site = entry.get('pickup_site')
                if site not in ('branch', 'classroom'):
                    raise BusinessError(400, 'invalid_artifact',
                                        'confirmation pickup_site must be branch or classroom')
                if site != batch.policy:
                    raise BusinessError(409, 'artifact_mismatch',
                                        'residual pickup site disagrees with the published policy')
                accounted[student_id] = site
            else:
                raise BusinessError(400, 'invalid_artifact',
                                    'confirmation entry kind must be receipt or site')

        if set(accounted) != delegated:
            missing = sorted(delegated - set(accounted))
            raise BusinessError(409, 'confirmation_incomplete',
                                'confirmation must account for every delegated student',
                                {'missing_students': missing})

        update_batch_complete(handout, bid, parsed['artifact'], accounted)
        replace_id = batch.replace_id
    return {'batch_id': bid, 'replace_id': replace_id, 'state': 'complete'}


# ---------------------------------------------------------------------------
# Classroom: read-only batch view
# ---------------------------------------------------------------------------

def get_batch_view(handout, path_batch_id):
    batch = get_batch(handout, path_batch_id)
    if batch is None:
        raise BusinessError(404, 'unknown_batch', 'handout batch was not found')
    current_release = (
        batch.correction_release_id if batch.state != 'original'
        else batch.original_release_id
    )
    return {
        'batch_id': batch.batch_id,
        'release_id': current_release,
        'policy': batch.policy,
        'state': batch.state,
        'confirmed': batch.confirmed or {},
    }


# ---------------------------------------------------------------------------
# Pickups (both stations; no staff header -- the counter verifies identity)
# ---------------------------------------------------------------------------

def _first_execution(*, batch_id, student_id, pickup_id, site, receipt):
    return {
        'batch_id': batch_id,
        'student_id': student_id,
        'pickup_id': pickup_id,
        'site': site,
        'release_id': receipt['release_id'],
        'samples': list(receipt['samples']),
        'source': receipt,
    }


def _replay_or_conflict(db, batch_id, pickup_id, student_id):
    existing = get_pickup(db, batch_id, pickup_id)
    if existing is not None:
        if existing.student_id != student_id:
            raise BusinessError(409, 'pickup_conflict',
                                'pickup number already bound to another student')
        return existing.response
    prior = get_student_pickup(db, batch_id, student_id)
    if prior is not None:
        raise BusinessError(409, 'pickup_conflict',
                            'student already has a first execution in this batch')
    return None


def _classroom_pickup(handout, releases, batch, student_id, pickup_id):
    students = set(batch.students)
    delegated = set(batch.delegated)
    if student_id not in students:
        raise BusinessError(409, 'student_not_in_batch',
                            'student is not on this batch roster')

    replay = _replay_or_conflict(handout, batch.batch_id, pickup_id, student_id)
    if replay is not None:
        return replay

    if student_id in delegated:
        if batch.state == 'pending':
            raise HandoutWaiting({
                'batch_id': batch.batch_id,
                'student_id': student_id,
                'state': 'pending',
                'status': 'awaiting_confirmation',
            })
        if batch.state == 'original':
            # Delegated R1 handling belongs to the entrusted branch station.
            raise BusinessError(409, 'delegated_to_branch',
                                'delegated student takes the original at the branch station')
        mark = (batch.confirmed or {}).get(student_id)
        if isinstance(mark, dict):
            raise BusinessError(409, 'already_delivered',
                                'delegated student already retained the original at the branch')
        if mark != 'classroom':
            raise BusinessError(409, 'remaining_at_branch',
                                'remaining pickup for this delegated student stays at the branch')
        receipt, _ = receipt_dict(releases, batch.correction_release_id)
        site = 'classroom'
    else:
        if batch.state == 'original':
            release_id = batch.original_release_id
        else:
            release_id = batch.correction_release_id
        receipt, _ = receipt_dict(releases, release_id)
        site = 'classroom'

    execution = _first_execution(
        batch_id=batch.batch_id, student_id=student_id, pickup_id=pickup_id,
        site=site, receipt=receipt,
    )
    insert_pickup(handout, execution)
    return execution


def _branch_pickup(handout, branch, student_id, pickup_id):
    delegated = set(branch.delegated)
    if student_id not in delegated:
        raise BusinessError(409, 'not_delegated',
                            'branch only serves students delegated to it for this batch')

    replay = _replay_or_conflict(handout, branch.batch_id, pickup_id, student_id)
    if replay is not None:
        return replay

    if not branch.switched:
        # Before the switch is applied the locally installed original is the
        # only deliverable version; old qualification stays fully open.
        receipt = branch.original_receipt
        execution = _first_execution(
            batch_id=branch.batch_id, student_id=student_id, pickup_id=pickup_id,
            site='branch', receipt=receipt,
        )
        insert_pickup(handout, execution)
        return execution

    mark = (branch.accounting or {}).get(student_id)
    if isinstance(mark, dict):
        # The switch snapshot recorded an actual old first execution; the
        # student-uniqueness check above normally catches the new number.
        raise BusinessError(409, 'already_delivered',
                            'student already retained the original at this station')
    if mark == 'branch':
        receipt = branch.r2_receipt
        if receipt is None:
            raise BusinessError(409, 'switch_incomplete', 'switch carries no corrected release')
        execution = _first_execution(
            batch_id=branch.batch_id, student_id=student_id, pickup_id=pickup_id,
            site='branch', receipt=receipt,
        )
        insert_pickup(handout, execution)
        return execution
    # policy == classroom: after the switch the branch may not open R2 first
    # deliveries for these returned students.
    raise BusinessError(409, 'returned_to_classroom',
                        'remaining pickup for this student was returned to the classroom')


def pickup(handout, releases, payload):
    _payload_object(payload)
    _exact_fields(payload, 'batch_id', 'student_id', 'pickup_id')
    batch_id = require_text(payload.get('batch_id'), 'batch_id')
    student_id = require_text(payload.get('student_id'), 'student_id')
    pickup_id = require_text(payload.get('pickup_id'), 'pickup_id')

    with transaction(handout, write=True):
        classroom_batch = get_batch(handout, batch_id)
        if classroom_batch is not None:
            return _classroom_pickup(
                handout, releases, classroom_batch, student_id, pickup_id,
            )
        branch_batch = get_branch_batch(handout, batch_id)
        if branch_batch is not None:
            return _branch_pickup(handout, branch_batch, student_id, pickup_id)
    raise BusinessError(404, 'unknown_batch', 'handout batch was not found at this station')
