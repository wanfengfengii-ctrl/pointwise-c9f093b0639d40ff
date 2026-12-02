from lessons.sessions import get_lesson
from takes.catalog import list_lesson_takes


def initialize_materials(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS draft_materials (
            draft_id INTEGER PRIMARY KEY REFERENCES frozen_drafts(draft_id),
            lesson_id TEXT NOT NULL REFERENCES lessons(lesson_id),
            UNIQUE (lesson_id, draft_id)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS current_material (
            lesson_id TEXT PRIMARY KEY NOT NULL REFERENCES lessons(lesson_id),
            draft_id INTEGER NOT NULL,
            FOREIGN KEY (lesson_id, draft_id) REFERENCES draft_materials(lesson_id, draft_id)
        )
    ''')


def attach_frozen_draft(db, lesson_id, draft_id):
    db.execute('INSERT INTO draft_materials VALUES (?, ?)', (draft_id, lesson_id))
    db.execute('''
        INSERT INTO current_material (lesson_id, draft_id) VALUES (?, ?)
        ON CONFLICT (lesson_id) DO UPDATE SET draft_id = excluded.draft_id
    ''', (lesson_id, draft_id))


def get_lesson_materials(db, lesson_id):
    get_lesson(db, lesson_id)
    drafts = db.execute('''
        SELECT draft_id FROM draft_materials WHERE lesson_id = ? ORDER BY draft_id
    ''', (lesson_id,))
    current = db.execute(
        'SELECT draft_id FROM current_material WHERE lesson_id = ?', (lesson_id,)
    ).fetchone()
    return {
        'takes': list_lesson_takes(db, lesson_id),
        'draft_ids': [row['draft_id'] for row in drafts],
        'current_draft_id': current['draft_id'] if current else None,
    }
