from dataclasses import asdict, dataclass
import json

from drafts.assembly import assemble_draft
from drafts.render import Block, render_blocks
from drafts.seams import Seam
from lessons.materials import attach_frozen_draft
from lessons.sessions import BusinessError, get_lesson, require_record_id, transaction


@dataclass(frozen=True)
class FrozenDraft:
    draft_id: int
    lesson_id: str
    blocks: tuple[Block, ...]
    seams: tuple[Seam, ...]


def initialize_draft_store(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS frozen_drafts (
            draft_id INTEGER PRIMARY KEY,
            lesson_id TEXT NOT NULL REFERENCES lessons(lesson_id),
            snapshot TEXT NOT NULL
        )
    ''')


def freeze_draft(db, lesson_id, excerpts):
    with transaction(db, write=True):
        lesson = get_lesson(db, lesson_id)
        assembly = assemble_draft(db, lesson.lesson_id, excerpts)
        blocks = render_blocks(assembly)
        snapshot = {
            'blocks': [asdict(block) for block in blocks],
            'seams': [asdict(seam) for seam in assembly.seams],
        }
        cursor = db.execute('''
            INSERT INTO frozen_drafts (lesson_id, snapshot) VALUES (?, ?)
        ''', (lesson.lesson_id, json.dumps(snapshot)))
        draft_id = cursor.lastrowid
        attach_frozen_draft(db, lesson.lesson_id, draft_id)
    return FrozenDraft(draft_id, lesson.lesson_id, blocks, assembly.seams)


def get_frozen_draft(db, draft_id):
    require_record_id(draft_id, 'draft_id')
    row = db.execute('''
        SELECT draft_id, lesson_id, snapshot FROM frozen_drafts WHERE draft_id = ?
    ''', (draft_id,)).fetchone()
    if row is None:
        raise BusinessError(404, 'unknown_draft', 'frozen draft was not found')
    snapshot = json.loads(row['snapshot'])
    return FrozenDraft(
        row['draft_id'],
        row['lesson_id'],
        tuple(Block.from_payload(block) for block in snapshot['blocks']),
        tuple(Seam.from_payload(seam) for seam in snapshot['seams']),
    )
