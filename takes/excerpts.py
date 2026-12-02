from dataclasses import dataclass

from lessons.sessions import BusinessError
from takes.catalog import Take


@dataclass(frozen=True)
class Excerpt:
    take_id: int
    start: int
    end: int
    samples: tuple[int, ...]


def extract_excerpt(take: Take, lesson_id, start, end):
    if take.lesson_id != lesson_id:
        raise BusinessError(400, 'foreign_take', 'excerpt belongs to another lesson')
    if type(start) is not int or type(end) is not int:
        raise BusinessError(400, 'invalid_excerpt', 'excerpt endpoints must be integers')
    if not 0 <= start < end <= len(take.samples):
        raise BusinessError(400, 'invalid_excerpt', 'excerpt must be nonempty and within the original take')
    return Excerpt(take.take_id, start, end, take.samples[start:end])
