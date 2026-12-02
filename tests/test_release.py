from http.client import RemoteDisconnected

from tests.support import ClassroomCase, selection


class ReleaseTests(ClassroomCase):
    def test_issue_and_recall(self):
        clips = self.excerpts()
        draft = self.freeze(clips['C'], clips['B'])
        self.hear('L-Z', draft)
        issued = self.issue('R', draft)
        self.assertEqual(issued, {
            'release_id': 'R', 'lesson_id': 'K', 'draft_id': draft['draft_id'],
            'sample_rate': 8000, 'samples': [101, 102, 20, 21],
            'witnesses': [{
                'listen_id': 'L-Z', 'listened_draft_id': draft['draft_id'],
                'target_left_ordinal': 1, 'target_right_ordinal': 2, 'target_offset': 2,
                'left_ordinal': 1, 'right_ordinal': 2,
                'key': {'left': [clips['C']['take_id'], 1, 3], 'right': [clips['B']['take_id'], 0, 2]},
            }],
        })
        with self.subTest(case='v5.issue_retry'):
            self.assertEqual(self.issue('R', draft), issued)
            other = self.freeze(clips['E'])
            self.issue('R', other, status=409, error='release_conflict')
            self.assertEqual(self.lesson()['handouts'], [{'release_id': 'R', 'draft_id': draft['draft_id']}])
        with self.subTest(case='v5.immutable_recall'):
            self.hear('L-A', draft)
            self.restart()
            rounds = self.lesson()['review_rounds']
            self.assertEqual([item['listen_id'] for item in rounds], ['L-A', 'L-Z'])
            self.assertEqual(self.recall('R'), issued)
            self.assertEqual(self.issue('R', draft), issued)
            self.assertEqual(self.lesson()['review_rounds'], rounds)
            self.assertEqual(self.lesson()['handouts'], [{'release_id': 'R', 'draft_id': draft['draft_id']}])
            new = self.issue('R-next', draft)
            self.assertEqual(new['witnesses'][0]['listen_id'], 'L-A')
        with self.subTest(case='v5.single_excerpt'):
            single = self.issue('R-single', other)
            self.assertEqual(single['samples'], [40])
            self.assertEqual(single['witnesses'], [])

    def test_reject_cross_session_pair(self):
        clips = self.excerpts()
        ab = self.freeze(clips['A'], clips['B'])
        cd = self.freeze(clips['C'], clips['D'])
        cb = self.freeze(clips['C'], clips['B'])
        self.hear('L-AB', ab)
        self.hear('L-CD', cd)
        with self.subTest(case='v6.no_success_index'):
            rejected = self.issue('R-CB', cb, status=409, error='insufficient_evidence')
            self.assertEqual(rejected['details'], {'missing_offsets': [2]})
            self.assert_no_release('R-CB')
        with self.subTest(case='v6.nonadjacent_same_listen'):
            ceb = self.freeze(clips['C'], clips['E'], clips['B'])
            self.hear('L-CEB', ceb)
            self.assertEqual(self.delivery_ordinals('L-CEB'), [1, 2, 3])
            self.issue('R-CB', cb, status=409, error='insufficient_evidence')
            self.assert_no_release('R-CB')
        self.hear('L-CB', cb)
        self.assertEqual(self.issue('R-CB', cb)['witnesses'][0]['listen_id'], 'L-CB')

    def test_keep_crossed_seam_after_stop(self):
        clips = self.excerpts()
        long = self.freeze(clips['C'], clips['B'], clips['E'])
        short = self.freeze(clips['C'], clips['B'])
        self.restart(drop_reply=('L', 2))
        self.open_listen('L', long)
        self.block('L', 1)
        with self.subTest(case='v7.response_lost_after_commit'):
            with self.assertRaises(RemoteDisconnected):
                self.block('L', 2)
            stopped = self.stop('L')
            self.assertEqual(stopped['stop_at'], 2)
            self.assertEqual(self.delivery_ordinals('L'), [1, 2])
            self.restart()
            self.assertEqual(self.stop('L'), stopped)
            right = self.block('L', 2)
            self.assertEqual(right, {'listen_id': 'L', 'ordinal': 2, 'block': long['blocks'][1]})
            self.assertEqual(right['block']['samples'], [20, 21])
            self.block('L', 3, status=409, error='listen_stopped')
            self.assertEqual(self.delivery_ordinals('L'), [1, 2])
            issued = self.issue('R', short)
            self.assertEqual(issued['samples'], [101, 102, 20, 21])
            self.assertEqual(issued['witnesses'], [{
                'listen_id': 'L', 'listened_draft_id': long['draft_id'],
                'target_left_ordinal': 1, 'target_right_ordinal': 2, 'target_offset': 2,
                'left_ordinal': 1, 'right_ordinal': 2,
                'key': {'left': [clips['C']['take_id'], 1, 3], 'right': [clips['B']['take_id'], 0, 2]},
            }])
            self.assertEqual(self.recall('R'), issued)
            self.assertEqual(self.lesson()['handouts'], [{'release_id': 'R', 'draft_id': short['draft_id']}])
            rejected = self.issue('R-long', long, status=409, error='insufficient_evidence')
            self.assertEqual(rejected['details']['missing_offsets'], [4])
            self.assert_no_release('R-long')

    def test_reject_uncrossed_seam(self):
        clips = self.excerpts()
        long = self.freeze(clips['C'], clips['B'], clips['E'])
        short = self.freeze(clips['C'], clips['B'])
        self.open_listen('L', long)
        first = self.block('L', 1)
        with self.subTest(case='v8.stop_before_right_commit'):
            self.client.request('GET', f"/drafts/{long['draft_id']}")
            stopped = self.stop('L')
            self.assertEqual(stopped['stop_at'], 1)
            self.restart()
            self.assertEqual(self.stop('L'), stopped)
            self.assertEqual(self.block('L', 1), first)
            self.block('L', 2, status=409, error='listen_stopped')
            self.assertEqual(self.delivery_ordinals('L'), [1])
            rejected = self.issue('R', short, status=409, error='insufficient_evidence')
            self.assertEqual(rejected['details']['missing_offsets'], [2])
            self.assert_no_release('R')

    def test_reuse_only_exact_seam(self):
        clips = self.excerpts()
        original = self.freeze(clips['C'], clips['B'])
        self.hear('L-CB', original)
        with self.subTest(case='v9.unchanged_pair_new_draft'):
            self.hear('L-EC', self.freeze(clips['E'], clips['C']))
            moved = self.freeze(clips['E'], clips['C'], clips['B'])
            issued = self.issue('R-moved', moved)
            self.assertEqual(issued['samples'], [40, 101, 102, 20, 21])
            other, reused = issued['witnesses']
            self.assertEqual(other['listen_id'], 'L-EC')
            self.assertEqual(reused, {
                'listen_id': 'L-CB', 'listened_draft_id': original['draft_id'],
                'target_left_ordinal': 2, 'target_right_ordinal': 3, 'target_offset': 3,
                'left_ordinal': 1, 'right_ordinal': 2,
                'key': {'left': [clips['C']['take_id'], 1, 3], 'right': [clips['B']['take_id'], 0, 2]},
            })
        with self.subTest(case='v9.same_samples_other_take'):
            new_take = self.take('C')['take_id']
            replaced = self.freeze(selection(new_take, 1, 3), clips['B'])
            self.assertEqual(replaced['samples'], original['samples'])
            self.issue('R-replaced', replaced, status=409, error='insufficient_evidence')
            self.assert_no_release('R-replaced')
        with self.subTest(case='v9.shifted_source_range'):
            repeated = self.take('P', [101, 102, 101, 102])['take_id']
            old_range = self.freeze(selection(repeated, 0, 2), clips['B'])
            self.hear('L-PB', old_range)
            shifted = self.freeze(selection(repeated, 2, 4), clips['B'])
            self.assertEqual(shifted['samples'], old_range['samples'])
            self.issue('R-shifted', shifted, status=409, error='insufficient_evidence')
            self.assert_no_release('R-shifted')
        reversed_pair = self.freeze(clips['B'], clips['C'])
        self.issue('R-reversed', reversed_pair, status=409, error='insufficient_evidence')
        self.assert_no_release('R-reversed')
