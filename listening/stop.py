from lessons.sessions import require_text, transaction
from listening.ledger import record_stop, require_session


def stop_listen(listening, listen_id):
    require_text(listen_id, 'listen_id')
    with transaction(listening, write=True):
        session = require_session(listening, listen_id)
        if session.stop_at is not None:
            return session
        return record_stop(listening, session)
