from drafts.freeze import get_frozen_draft
from lessons.sessions import BusinessError, require_record_id, require_text, transaction
from listening.ledger import insert_session, load_session, read_lesson_sessions


def open_listen(materials, listening, listen_id, draft_id):
    require_text(listen_id, 'listen_id')
    require_record_id(draft_id, 'draft_id')
    with transaction(listening, write=True):
        current = load_session(listening, listen_id)
        if current is not None:
            if current.draft_id != draft_id:
                raise BusinessError(409, 'listen_conflict', 'listen number already names another draft')
            return current
        draft = get_frozen_draft(materials, draft_id)
        return insert_session(listening, listen_id, draft.lesson_id, draft_id, len(draft.blocks))


def list_lesson_listens(listening, lesson_id):
    return read_lesson_sessions(listening, lesson_id)
