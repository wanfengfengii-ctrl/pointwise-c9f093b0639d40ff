"""Regression coverage for controlled signing and the two-station replacement."""
import os
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import quote

from handout_lab import (
    STAFF_KEY,
    pickup_request,
    prepare_controlled_pair,
    run_handout_scenario,
    staff_request,
    station,
)


os.environ.setdefault('POINTWISE_HANDOUT_STAFF_KEY', STAFF_KEY)


class HandoutApiCase(unittest.TestCase):
    def setUp(self):
        os.environ['POINTWISE_HANDOUT_STAFF_KEY'] = STAFF_KEY
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.stack = self.enterContext(ExitStack())
        self.classroom = self.stack.enter_context(station(self.root / 'classroom'))
        self.branch = self.stack.enter_context(station(self.root / 'branch'))
        self.drafts, self.r1, self.r2 = prepare_controlled_pair(self.classroom)

    # -- helpers -----------------------------------------------------------

    def staff(self, client, method, path, body=None, **kwargs):
        key = kwargs.pop('key', STAFF_KEY)
        return staff_request(client, method, path, body, key=key, **kwargs)

    def create_batch(self, bid='P', *, policy='branch', students=('A', 'B', 'C'),
                     delegated=('A', 'B'), client=None, **kwargs):
        client = client or self.classroom
        body = {'batch_id': bid, 'release_id': 'R1',
                'students': list(students), 'delegated': list(delegated)}
        if policy is not None:
            body['policy'] = policy
        body.update(kwargs)
        return self.staff(client, 'POST', '/handout-batches', body)

    def load(self, bid, load_artifact, client=None, **kw):
        client = client or self.branch
        return self.staff(client, 'POST', f'/handout-batches/{quote(bid, safe="")}/load',
                          {'load': load_artifact}, **kw)

    def replace(self, bid='P', replace_id='RP1', release_id='R2', client=None, **kw):
        client = client or self.classroom
        return self.staff(client, 'POST',
                          f'/handout-batches/{quote(bid, safe="")}/replace',
                          {'replace_id': replace_id, 'release_id': release_id}, **kw)

    def switch(self, bid, switch_artifact, client=None, **kw):
        client = client or self.branch
        return self.staff(client, 'POST',
                          f'/handout-batches/{quote(bid, safe="")}/switch',
                          {'switch': switch_artifact}, **kw)

    def confirm(self, bid, confirmation, client=None, **kw):
        client = client or self.classroom
        return self.staff(client, 'POST',
                          f'/handout-batches/{quote(bid, safe="")}/confirm',
                          {'confirmation': confirmation}, **kw)

    def view(self, bid='P', client=None, **kw):
        client = client or self.classroom
        return self.staff(client, 'GET', f'/handout-batches/{quote(bid, safe="")}', **kw)

    def pickup(self, client, bid, student, pickup_id, **kw):
        return pickup_request(client, bid, student, pickup_id, **kw)

    def full_switch(self, bid='P', policy='branch', students=('A', 'B', 'C'),
                    delegated=('A', 'B'), *, branch_pickups=None):
        """Create+load+replace+optional branch old pickups+switch.

        Returns (load, switch, confirmation, created).
        """
        created = self.create_batch(
            bid, policy=policy, students=students, delegated=delegated)
        load_artifact = created['load']
        self.load(bid, load_artifact)
        replaced = self.replace(bid)
        switch_artifact = replaced['switch']
        for student, pickup_id in (branch_pickups or []):
            self.pickup(self.branch, bid, student, pickup_id)
        switched = self.switch(bid, switch_artifact)
        return load_artifact, switch_artifact, switched['confirmation'], created

    # -- controlled signing and ordinary reads -----------------------------

    def test_staff_key_required_for_business_operations(self):
        self.classroom.request('POST', '/releases', {
            'release_id': 'RC', 'draft_id': self.drafts['R1'], 'controlled': True,
        }, status=409, error='staff_unauthorized')
        self.staff(self.classroom, 'GET', '/staff/releases/R1')
        self.staff(self.classroom, 'GET', '/staff/releases/R1', key='nope',
                   status=409, error='staff_unauthorized')
        self.classroom.request('GET', '/staff/releases/R1',
                               status=409, error='staff_unauthorized')
        self.classroom.request('POST', '/handout-batches', {
            'batch_id': 'X', 'release_id': 'R1', 'students': ['A'], 'delegated': ['A'],
        }, status=409, error='staff_unauthorized')
        self.classroom.request('GET', '/handout-batches/P',
                               status=409, error='staff_unauthorized')

    def test_controlled_release_hidden_from_ordinary_channels(self):
        staff_view = self.staff(self.classroom, 'GET', '/staff/releases/R1')
        self.assertEqual(staff_view, {**self.r1, 'controlled': True})
        self.staff(self.classroom, 'GET', '/staff/releases/NOPE',
                   status=404, error='no_release')
        self.classroom.request('GET', '/releases/R1', status=404, error='no_release')
        lesson = self.classroom.request('GET', '/lessons/K')
        self.assertEqual(lesson['handouts'], [])

        # An ordinary release on the same draft stays fully visible.
        ordinary = self.classroom.request('POST', '/releases', {
            'release_id': 'R0', 'draft_id': self.drafts['R1'],
        })
        self.assertEqual(ordinary['samples'], [101])
        self.assertEqual(self.classroom.request('GET', '/releases/R0'), ordinary)
        self.assertEqual(
            [item['release_id'] for item in self.classroom.request('GET', '/lessons/K')['handouts']],
            ['R0'],
        )
        staff_r0 = self.staff(self.classroom, 'GET', '/staff/releases/R0')
        self.assertEqual(staff_r0['controlled'], False)

        # Re-delivery must keep both draft and controlled intent identical.
        self.staff(self.classroom, 'POST', '/releases', {
            'release_id': 'R1', 'draft_id': self.drafts['R1'], 'controlled': True,
        })
        self.classroom.request('POST', '/releases', {
            'release_id': 'R1', 'draft_id': self.drafts['R1'],
        }, status=409, error='release_conflict')
        self.staff(self.classroom, 'POST', '/releases', {
            'release_id': 'R1', 'draft_id': self.drafts['R2'], 'controlled': True,
        }, status=409, error='release_conflict')
        # Wrong staff key blocks even an otherwise identical controlled replay.
        self.staff(self.classroom, 'POST', '/releases', {
            'release_id': 'R1', 'draft_id': self.drafts['R1'], 'controlled': True,
        }, key='wrong', status=409, error='staff_unauthorized')

    # -- batch creation validation ----------------------------------------

    def test_batch_create_validation_and_replay(self):
        # An ordinary (non-controlled) signed release exists for the conflict case.
        self.classroom.request('POST', '/releases', {
            'release_id': 'R0', 'draft_id': self.drafts['R1'],
        })
        bad_bodies = [
            ({'batch_id': 'B1', 'release_id': 'R1', 'students': [], 'delegated': ['A']},
             400, 'invalid_field'),
            ({'batch_id': 'B2', 'release_id': 'R1', 'students': ['A', 'A'], 'delegated': ['A']},
             400, 'invalid_field'),
            ({'batch_id': 'B3', 'release_id': 'R1', 'students': ['A'], 'delegated': []},
             400, 'invalid_field'),
            ({'batch_id': 'B4', 'release_id': 'R1', 'students': ['A'], 'delegated': ['B']},
             400, 'invalid_field'),
            ({'batch_id': 'B5', 'release_id': 'R1', 'students': ['A', 'B'], 'delegated': ['A', 'A']},
             400, 'invalid_field'),
            ({'batch_id': 'B6', 'release_id': 'R1', 'students': ['A'], 'delegated': ['A'],
              'policy': 'both'}, 400, 'invalid_policy'),
            ({'batch_id': 7, 'release_id': 'R1', 'students': ['A'], 'delegated': ['A']},
             400, 'invalid_field'),
            ({'batch_id': 'B7', 'release_id': 'NOPE', 'students': ['A'], 'delegated': ['A']},
             404, 'no_release'),
            ({'batch_id': 'B8', 'release_id': 'R0', 'students': ['A'], 'delegated': ['A']},
             409, 'not_controlled'),
        ]
        for body, status, error in bad_bodies:
            with self.subTest(body=body):
                self.staff(self.classroom, 'POST', '/handout-batches', body,
                           status=status, error=error)

        first = self.create_batch('PB', policy='branch')
        replay = self.create_batch('PB', policy='branch')
        self.assertEqual(replay['load'], first['load'])
        # Same batch number with a changed roster conflicts.
        self.staff(self.classroom, 'POST', '/handout-batches', {
            'batch_id': 'PB', 'release_id': 'R1',
            'students': ['A', 'B', 'C'], 'delegated': ['A'], 'policy': 'branch',
        }, status=409, error='batch_conflict')
        self.staff(self.classroom, 'GET', '/handout-batches/missing',
                   status=404, error='unknown_batch')
        self.pickup(self.classroom, 'NOPE', 'A', 'QA', status=404, error='unknown_batch')

    def test_policy_defaults_to_branch(self):
        created = self.staff(self.classroom, 'POST', '/handout-batches', {
            'batch_id': 'PD', 'release_id': 'R1',
            'students': ['A'], 'delegated': ['A'],
        })
        self.assertEqual(created['load']['policy'], 'branch')
        self.assertEqual(self.view('PD')['policy'], 'branch')

    def test_policy_can_come_from_environment(self):
        old = os.environ.get('POINTWISE_HANDOUT_POLICY')
        os.environ['POINTWISE_HANDOUT_POLICY'] = 'classroom'
        try:
            created = self.staff(self.classroom, 'POST', '/handout-batches', {
                'batch_id': 'PE', 'release_id': 'R1',
                'students': ['A'], 'delegated': ['A'],
            })
            self.assertEqual(created['load']['policy'], 'classroom')
            self.assertEqual(self.view('PE')['policy'], 'classroom')
        finally:
            if old is None:
                os.environ.pop('POINTWISE_HANDOUT_POLICY', None)
            else:
                os.environ['POINTWISE_HANDOUT_POLICY'] = old

    # -- replacement rules -------------------------------------------------

    def test_replace_requires_same_lesson_controlled_different_number(self):
        self.create_batch('PR')
        self.classroom.request('POST', '/releases', {
            'release_id': 'R0', 'draft_id': self.drafts['R1'],
        })
        self.replace('PR', release_id='MISSING', status=404, error='no_release')
        self.replace('PR', release_id='R0', status=409, error='not_controlled')
        self.replace('PR', release_id='R1', status=409, error='same_release')

        # A controlled correction signed in another lesson is rejected.
        self.classroom.request('POST', '/lessons', {'lesson_id': 'K2', 'name': '另一课'})
        take = self.classroom.request('POST', '/takes', {
            'lesson_id': 'K2', 'source_id': 'X', 'sample_rate': 8000, 'samples': [7, 8, 9],
        })
        draft = self.classroom.request('POST', '/drafts', {
            'lesson_id': 'K2',
            'excerpts': [{'take_id': take['take_id'], 'start': 0, 'end': 1}],
        })
        self.staff(self.classroom, 'POST', '/releases', {
            'release_id': 'RX', 'draft_id': draft['draft_id'], 'controlled': True,
        })
        self.replace('PR', release_id='RX', status=409, error='lesson_mismatch')

        replaced = self.replace('PR')
        self.assertEqual(replaced['state'], 'pending')
        self.assertEqual(replaced['switch']['kind'], 'handout-switch')
        again = self.replace('PR')
        self.assertEqual(again['switch'], replaced['switch'])
        self.assertEqual(again['state'], 'pending')
        self.replace('PR', replace_id='RP2', status=409, error='replace_conflict')
        self.replace('PR', replace_id='RP1', release_id='R1',
                     status=409, error='replace_conflict')
        view = self.view('PR')
        self.assertEqual((view['state'], view['release_id']), ('pending', 'R2'))

    # -- load / switch artifact protocol -----------------------------------

    def test_switch_before_load_waits_then_replays(self):
        created = self.create_batch('PL', policy='classroom')
        switch = self.replace('PL')['switch']
        waiting = self.switch('PL', switch, status=202)
        self.assertEqual(waiting['status'], 'awaiting_load')
        self.load('PL', created['load'])
        switched = self.switch('PL', switch)
        self.assertEqual(set(switched), {'batch_id', 'replace_id', 'confirmation'})
        self.assertEqual(self.switch('PL', switch)['confirmation'], switched['confirmation'])

        # Path/artifact batch mismatch is a cross-piece conflict.
        self.switch('OTHER', switch, status=409, error='artifact_mismatch')
        # A different load piece for the same batch conflicts on replay.
        tampered_load = {**created['load'], 'delegated': ['A']}
        self.load('PL', tampered_load, status=409, error='load_conflict')
        # Malformed artifact shape is a field error.
        self.switch('PL', {'kind': 'nope'}, status=400, error='invalid_artifact')

    # -- pickup binding ----------------------------------------------------

    def test_pickup_binding_and_station_roster(self):
        created = self.create_batch('PP', policy='branch')
        self.load('PP', created['load'])

        self.pickup(self.branch, 'PP', 'C', 'QC', status=409, error='not_delegated')
        self.pickup(self.classroom, 'PP', 'Z', 'QZ', status=409,
                    error='student_not_in_batch')
        # Delegated students are handled at the branch while the batch is original.
        self.pickup(self.classroom, 'PP', 'A', 'QA-CL', status=409,
                    error='delegated_to_branch')

        qa = self.pickup(self.branch, 'PP', 'A', 'QA')
        self.assertEqual(qa, {
            'batch_id': 'PP', 'student_id': 'A', 'pickup_id': 'QA', 'site': 'branch',
            'release_id': 'R1', 'samples': [101], 'source': self.r1,
        })
        self.assertEqual(self.pickup(self.branch, 'PP', 'A', 'QA'), qa)
        # Same number, changed student parameter.
        self.branch.request('POST', '/handout-pickups', {
            'batch_id': 'PP', 'student_id': 'B', 'pickup_id': 'QA',
        }, status=409, error='pickup_conflict')
        # Same student, another number.
        self.pickup(self.branch, 'PP', 'A', 'QA2', status=409, error='pickup_conflict')
        # Missing pickup field.
        self.branch.request('POST', '/handout-pickups', {
            'batch_id': 'PP', 'student_id': 'A',
        }, status=400, error='invalid_fields')

        # A non-delegated student may take R1 at the classroom before replacement.
        qc = self.pickup(self.classroom, 'PP', 'C', 'QC')
        self.assertEqual(qc['site'], 'classroom')
        self.assertEqual(qc['release_id'], 'R1')
        self.assertEqual(qc['samples'], [101])
        self.assertEqual(qc['source'], self.r1)
        self.assertEqual(self.pickup(self.classroom, 'PP', 'C', 'QC'), qc)
        self.pickup(self.classroom, 'PP', 'C', 'QC2', status=409, error='pickup_conflict')

    # -- policy=classroom full wait/return flow ----------------------------

    def test_classroom_policy_waits_for_confirmation_then_opens(self):
        _, _, confirmation, _ = self.full_switch(
            'PC', policy='classroom', branch_pickups=[('A', 'QA')])
        # full_switch already switched; move through confirm deliberately below.
        # The helper switched but did not confirm; assert the pre-confirm gates.
        wait = self.pickup(self.classroom, 'PC', 'B', 'QBW', status=202)
        self.assertEqual(wait['status'], 'awaiting_confirmation')
        self.assertEqual(self.pickup(self.classroom, 'PC', 'B', 'QBW', status=202), wait)
        self.pickup(self.branch, 'PC', 'B', 'QB', status=409,
                    error='returned_to_classroom')

        done = self.confirm('PC', confirmation)
        self.assertEqual(done, {'batch_id': 'PC', 'replace_id': 'RP1', 'state': 'complete'})
        view = self.view('PC')
        self.assertEqual(view['policy'], 'classroom')
        self.assertEqual(view['confirmed'], {'A': self.r1, 'B': 'classroom'})

        qb = self.pickup(self.classroom, 'PC', 'B', 'QBW')
        self.assertEqual(qb, {
            'batch_id': 'PC', 'student_id': 'B', 'pickup_id': 'QBW',
            'site': 'classroom', 'release_id': 'R2', 'samples': [102], 'source': self.r2,
        })
        self.assertEqual(self.pickup(self.classroom, 'PC', 'B', 'QBW'), qb)
        self.pickup(self.classroom, 'PC', 'B', 'QBN', status=409, error='pickup_conflict')
        self.pickup(self.branch, 'PC', 'B', 'QBX', status=409,
                    error='returned_to_classroom')
        self.pickup(self.classroom, 'PC', 'A', 'QA-CL', status=409,
                    error='already_delivered')
        qa = self.pickup(self.branch, 'PC', 'A', 'QA')
        self.assertEqual(qa['samples'], [101])

    # -- policy=branch completion gates classroom -------------------------

    def test_branch_policy_completion_marks_residual_at_branch(self):
        _, _, confirmation, _ = self.full_switch('PB', policy='branch')
        self.confirm('PB', confirmation)
        view = self.view('PB')
        self.assertEqual(view['state'], 'complete')
        self.assertEqual(view['confirmed'], {'A': 'branch', 'B': 'branch'})
        self.pickup(self.classroom, 'PB', 'A', 'QA-CL', status=409,
                    error='remaining_at_branch')
        qa = self.pickup(self.branch, 'PB', 'A', 'QA')
        self.assertEqual((qa['site'], qa['release_id'], qa['samples']),
                         ('branch', 'R2', [102]))
        self.assertEqual(self.pickup(self.branch, 'PB', 'A', 'QA'), qa)

    # -- confirmation coverage / idempotency -------------------------------

    def test_confirmation_must_cover_all_delegated(self):
        _, switch, confirmation, _ = self.full_switch('PK', policy='branch')
        truncated = {**confirmation, 'entries': confirmation['entries'][:1]}
        self.confirm('PK', truncated, status=409, error='confirmation_incomplete')
        self.assertEqual(self.view('PK')['state'], 'pending')

        wrong_replace = {**confirmation, 'replace_id': 'RP-WRONG'}
        self.confirm('PK', wrong_replace, status=409, error='artifact_mismatch')

        done = self.confirm('PK', confirmation)
        self.assertEqual(done['state'], 'complete')
        self.assertEqual(self.confirm('PK', confirmation), done)
        self.confirm('PK', {**confirmation, 'policy': 'classroom'},
                     status=409, error='confirmation_conflict')

        # Confirming a batch that never had a replacement is a conflict.
        created = self.create_batch('PN', policy='branch')
        self.load('PN', created['load'])
        self.confirm('PN', {
            'kind': 'handout-confirmation', 'batch_id': 'PN', 'replace_id': 'RPX',
            'policy': 'branch',
            'entries': [{'student_id': 'A', 'kind': 'site', 'pickup_site': 'branch'}],
        }, status=409, error='no_replace')

    # -- percent-encoded batch numbers in paths ----------------------------

    def test_encoded_batch_id_path(self):
        bid = 'P 批-1'
        created = self.create_batch(bid, policy='branch',
                                    students=('A',), delegated=('A',))
        self.assertEqual(created['batch_id'], bid)
        encoded = quote(bid, safe='')
        view = self.staff(self.classroom, 'GET', f'/handout-batches/{encoded}')
        self.assertEqual(view['batch_id'], bid)
        self.load(bid, created['load'])
        replaced = self.staff(
            self.classroom, 'POST', f'/handout-batches/{encoded}/replace',
            {'replace_id': 'RP-E', 'release_id': 'R2'})
        self.assertEqual(replaced['batch_id'], bid)
        switched = self.switch(bid, replaced['switch'])
        self.assertEqual(switched['batch_id'], bid)

    # -- restart persistence across both independent stations --------------

    def test_pickup_and_batch_survive_station_restart(self):
        root = self.root
        with station(root / 'restart-classroom') as classroom, \
                station(root / 'restart-branch') as branch:
            drafts, r1, r2 = prepare_controlled_pair(classroom)
            created = staff_request(classroom, 'POST', '/handout-batches', {
                'batch_id': 'PR2', 'release_id': 'R1',
                'students': ['A', 'B', 'C'], 'delegated': ['A', 'B'], 'policy': 'classroom',
            })
            staff_request(branch, 'POST', '/handout-batches/PR2/load',
                           {'load': created['load']})
            qa = pickup_request(branch, 'PR2', 'A', 'QA-R')
            replaced = staff_request(classroom, 'POST', '/handout-batches/PR2/replace',
                                     {'replace_id': 'RP-R', 'release_id': 'R2'})
            switched = staff_request(branch, 'POST', '/handout-batches/PR2/switch',
                                     {'switch': replaced['switch']})
            staff_request(classroom, 'POST', '/handout-batches/PR2/confirm',
                          {'confirmation': switched['confirmation']})
            qb = pickup_request(classroom, 'PR2', 'B', 'QB-R')
            self.assertEqual(qb['samples'], [102])

        with station(root / 'restart-classroom') as classroom2, \
                station(root / 'restart-branch') as branch2:
            view = staff_request(classroom2, 'GET', '/handout-batches/PR2')
            self.assertEqual(view['state'], 'complete')
            self.assertEqual(view['confirmed']['B'], 'classroom')
            self.assertEqual(pickup_request(branch2, 'PR2', 'A', 'QA-R'), qa)
            self.assertEqual(pickup_request(classroom2, 'PR2', 'B', 'QB-R'), qb)


class HandoutScenarioTests(unittest.TestCase):
    def test_full_two_station_scenario(self):
        scenario = run_handout_scenario()
        self.assertTrue(scenario['ok'])
        self.assertEqual({case['batch_id'] for case in scenario['cases']},
                         {'P', 'P2', 'P3'})
        branch_case = scenario['cases'][0]
        self.assertTrue(branch_case['dropped_qa_reply'])
        self.assertEqual(branch_case['qa_first_execution']['samples'], [101])
        self.assertEqual(branch_case['b_branch_r2']['samples'], [102])
        self.assertEqual(branch_case['final_batch']['confirmed']['B'], 'branch')
        classroom_case = scenario['cases'][1]
        self.assertEqual(classroom_case['b_classroom_r2']['site'], 'classroom')
        prepick_case = scenario['cases'][2]
        self.assertEqual(prepick_case['b3_kept_old']['samples'], [101])
        self.assertEqual(prepick_case['a3_new']['samples'], [102])


if __name__ == '__main__':
    unittest.main()
