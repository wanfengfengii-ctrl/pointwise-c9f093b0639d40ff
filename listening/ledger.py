from dataclasses import asdict, dataclass
import json

from drafts.render import Block
from lessons.sessions import BusinessError


@dataclass(frozen=True)
class ListenSession:
    listen_id: str
    lesson_id: str
    draft_id: int
    block_count: int
    last_ordinal: int
    stop_at: int | None

    def view(self):
        if self.stop_at is not None:
            state = 'stopped'
        elif self.last_ordinal == self.block_count:
            state = 'complete'
        else:
            state = 'open'
        return {**asdict(self), 'state': state}


@dataclass(frozen=True)
class DeliveryReceipt:
    listen_id: str
    ordinal: int
    block: Block


def initialize_listening_store(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS listen_sessions (
            listen_id TEXT PRIMARY KEY NOT NULL,
            lesson_id TEXT NOT NULL,
            draft_id INTEGER NOT NULL,
            block_count INTEGER NOT NULL CHECK (block_count > 0),
            last_ordinal INTEGER NOT NULL DEFAULT 0 CHECK (last_ordinal BETWEEN 0 AND block_count),
            stop_at INTEGER CHECK (stop_at = last_ordinal)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS deliveries (
            listen_id TEXT NOT NULL REFERENCES listen_sessions(listen_id),
            ordinal INTEGER NOT NULL CHECK (ordinal > 0),
            block TEXT NOT NULL,
            PRIMARY KEY (listen_id, ordinal)
        )
    ''')
    db.execute('CREATE INDEX IF NOT EXISTS listens_in_lesson ON listen_sessions (lesson_id, listen_id)')


def load_session(db, listen_id):
    row = db.execute('SELECT * FROM listen_sessions WHERE listen_id = ?', (listen_id,)).fetchone()
    return ListenSession(**dict(row)) if row is not None else None


def require_session(db, listen_id):
    session = load_session(db, listen_id)
    if session is None:
        raise BusinessError(404, 'unknown_listen', 'listening session was not found')
    return session


def insert_session(db, listen_id, lesson_id, draft_id, block_count):
    db.execute('''
        INSERT INTO listen_sessions (listen_id, lesson_id, draft_id, block_count)
        VALUES (?, ?, ?, ?)
    ''', (listen_id, lesson_id, draft_id, block_count))
    return ListenSession(listen_id, lesson_id, draft_id, block_count, 0, None)


def _receipt(row):
    return DeliveryReceipt(
        row['listen_id'], row['ordinal'], Block.from_payload(json.loads(row['block']))
    )


def load_delivered_block(db, listen_id, ordinal):
    row = db.execute('''
        SELECT listen_id, ordinal, block FROM deliveries WHERE listen_id = ? AND ordinal = ?
    ''', (listen_id, ordinal)).fetchone()
    return _receipt(row) if row is not None else None


def append_first_delivery(db, session, block):
    cursor = db.execute('''
        UPDATE listen_sessions SET last_ordinal = ?
        WHERE listen_id = ? AND last_ordinal = ? AND stop_at IS NULL
    ''', (block.ordinal, session.listen_id, block.ordinal - 1))
    if cursor.rowcount != 1:
        raise RuntimeError('delivery does not follow the active session boundary')
    db.execute('''
        INSERT INTO deliveries (listen_id, ordinal, block) VALUES (?, ?, ?)
    ''', (session.listen_id, block.ordinal, json.dumps(asdict(block))))
    return DeliveryReceipt(session.listen_id, block.ordinal, block)


def record_stop(db, session):
    db.execute('UPDATE listen_sessions SET stop_at = last_ordinal WHERE listen_id = ?',
               (session.listen_id,))
    return require_session(db, session.listen_id)


def read_lesson_sessions(db, lesson_id):
    rows = db.execute('''
        SELECT * FROM listen_sessions WHERE lesson_id = ? ORDER BY listen_id
    ''', (lesson_id,))
    return tuple(ListenSession(**dict(row)) for row in rows)


def iter_committed_deliveries(db, listen_id):
    rows = db.execute('''
        SELECT listen_id, ordinal, block FROM deliveries WHERE listen_id = ? ORDER BY ordinal
    ''', (listen_id,))
    for row in rows:
        yield _receipt(row)
