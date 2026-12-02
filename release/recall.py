from lessons.sessions import BusinessError, require_text
from release.receipts import decode_receipt
from release.store import get_release


def recall_release(releases, release_id):
    require_text(release_id, 'release_id')
    record = get_release(releases, release_id)
    if record is None or record.controlled:
        raise BusinessError(404, 'no_release', 'no signed release has this number')
    return decode_receipt(record.payload)
