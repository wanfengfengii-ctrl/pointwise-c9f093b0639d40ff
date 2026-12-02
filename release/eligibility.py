from dataclasses import dataclass
from itertools import pairwise

from drafts.freeze import FrozenDraft
from drafts.seams import SeamKey
from lessons.sessions import BusinessError
from listening.evidence import CommittedListen


@dataclass(frozen=True)
class SeamWitness:
    target_left_ordinal: int
    target_right_ordinal: int
    target_offset: int
    listen_id: str
    listened_draft_id: int
    left_ordinal: int
    right_ordinal: int
    key: SeamKey

    @classmethod
    def from_payload(cls, payload):
        return cls(**{**payload, 'key': SeamKey.from_payload(payload['key'])})


def qualify_draft(draft: FrozenDraft, committed: tuple[CommittedListen, ...]):
    if not draft.seams:
        return ()
    needed = {seam.key for seam in draft.seams}
    origins = {}
    for listening in sorted(committed, key=lambda item: item.session.listen_id):
        session = listening.session
        if session.lesson_id != draft.lesson_id:
            continue
        for left, right in pairwise(listening.deliveries):
            if right.ordinal != left.ordinal + 1:
                continue
            key = SeamKey.between(left.block.source, right.block.source)
            if key in needed:
                origins.setdefault(key, (session.listen_id, session.draft_id, left.ordinal, right.ordinal))
    missing_offsets = [seam.offset for seam in draft.seams if seam.key not in origins]
    if missing_offsets:
        raise BusinessError(
            409, 'insufficient_evidence', 'some seams have no continuous committed listening',
            {'missing_offsets': missing_offsets},
        )
    witnesses = []
    for seam in draft.seams:
        listen_id, listened_draft_id, left, right = origins[seam.key]
        witnesses.append(SeamWitness(
            seam.left_ordinal, seam.right_ordinal, seam.offset,
            listen_id, listened_draft_id, left, right, seam.key,
        ))
    return tuple(witnesses)
