from lessons.sessions import connect_database
from tests.support import ClassroomCase, selection


class PreparationTests(ClassroomCase):
    def test_freeze_exact_excerpts(self):
        clips = self.excerpts()
        draft = self.freeze(clips['C'], clips['B'], clips['E'])
        with self.subTest(case='v1.half_open'):
            self.assertEqual(draft['sample_rate'], 8000)
            self.assertEqual(draft['samples'], [101, 102, 20, 21, 40])
            first = draft['blocks'][0]
            self.assertEqual(first['samples'], [101, 102])
            self.assertEqual(first['source'], {
                'ordinal': 1, 'take_id': clips['C']['take_id'], 'start': 1, 'end': 3,
                'draft_start': 0, 'draft_end': 2,
            })
        with self.subTest(case='v1.cumulative_offsets'):
            self.assertEqual([(b['source']['draft_start'], b['source']['draft_end'])
                              for b in draft['blocks']], [(0, 2), (2, 4), (4, 5)])
            self.assertEqual(draft['seams'], [
                {'left_ordinal': 1, 'right_ordinal': 2, 'offset': 2,
                 'key': {'left': [clips['C']['take_id'], 1, 3], 'right': [clips['B']['take_id'], 0, 2]}},
                {'left_ordinal': 2, 'right_ordinal': 3, 'offset': 4,
                 'key': {'left': [clips['B']['take_id'], 0, 2], 'right': [clips['E']['take_id'], 0, 1]}},
            ])
        with self.subTest(case='v1.same_samples_new_take'):
            new = self.take('C')
            old_id = clips['C']['take_id']
            self.assertNotEqual(new['take_id'], old_id)
            self.assertEqual(new['sample_count'], 4)
            original = self.client.request('GET', f'/takes/{old_id}')
            self.assertEqual(original['source_id'], 'C')
            self.assertEqual(original['samples'], [100, 101, 102, 103])
            self.assertEqual(self.freeze(clips['C'])['samples'], [101, 102])
            self.assertEqual(self.client.request('GET', f"/drafts/{draft['draft_id']}"), draft)

    def test_reject_out_of_bounds(self):
        clips = self.excerpts()
        original = self.freeze(clips['C'], clips['B'])
        self.open_lesson('J', '另一课堂')
        foreign = self.take('E', lesson_id='J')['take_id']
        before = self.lesson()['materials']
        cases = [
            ('v2.late_invalid_slice', selection(clips['E']['take_id'], 0, 4), 'invalid_excerpt'),
            ('v2.foreign_take', selection(foreign, 0, 1), 'foreign_take'),
            ('empty interval', selection(clips['E']['take_id'], 1, 1), 'invalid_excerpt'),
            ('boolean endpoint', selection(clips['E']['take_id'], False, 1), 'invalid_excerpt'),
            ('missing endpoint', {'take_id': clips['E']['take_id'], 'start': 0}, 'invalid_excerpt'),
        ]
        for case, last, error in cases:
            with self.subTest(case=case):
                self.freeze(clips['C'], clips['B'], last, status=400, error=error)
                self.assertEqual(self.lesson()['materials'], before)
        self.freeze(status=400, error='invalid_excerpts')
        self.restart()
        self.assertEqual(self.lesson()['materials'], before)
        self.assertEqual(self.client.request('GET', f"/drafts/{original['draft_id']}"), original)
        with connect_database(self.root / 'materials.sqlite3') as db:
            rows = db.execute('SELECT draft_id FROM frozen_drafts ORDER BY draft_id').fetchall()
        self.assertEqual([row['draft_id'] for row in rows], [original['draft_id']])

    def test_reinitialize_existing_lesson(self):
        clips = self.excerpts()
        first = self.freeze(clips['C'], clips['B'])
        second = self.freeze(clips['B'], clips['C'])
        initial = self.lesson()
        with self.subTest(case='v3.keep_current_material'):
            self.assertEqual(initial['materials']['draft_ids'], [first['draft_id'], second['draft_id']])
            self.assertEqual(initial['materials']['current_draft_id'], second['draft_id'])
            self.restart()
            self.restart()
            self.assertEqual(self.open_lesson(), initial)
            for draft in (first, second):
                self.assertEqual(self.client.request('GET', f"/drafts/{draft['draft_id']}"), draft)
        with self.subTest(case='v3.lesson_conflict'):
            self.open_lesson(name='新课程名称', status=409, error='lesson_conflict')
            self.assertEqual(self.lesson(), initial)

    def test_invalid_recording_preserves_catalog(self):
        self.take('C')
        original = self.lesson()['materials']['takes']
        self.take('C', sample_rate=44100, status=400, error='invalid_sample_rate')
        for samples in ([], [True], [2.0], ['2']):
            with self.subTest(samples=samples):
                self.take('C', samples, status=400, error='invalid_samples')
        self.take('C', lesson_id='missing', status=404, error='unknown_lesson')
        self.assertEqual(self.lesson()['materials']['takes'], original)
