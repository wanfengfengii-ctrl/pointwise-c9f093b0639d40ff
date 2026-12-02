from drafts.freeze import get_frozen_draft
from lessons.sessions import BusinessError, require_text, transaction
from listening.ledger import append_first_delivery, load_delivered_block, require_session


def next_block(materials, listening, listen_id, ordinal):
    require_text(listen_id, 'listen_id')
    if type(ordinal) is not int or ordinal < 1:
        raise BusinessError(400, 'invalid_ordinal', 'ordinal must be a positive integer')
    with transaction(listening, write=True):
        session = require_session(listening, listen_id)
        if ordinal <= session.last_ordinal:
            receipt = load_delivered_block(listening, listen_id, ordinal)
            if receipt is None:
                raise RuntimeError('committed delivery receipt is missing')
            return receipt
        if session.stop_at is not None:
            raise BusinessError(409, 'listen_stopped', 'the session cannot deliver a new block')
        if ordinal > session.block_count:
            raise BusinessError(400, 'invalid_ordinal', 'ordinal is outside the frozen draft')
        if ordinal != session.last_ordinal + 1:
            raise BusinessError(409, 'out_of_order', 'request the next block in sequence')
        draft = get_frozen_draft(materials, session.draft_id)
        return append_first_delivery(listening, session, draft.blocks[ordinal - 1])
