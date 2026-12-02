from lessons.sessions import get_lesson, require_text, transaction
from takes.catalog import insert_take
from takes.samples import validate_samples


def submit_take(db, lesson_id, source_id, sample_rate, samples):
    require_text(source_id, 'source_id')
    samples = validate_samples(sample_rate, samples)
    with transaction(db, write=True):
        lesson = get_lesson(db, lesson_id)
        take = insert_take(db, lesson.lesson_id, source_id, sample_rate, samples)
    return take.summary()
