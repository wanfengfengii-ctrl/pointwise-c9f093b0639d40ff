from dataclasses import dataclass


@dataclass(frozen=True)
class StoredRelease:
    release_id: str
    lesson_id: str
    draft_id: int
    payload: str
    controlled: bool = False


def initialize_release_store(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS releases (
            release_id TEXT PRIMARY KEY NOT NULL,
            lesson_id TEXT NOT NULL,
            draft_id INTEGER NOT NULL,
            payload TEXT NOT NULL,
            controlled INTEGER NOT NULL DEFAULT 0
        )
    ''')
    existing_columns = {row['name'] for row in db.execute('PRAGMA table_info(releases)')}
    if 'controlled' not in existing_columns:
        db.execute('ALTER TABLE releases ADD COLUMN controlled INTEGER NOT NULL DEFAULT 0')
    db.execute('CREATE INDEX IF NOT EXISTS releases_in_lesson ON releases (lesson_id, release_id)')


def insert_release(db, record: StoredRelease):
    db.execute('''
        INSERT INTO releases (release_id, lesson_id, draft_id, payload, controlled)
        VALUES (?, ?, ?, ?, ?)
    ''', (record.release_id, record.lesson_id, record.draft_id, record.payload,
          1 if record.controlled else 0))


def get_release(db, release_id):
    row = db.execute('''
        SELECT release_id, lesson_id, draft_id, payload, controlled
        FROM releases WHERE release_id = ?
    ''', (release_id,)).fetchone()
    if row is None:
        return None
    record = StoredRelease(**dict(row))
    return StoredRelease(
        record.release_id, record.lesson_id, record.draft_id, record.payload,
        bool(record.controlled),
    )


def list_lesson_releases(db, lesson_id):
    rows = db.execute('''
        SELECT release_id, draft_id FROM releases
        WHERE lesson_id = ? AND controlled = 0 ORDER BY release_id
    ''', (lesson_id,))
    return [dict(row) for row in rows]
