from contextlib import contextmanager
from dataclasses import dataclass
import sqlite3


class BusinessError(Exception):
    def __init__(self, status, code, message, details=None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.details = details


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise BusinessError(400, 'invalid_field', f'{field} must be a nonblank string')
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as error:
        raise BusinessError(400, 'invalid_field', f'{field} must be valid Unicode') from error
    return value


def require_record_id(value, field):
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise BusinessError(400, 'invalid_field', f'{field} must be a positive record number')
    return value


@contextmanager
def connect_database(path):
    db = sqlite3.connect(path, isolation_level=None, timeout=5.0)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA foreign_keys = ON')
        yield db
    finally:
        db.close()


@contextmanager
def transaction(db, *, write):
    db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


@dataclass(frozen=True)
class Lesson:
    lesson_id: str
    name: str


def initialize_lessons(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS lessons (
            lesson_id TEXT PRIMARY KEY NOT NULL,
            name TEXT NOT NULL
        )
    ''')


def get_lesson(db, lesson_id):
    require_text(lesson_id, 'lesson_id')
    row = db.execute(
        'SELECT lesson_id, name FROM lessons WHERE lesson_id = ?', (lesson_id,)
    ).fetchone()
    if row is None:
        raise BusinessError(404, 'unknown_lesson', 'lesson was not found')
    return Lesson(row['lesson_id'], row['name'])


def open_lesson(db, lesson_id, name):
    require_text(lesson_id, 'lesson_id')
    require_text(name, 'name')
    with transaction(db, write=True):
        db.execute('''
            INSERT INTO lessons (lesson_id, name) VALUES (?, ?)
            ON CONFLICT (lesson_id) DO NOTHING
        ''', (lesson_id, name))
        lesson = get_lesson(db, lesson_id)
        if lesson.name != name:
            raise BusinessError(409, 'lesson_conflict', 'lesson number already has another name')
    return lesson
