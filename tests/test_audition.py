from tests.support import ClassroomCase


class AuditionTests(ClassroomCase):
    def test_gap_and_replay(self):
        clips = self.excerpts()
        draft = self.freeze(clips['C'], clips['B'])
        opened = self.open_listen('L', draft)
        self.assertEqual(opened['last_ordinal'], 0)
        with self.subTest(case='v4.jump_no_progress'):
            self.client.request('GET', f"/drafts/{draft['draft_id']}")
            self.block('L', 2, status=409, error='out_of_order')
            self.assertEqual(self.open_listen('L', draft), opened)
            self.assertEqual(self.delivery_ordinals('L'), [])
        with self.subTest(case='v4.committed_replay'):
            first = self.block('L', 1)
            self.assertEqual(first, {
                'listen_id': 'L', 'ordinal': 1, 'block': {'samples': [101, 102], 'source': {
                    'ordinal': 1, 'take_id': clips['C']['take_id'], 'start': 1, 'end': 3,
                    'draft_start': 0, 'draft_end': 2,
                }},
            })
            self.assertEqual(self.block('L', 1), first)
            self.assertEqual(self.block('L', 1), first)
            self.assertEqual(self.delivery_ordinals('L'), [1])
            self.assertEqual(self.open_listen('L', draft)['last_ordinal'], 1)
        with self.subTest(case='v4.reopen_frozen'):
            replacement = self.freeze(clips['A'], clips['D'])
            self.restart()
            self.assertEqual(self.lesson()['materials']['current_draft_id'], replacement['draft_id'])
            self.assertEqual(self.open_listen('L', draft)['draft_id'], draft['draft_id'])
            self.open_listen('L', replacement, status=409, error='listen_conflict')
            second = self.block('L', 2)
            self.assertEqual(second['block'], draft['blocks'][1])
            self.assertEqual(second['block']['samples'], [20, 21])
            self.assertEqual(self.open_listen('L', draft)['state'], 'complete')
            self.assertEqual(self.lesson()['review_rounds'][0]['draft_id'], draft['draft_id'])
        with self.subTest(case='v4.replay_after_stop'):
            self.open_listen('L-partial', draft)
            once = self.block('L-partial', 1)
            stopped = self.stop('L-partial')
            self.assertEqual(stopped['stop_at'], 1)
            self.assertEqual(stopped['state'], 'stopped')
            self.restart()
            self.assertEqual(self.stop('L-partial'), stopped)
            self.assertEqual(self.block('L-partial', 1), once)
            self.block('L-partial', 2, status=409, error='listen_stopped')
            self.assertEqual(self.delivery_ordinals('L-partial'), [1])
