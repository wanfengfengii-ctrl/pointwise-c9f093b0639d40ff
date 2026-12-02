import argparse
import hmac
import os
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit

from drafts.freeze import freeze_draft, get_frozen_draft, initialize_draft_store
from drafts.render import join_blocks
from handout import service as handout_service
from handout.store import initialize_handout_store
from lessons.handouts import list_handouts
from lessons.materials import get_lesson_materials, initialize_materials
from lessons.review_rounds import list_review_rounds
from lessons.sessions import BusinessError, connect_database, get_lesson, initialize_lessons, open_lesson, transaction
from listening.delivery import next_block
from listening.ledger import initialize_listening_store
from listening.sessions import open_listen
from listening.stop import stop_listen
from release.issue import issue_draft
from release.recall import recall_release
from release.receipts import decode_receipt
from release.store import get_release, initialize_release_store
from takes.catalog import get_take, initialize_take_catalog
from takes.intake import submit_take
from takes.samples import SAMPLE_RATE


STAFF_HEADER = 'X-Handout-Staff'
STAFF_KEY_ENV = 'POINTWISE_HANDOUT_STAFF_KEY'


@dataclass(frozen=True)
class StorePaths:
    materials: Path
    listening: Path
    releases: Path
    handout: Path


def initialize_stores(data_dir):
    root = Path(data_dir)
    root.mkdir(parents=True, exist_ok=True)
    paths = StorePaths(
        root / 'materials.sqlite3',
        root / 'listening.sqlite3',
        root / 'releases.sqlite3',
        root / 'handout.sqlite3',
    )
    with connect_database(paths.materials) as db, transaction(db, write=True):
        initialize_lessons(db)
        initialize_take_catalog(db)
        initialize_draft_store(db)
        initialize_materials(db)
    with connect_database(paths.listening) as db, transaction(db, write=True):
        initialize_listening_store(db)
    with connect_database(paths.releases) as db, transaction(db, write=True):
        initialize_release_store(db)
    with connect_database(paths.handout) as db, transaction(db, write=True):
        initialize_handout_store(db)
    return paths


@contextmanager
def _open_stores(paths):
    with ExitStack() as stack:
        materials = stack.enter_context(connect_database(paths.materials))
        listening = stack.enter_context(connect_database(paths.listening))
        releases = stack.enter_context(connect_database(paths.releases))
        handout = stack.enter_context(connect_database(paths.handout))
        yield materials, listening, releases, handout


def _lesson_view(materials, listening, releases, lesson_id):
    with transaction(materials, write=False):
        lesson = get_lesson(materials, lesson_id)
        entries = get_lesson_materials(materials, lesson_id)
    return {
        'lesson': asdict(lesson),
        'materials': entries,
        'review_rounds': list_review_rounds(materials, listening, lesson_id),
        'handouts': list_handouts(materials, releases, lesson_id),
    }


def _draft_view(draft):
    return {**asdict(draft), 'sample_rate': SAMPLE_RATE, 'samples': join_blocks(draft.blocks)}


def _required_fields(payload, *fields):
    if payload.keys() != set(fields):
        raise BusinessError(400, 'invalid_fields', 'request requires exactly: ' + ', '.join(fields))


def _require_staff(headers, staff_key=None):
    configured = staff_key or os.environ.get(STAFF_KEY_ENV)
    provided = headers.get(STAFF_HEADER) if headers is not None else None
    if not configured or not isinstance(provided, str) or not hmac.compare_digest(provided, configured):
        raise BusinessError(409, 'staff_unauthorized',
                            'a valid ' + STAFF_HEADER + ' staff key is required')


def _decoded_segment(value):
    return unquote(value, errors='strict')


def _post(path, payload, materials, listening, releases, handout, headers, staff_key=None):
    if path == '/lessons':
        _required_fields(payload, 'lesson_id', 'name')
        lesson = open_lesson(materials, **payload)
        return _lesson_view(materials, listening, releases, lesson.lesson_id)
    if path == '/takes':
        _required_fields(payload, 'lesson_id', 'source_id', 'sample_rate', 'samples')
        return submit_take(materials, **payload)
    if path == '/drafts':
        _required_fields(payload, 'lesson_id', 'excerpts')
        return _draft_view(freeze_draft(materials, **payload))
    if path == '/listens':
        _required_fields(payload, 'listen_id', 'draft_id')
        return open_listen(materials, listening, **payload).view()
    if path == '/listens/block':
        _required_fields(payload, 'listen_id', 'ordinal')
        return asdict(next_block(materials, listening, **payload))
    if path == '/listens/stop':
        _required_fields(payload, 'listen_id')
        return stop_listen(listening, **payload).view()
    if path == '/releases':
        if not isinstance(payload, dict) or not {'release_id', 'draft_id'} <= payload.keys():
            raise BusinessError(400, 'invalid_fields',
                                'request requires release_id and draft_id')
        extra = payload.keys() - {'release_id', 'draft_id', 'controlled'}
        if extra:
            raise BusinessError(400, 'invalid_fields', 'unexpected fields: ' + ', '.join(sorted(extra)))
        controlled = payload.get('controlled', False)
        if type(controlled) is not bool:
            raise BusinessError(400, 'invalid_field', 'controlled must be a boolean')
        if controlled:
            _require_staff(headers, staff_key)
        return asdict(issue_draft(
            materials, listening, releases,
            payload['release_id'], payload['draft_id'], controlled,
        ))
    if path == '/handout-pickups':
        return handout_service.pickup(handout, releases, payload)
    if path == '/handout-batches':
        _require_staff(headers, staff_key)
        return handout_service.create_batch(handout, releases, payload)

    parts = path.split('/')
    if len(parts) == 4 and parts[1] == 'handout-batches' and parts[2]:
        batch_id = _decoded_segment(parts[2])
        action = parts[3]
        _require_staff(headers, staff_key)
        if action == 'load':
            return handout_service.load_batch(handout, batch_id, payload)
        if action == 'replace':
            return handout_service.replace_batch(handout, releases, batch_id, payload)
        if action == 'switch':
            return handout_service.switch_batch(handout, batch_id, payload)
        if action == 'confirm':
            return handout_service.confirm_batch(handout, releases, batch_id, payload)
    raise BusinessError(404, 'unknown_route', 'route was not found')


def _number_from_path(value):
    if not value.isascii() or not value.isdecimal() or len(value) > 19:
        raise BusinessError(400, 'invalid_field', 'path must contain a positive record number')
    return int(value)


def _get(path, materials, listening, releases, handout, headers, staff_key=None):
    parts = path.split('/')
    if len(parts) == 4 and parts[1] == 'staff' and parts[2] == 'releases' and parts[3]:
        _require_staff(headers, staff_key)
        release_id = _decoded_segment(parts[3])
        record = get_release(releases, release_id)
        if record is None:
            raise BusinessError(404, 'no_release', 'no signed release has this number')
        view = asdict(decode_receipt(record.payload))
        view['controlled'] = bool(record.controlled)
        return view
    if len(parts) == 3 and parts[1] == 'handout-batches' and parts[2]:
        _require_staff(headers, staff_key)
        batch_id = _decoded_segment(parts[2])
        return handout_service.get_batch_view(handout, batch_id)

    if len(parts) != 3 or not parts[2]:
        raise BusinessError(404, 'unknown_route', 'route was not found')
    resource, number = parts[1], unquote(parts[2], errors='strict')
    if resource == 'lessons':
        return _lesson_view(materials, listening, releases, number)
    if resource == 'takes':
        take = get_take(materials, _number_from_path(number))
        return {**take.summary(), 'samples': take.samples}
    if resource == 'drafts':
        return _draft_view(get_frozen_draft(materials, _number_from_path(number)))
    if resource == 'releases':
        return asdict(recall_release(releases, number))
    raise BusinessError(404, 'unknown_route', 'route was not found')


def make_handler(data_dir, staff_key=None):
    paths = initialize_stores(data_dir)

    class ClassroomHandler(BaseHTTPRequestHandler):
        def _read_object(self):
            try:
                length = int(self.headers.get('Content-Length', ''))
                if length < 1:
                    raise ValueError('empty request')
                data = self.rfile.read(length)
                if len(data) != length:
                    raise ValueError('incomplete request')
                payload = json.loads(data.decode('utf-8'))
            except (ValueError, OverflowError, RecursionError) as error:
                raise BusinessError(400, 'invalid_json', 'body must be a UTF-8 JSON object') from error
            if not isinstance(payload, dict):
                raise BusinessError(400, 'invalid_json', 'body must be a UTF-8 JSON object')
            return payload

        def _respond(self, status, payload):
            content = json.dumps(payload, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def _handle(self, *, write):
            try:
                try:
                    path = urlsplit(self.path).path
                except ValueError as error:
                    raise BusinessError(400, 'invalid_path', 'request path is invalid') from error
                payload = self._read_object() if write else None
                with _open_stores(paths) as stores:
                    if write:
                        result = _post(
                            path, payload, *stores, self.headers, staff_key,
                        )
                    else:
                        result = _get(
                            path, *stores, self.headers, staff_key,
                        )
            except handout_service.HandoutWaiting as waiting:
                self._respond(202, waiting.payload)
                return
            except UnicodeDecodeError:
                self._respond(400, {'error': 'invalid_path', 'message': 'path is not valid UTF-8'})
            except BusinessError as error:
                payload = {'error': error.code, 'message': str(error)}
                if error.details is not None:
                    payload['details'] = error.details
                self._respond(error.status, payload)
            else:
                self._respond(200, result)

        def do_GET(self):
            self._handle(write=False)

        def do_POST(self):
            self._handle(write=True)

    return ClassroomHandler


def main(argv=None):
    parser = argparse.ArgumentParser(description='Wutong classroom loopback service')
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8765)
    options = parser.parse_args(argv)
    if not 0 <= options.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    handler = make_handler(options.data_dir)
    with ThreadingHTTPServer(('127.0.0.1', options.port), handler) as server:
        print(f'http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
