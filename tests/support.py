from contextlib import ExitStack
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import quote

from lessons.sessions import connect_database
from tests.http_support import serve


EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def load_example(filename):
    return json.loads((EXAMPLES / filename).read_text(encoding='utf-8'))


def selection(take_id, start, end):
    return {'take_id': take_id, 'start': start, 'end': end}


class ClassroomCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.servers = self.enterContext(ExitStack())
        self.restart()
        self.open_lesson()
        self.recordings = load_example('recordings.json')['takes']

    def restart(self, *, drop_reply=None):
        self.servers.close()
        self.client = self.servers.enter_context(serve(self.root, drop_reply=drop_reply))

    def open_lesson(self, lesson_id='K', name='拼接练习', **response):
        return self.client.request('POST', '/lessons', {'lesson_id': lesson_id, 'name': name}, **response)

    def lesson(self, lesson_id='K'):
        return self.client.request('GET', f'/lessons/{quote(lesson_id, safe="")}')

    def take(self, label, samples=None, *, lesson_id='K', sample_rate=8000, **response):
        return self.client.request('POST', '/takes', {
            'lesson_id': lesson_id,
            'source_id': label,
            'sample_rate': sample_rate,
            'samples': self.recordings[label] if samples is None else samples,
        }, **response)

    def excerpts(self):
        endpoints = {'A': (0, 2), 'B': (0, 2), 'C': (1, 3), 'D': (0, 2), 'E': (0, 1)}
        return {label: selection(self.take(label)['take_id'], *interval)
                for label, interval in endpoints.items()}

    def freeze(self, *excerpts, lesson_id='K', **response):
        return self.client.request('POST', '/drafts', {'lesson_id': lesson_id, 'excerpts': excerpts}, **response)

    def open_listen(self, listen_id, draft, **response):
        return self.client.request('POST', '/listens', {
            'listen_id': listen_id, 'draft_id': draft['draft_id'],
        }, **response)

    def block(self, listen_id, ordinal, **response):
        return self.client.request('POST', '/listens/block', {
            'listen_id': listen_id, 'ordinal': ordinal,
        }, **response)

    def stop(self, listen_id, **response):
        return self.client.request('POST', '/listens/stop', {'listen_id': listen_id}, **response)

    def hear(self, listen_id, draft):
        self.open_listen(listen_id, draft)
        return [self.block(listen_id, ordinal) for ordinal in range(1, len(draft['blocks']) + 1)]

    def issue(self, release_id, draft, **response):
        return self.client.request('POST', '/releases', {
            'release_id': release_id, 'draft_id': draft['draft_id'],
        }, **response)

    def recall(self, release_id, **response):
        return self.client.request('GET', f'/releases/{quote(release_id, safe="")}', **response)

    def assert_no_release(self, release_id):
        self.recall(release_id, status=404, error='no_release')
        self.assertNotIn(release_id, [item['release_id'] for item in self.lesson()['handouts']])

    def delivery_ordinals(self, listen_id):
        with connect_database(self.root / 'listening.sqlite3') as db:
            return [row['ordinal'] for row in db.execute('''
                SELECT ordinal FROM deliveries WHERE listen_id = ? ORDER BY ordinal
            ''', (listen_id,))]
