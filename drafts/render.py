from dataclasses import dataclass
from itertools import chain

from drafts.assembly import AssembledDraft
from drafts.source_map import SourceSpan


@dataclass(frozen=True)
class Block:
    samples: tuple[int, ...]
    source: SourceSpan

    @property
    def ordinal(self):
        return self.source.ordinal

    @classmethod
    def from_payload(cls, payload):
        return cls(tuple(payload['samples']), SourceSpan(**payload['source']))


def render_blocks(assembly: AssembledDraft):
    return tuple(
        Block(excerpt.samples, span)
        for excerpt, span in zip(assembly.excerpts, assembly.source_map, strict=True)
    )


def join_blocks(blocks):
    return tuple(chain.from_iterable(block.samples for block in blocks))
