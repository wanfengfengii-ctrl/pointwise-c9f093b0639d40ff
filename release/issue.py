from drafts.freeze import get_frozen_draft
from drafts.render import join_blocks
from lessons.sessions import BusinessError, require_record_id, require_text, transaction
from listening.evidence import read_committed_listens
from release.eligibility import qualify_draft
from release.receipts import decode_receipt, encode_receipt, make_receipt
from release.store import StoredRelease, get_release, insert_release


def issue_draft(materials, listening, releases, release_id, draft_id, controlled=False):
    require_text(release_id, 'release_id')
    require_record_id(draft_id, 'draft_id')
    if type(controlled) is not bool:
        raise BusinessError(400, 'invalid_field', 'controlled must be a boolean')
    with transaction(releases, write=True):
        existing = get_release(releases, release_id)
        if existing is not None:
            if existing.draft_id != draft_id or bool(existing.controlled) != controlled:
                raise BusinessError(
                    409, 'release_conflict',
                    'release number already names another draft or controlled intent',
                )
            return decode_receipt(existing.payload)
        draft = get_frozen_draft(materials, draft_id)
        committed = read_committed_listens(listening, draft.lesson_id) if draft.seams else ()
        witnesses = qualify_draft(draft, committed)
        receipt = make_receipt(release_id, draft, join_blocks(draft.blocks), witnesses)
        insert_release(releases, StoredRelease(
            receipt.release_id, receipt.lesson_id, receipt.draft_id,
            encode_receipt(receipt), controlled,
        ))
    return receipt
