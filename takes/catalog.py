from dataclasses import dataclass
import json

from lessons.sessions import BusinessError, require_record_id


@dataclass(frozen=True)
class Take:
    take_id: int
    lesson_id: str
    source_id: str
    sample_rate: int
    samples: tuple[int, ...]

    def summary(self):
        return {
            'take_id': self.take_id,
            'lesson_id': self.lesson_id,
            'source_id': self.source_id,
            'sample_rate': self.sample_rate,
            'sample_count': len(self.samples),
        }


def initialize_take_catalog(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS takes (
            take_id INTEGER PRIMARY KEY,
            lesson_id TEXT NOT NULL REFERENCES lessons(lesson_id),
            source_id TEXT NOT NULL,
            sample_rate INTEGER NOT NULL,
            sample_count INTEGER NOT NULL CHECK (sample_count > 0),
            samples TEXT NOT NULL
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS takes_in_lesson ON takes (lesson_id, take_id)')


def insert_take(db, lesson_id, source_id, sample_rate, samples):
    cursor = db.execute('''
        INSERT INTO takes (lesson_id, source_id, sample_rate, sample_count, samples)
        VALUES (?, ?, ?, ?, ?)
    ''', (lesson_id, source_id, sample_rate, len(samples), json.dumps(samples)))
    return Take(cursor.lastrowid, lesson_id, source_id, sample_rate, samples)


def get_take(db, take_id):
    require_record_id(take_id, 'take_id')
    row = db.execute('''
        SELECT take_id, lesson_id, source_id, sample_rate, samples
        FROM takes WHERE take_id = ?
    ''', (take_id,)).fetchone()
    if row is None:
        raise BusinessError(404, 'unknown_take', 'recording occurrence was not found')
    return Take(
        row['take_id'], row['lesson_id'], row['source_id'], row['sample_rate'],
        tuple(json.loads(row['samples'])),
    )


def list_lesson_takes(db, lesson_id):
    rows = db.execute('''
        SELECT take_id, lesson_id, source_id, sample_rate, sample_count
        FROM takes WHERE lesson_id = ? ORDER BY take_id
    ''', (lesson_id,))
    return [dict(row) for row in rows]
