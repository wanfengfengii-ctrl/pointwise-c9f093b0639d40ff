from dataclasses import dataclass

from drafts.seams import Seam, build_seams
from drafts.source_map import SourceSpan, build_source_map
from lessons.sessions import BusinessError
from takes.catalog import get_take
from takes.excerpts import Excerpt, extract_excerpt


@dataclass(frozen=True)
class AssembledDraft:
    excerpts: tuple[Excerpt, ...]
    source_map: tuple[SourceSpan, ...]
    seams: tuple[Seam, ...]


def assemble_draft(db, lesson_id, selections):
    if not isinstance(selections, (list, tuple)) or not selections:
        raise BusinessError(400, 'invalid_excerpts', 'excerpts must be a nonempty ordered list')
    excerpts = []
    for selection in selections:
        if not isinstance(selection, dict) or selection.keys() != {'take_id', 'start', 'end'}:
            raise BusinessError(400, 'invalid_excerpt', 'each excerpt requires take_id, start and end')
        take = get_take(db, selection['take_id'])
        excerpts.append(extract_excerpt(take, lesson_id, selection['start'], selection['end']))
    excerpts = tuple(excerpts)
    source_map = build_source_map(excerpts)
    return AssembledDraft(excerpts, source_map, build_seams(source_map))
