from dataclasses import asdict, dataclass
import json

from drafts.freeze import FrozenDraft
from release.eligibility import SeamWitness
from takes.samples import SAMPLE_RATE


@dataclass(frozen=True)
class ReleaseReceipt:
    release_id: str
    lesson_id: str
    draft_id: int
    sample_rate: int
    samples: tuple[int, ...]
    witnesses: tuple[SeamWitness, ...]


def make_receipt(release_id, draft: FrozenDraft, samples, witnesses):
    return ReleaseReceipt(release_id, draft.lesson_id, draft.draft_id, SAMPLE_RATE, samples, witnesses)


def encode_receipt(receipt):
    return json.dumps(asdict(receipt), ensure_ascii=False)


def decode_receipt(encoded):
    record = json.loads(encoded)
    record['samples'] = tuple(record['samples'])
    record['witnesses'] = tuple(SeamWitness.from_payload(witness) for witness in record['witnesses'])
    return ReleaseReceipt(**record)
