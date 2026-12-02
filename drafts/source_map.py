from dataclasses import dataclass

from takes.excerpts import Excerpt


@dataclass(frozen=True)
class SourceSpan:
    ordinal: int
    take_id: int
    start: int
    end: int
    draft_start: int
    draft_end: int

    @property
    def identity(self):
        return self.take_id, self.start, self.end


def build_source_map(excerpts: tuple[Excerpt, ...]):
    spans = []
    offset = 0
    for ordinal, excerpt in enumerate(excerpts, 1):
        next_offset = offset + excerpt.end - excerpt.start
        spans.append(SourceSpan(
            ordinal, excerpt.take_id, excerpt.start, excerpt.end, offset, next_offset
        ))
        offset = next_offset
    return tuple(spans)
