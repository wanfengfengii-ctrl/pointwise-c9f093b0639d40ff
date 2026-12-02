"""Independent ledger for controlled handout batches on one station.

The classroom keeps orchestration rows (``handout_batches``); a branch keeps
the load/switch pieces forwarded by the staff operator (``branch_batches``).
Both stations additionally keep their own first-execution records
(``handout_pickups``). The two stations run separate data directories, so the
same schema is simply instantiated in each station's ``handout.sqlite3``.
"""
from dataclasses import dataclass
import json

from lessons.sessions import BusinessError


POLICIES = ('branch', 'classroom')
STATES = ('original', 'pending', 'complete')
SITES = ('classroom', 'branch')


@dataclass(frozen=True)
class BatchRow:
    batch_id: str
    lesson_id: str
    original_release_id: str
    replace_id: str | None
    correction_release_id: str | None
    policy: str
    state: str
    students: tuple[str, ...]
    delegated: tuple[str, ...]
    load_artifact: dict
    switch_artifact: dict | None
    confirmation_artifact: dict | None
    confirmed: dict | None


@dataclass(frozen=True)
class BranchBatchRow:
    batch_id: str
    policy: str
    delegated: tuple[str, ...]
    load_artifact: dict
    original_receipt: dict
    switched: bool
    replace_id: str | None
    switch_artifact: dict | None
    r2_receipt: dict | None
    confirmation_artifact: dict | None
    accounting: dict | None


@dataclass(frozen=True)
class PickupRow:
    batch_id: str
    pickup_id: str
    student_id: str
    site: str
    release_id: str
    response: dict


def initialize_handout_store(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS handout_batches (
            batch_id TEXT PRIMARY KEY NOT NULL,
            lesson_id TEXT NOT NULL,
            original_release_id TEXT NOT NULL,
            replace_id TEXT,
            correction_release_id TEXT,
            policy TEXT NOT NULL CHECK (policy IN ('branch', 'classroom')),
            state TEXT NOT NULL CHECK (state IN ('original', 'pending', 'complete')),
            students TEXT NOT NULL,
            delegated TEXT NOT NULL,
            load_artifact TEXT NOT NULL,
            switch_artifact TEXT,
            confirmation_artifact TEXT,
            confirmed TEXT
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS branch_batches (
            batch_id TEXT PRIMARY KEY NOT NULL,
            policy TEXT NOT NULL CHECK (policy IN ('branch', 'classroom')),
            delegated TEXT NOT NULL,
            load_artifact TEXT NOT NULL,
            original_receipt TEXT NOT NULL,
            switched INTEGER NOT NULL DEFAULT 0,
            replace_id TEXT,
            switch_artifact TEXT,
            r2_receipt TEXT,
            confirmation_artifact TEXT,
            accounting TEXT
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS handout_pickups (
            batch_id TEXT NOT NULL,
            pickup_id TEXT NOT NULL,
            student_id TEXT NOT NULL,
            site TEXT NOT NULL CHECK (site IN ('classroom', 'branch')),
            release_id TEXT NOT NULL,
            response TEXT NOT NULL,
            PRIMARY KEY (batch_id, pickup_id)
        )
    ''')
    db.execute('''
        CREATE INDEX IF NOT EXISTS handout_pickups_student
        ON handout_pickups (batch_id, student_id)
    ''')


def _loads(value):
    return json.loads(value) if value is not None else None


def get_batch(db, batch_id):
    row = db.execute('SELECT * FROM handout_batches WHERE batch_id = ?', (batch_id,)).fetchone()
    if row is None:
        return None
    return BatchRow(
        row['batch_id'], row['lesson_id'], row['original_release_id'],
        row['replace_id'], row['correction_release_id'], row['policy'], row['state'],
        tuple(json.loads(row['students'])), tuple(json.loads(row['delegated'])),
        json.loads(row['load_artifact']), _loads(row['switch_artifact']),
        _loads(row['confirmation_artifact']), _loads(row['confirmed']),
    )


def insert_batch(db, row: BatchRow):
    db.execute('''
        INSERT INTO handout_batches (
            batch_id, lesson_id, original_release_id, replace_id,
            correction_release_id, policy, state, students, delegated,
            load_artifact, switch_artifact, confirmation_artifact, confirmed
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        row.batch_id, row.lesson_id, row.original_release_id, row.replace_id,
        row.correction_release_id, row.policy, row.state,
        json.dumps(list(row.students), ensure_ascii=False),
        json.dumps(list(row.delegated), ensure_ascii=False),
        json.dumps(row.load_artifact, ensure_ascii=False),
        json.dumps(row.switch_artifact, ensure_ascii=False) if row.switch_artifact is not None else None,
        json.dumps(row.confirmation_artifact, ensure_ascii=False) if row.confirmation_artifact is not None else None,
        json.dumps(row.confirmed, ensure_ascii=False) if row.confirmed is not None else None,
    ))


def update_batch_replace(db, batch_id, replace_id, correction_release_id, switch_artifact):
    cursor = db.execute('''
        UPDATE handout_batches
        SET replace_id = ?, correction_release_id = ?, state = 'pending',
            switch_artifact = ?
        WHERE batch_id = ?
    ''', (replace_id, correction_release_id,
          json.dumps(switch_artifact, ensure_ascii=False), batch_id))
    if cursor.rowcount != 1:
        raise BusinessError(404, 'unknown_batch', 'handout batch was not found')


def update_batch_complete(db, batch_id, confirmation_artifact, confirmed):
    cursor = db.execute('''
        UPDATE handout_batches
        SET state = 'complete', confirmation_artifact = ?, confirmed = ?
        WHERE batch_id = ?
    ''', (
        json.dumps(confirmation_artifact, ensure_ascii=False),
        json.dumps(confirmed, ensure_ascii=False), batch_id,
    ))
    if cursor.rowcount != 1:
        raise BusinessError(404, 'unknown_batch', 'handout batch was not found')


def get_branch_batch(db, batch_id):
    row = db.execute('SELECT * FROM branch_batches WHERE batch_id = ?', (batch_id,)).fetchone()
    if row is None:
        return None
    return BranchBatchRow(
        row['batch_id'], row['policy'], tuple(json.loads(row['delegated'])),
        json.loads(row['load_artifact']), json.loads(row['original_receipt']),
        bool(row['switched']), row['replace_id'], _loads(row['switch_artifact']),
        _loads(row['r2_receipt']), _loads(row['confirmation_artifact']),
        _loads(row['accounting']),
    )


def insert_branch_batch(db, *, batch_id, policy, delegated, load_artifact, original_receipt):
    db.execute('''
        INSERT INTO branch_batches (
            batch_id, policy, delegated, load_artifact, original_receipt, switched
        ) VALUES (?, ?, ?, ?, ?, 0)
    ''', (
        batch_id, policy, json.dumps(list(delegated), ensure_ascii=False),
        json.dumps(load_artifact, ensure_ascii=False),
        json.dumps(original_receipt, ensure_ascii=False),
    ))


def mark_branch_switched(db, row: BranchBatchRow, switch_artifact, r2_receipt,
                         confirmation_artifact, accounting):
    db.execute('''
        UPDATE branch_batches
        SET switched = 1, replace_id = ?, switch_artifact = ?, r2_receipt = ?,
            confirmation_artifact = ?, accounting = ?
        WHERE batch_id = ?
    ''', (
        switch_artifact['replace_id'],
        json.dumps(switch_artifact, ensure_ascii=False),
        json.dumps(r2_receipt, ensure_ascii=False),
        json.dumps(confirmation_artifact, ensure_ascii=False),
        json.dumps(accounting, ensure_ascii=False),
        row.batch_id,
    ))


def get_pickup(db, batch_id, pickup_id):
    row = db.execute('''
        SELECT batch_id, pickup_id, student_id, site, release_id, response
        FROM handout_pickups WHERE batch_id = ? AND pickup_id = ?
    ''', (batch_id, pickup_id)).fetchone()
    if row is None:
        return None
    return PickupRow(
        row['batch_id'], row['pickup_id'], row['student_id'], row['site'],
        row['release_id'], json.loads(row['response']),
    )


def get_student_pickup(db, batch_id, student_id):
    row = db.execute('''
        SELECT batch_id, pickup_id, student_id, site, release_id, response
        FROM handout_pickups WHERE batch_id = ? AND student_id = ?
        ORDER BY rowid LIMIT 1
    ''', (batch_id, student_id)).fetchone()
    if row is None:
        return None
    return PickupRow(
        row['batch_id'], row['pickup_id'], row['student_id'], row['site'],
        row['release_id'], json.loads(row['response']),
    )


def list_student_pickups(db, batch_id):
    rows = db.execute('''
        SELECT batch_id, pickup_id, student_id, site, release_id, response
        FROM handout_pickups WHERE batch_id = ? ORDER BY rowid
    ''', (batch_id,))
    return [
        PickupRow(
            row['batch_id'], row['pickup_id'], row['student_id'], row['site'],
            row['release_id'], json.loads(row['response']),
        )
        for row in rows
    ]


def insert_pickup(db, response):
    db.execute('''
        INSERT INTO handout_pickups (
            batch_id, pickup_id, student_id, site, release_id, response
        ) VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        response['batch_id'], response['pickup_id'], response['student_id'],
        response['site'], response['release_id'],
        json.dumps(response, ensure_ascii=False),
    ))
