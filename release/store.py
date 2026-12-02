from dataclasses import dataclass


@dataclass(frozen=True)
class StoredRelease:
    release_id: str
    lesson_id: str
    draft_id: int
    payload: str


def initialize_release_store(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS releases (
            release_id TEXT PRIMARY KEY NOT NULL,
            lesson_id TEXT NOT NULL,
            draft_id INTEGER NOT NULL,
            payload TEXT NOT NULL
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS releases_in_lesson ON releases (lesson_id, release_id)')


def insert_release(db, record: StoredRelease):
    db.execute('''
        INSERT INTO releases (release_id, lesson_id, draft_id, payload) VALUES (?, ?, ?, ?)
    ''', (record.release_id, record.lesson_id, record.draft_id, record.payload))


def get_release(db, release_id):
    row = db.execute('''
        SELECT release_id, lesson_id, draft_id, payload FROM releases WHERE release_id = ?
    ''', (release_id,)).fetchone()
    return StoredRelease(**dict(row)) if row is not None else None


def list_lesson_releases(db, lesson_id):
    rows = db.execute('''
        SELECT release_id, draft_id FROM releases WHERE lesson_id = ? ORDER BY release_id
    ''', (lesson_id,))
    return [dict(row) for row in rows]
