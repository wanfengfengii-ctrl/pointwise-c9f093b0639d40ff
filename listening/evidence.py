from dataclasses import dataclass

from lessons.sessions import transaction
from listening.ledger import (
    DeliveryReceipt,
    ListenSession,
    iter_committed_deliveries,
    read_lesson_sessions,
)


@dataclass(frozen=True)
class CommittedListen:
    session: ListenSession
    deliveries: tuple[DeliveryReceipt, ...]


def read_committed_listens(listening, lesson_id):
    with transaction(listening, write=False):
        return tuple(
            CommittedListen(session, tuple(iter_committed_deliveries(listening, session.listen_id)))
            for session in read_lesson_sessions(listening, lesson_id)
        )
