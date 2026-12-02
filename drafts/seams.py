from dataclasses import dataclass
from itertools import pairwise

from drafts.source_map import SourceSpan


@dataclass(frozen=True)
class SeamKey:
    left: tuple[int, int, int]
    right: tuple[int, int, int]

    @classmethod
    def between(cls, left: SourceSpan, right: SourceSpan):
        return cls(left.identity, right.identity)

    @classmethod
    def from_payload(cls, payload):
        return cls(tuple(payload['left']), tuple(payload['right']))


@dataclass(frozen=True)
class Seam:
    left_ordinal: int
    right_ordinal: int
    offset: int
    key: SeamKey

    @classmethod
    def from_payload(cls, payload):
        return cls(payload['left_ordinal'], payload['right_ordinal'], payload['offset'],
                   SeamKey.from_payload(payload['key']))


def build_seams(source_map: tuple[SourceSpan, ...]):
    return tuple(
        Seam(left.ordinal, right.ordinal, right.draft_start, SeamKey.between(left, right))
        for left, right in pairwise(source_map)
    )
