import argparse
from contextlib import contextmanager
from http.client import RemoteDisconnected
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Lock, Thread

from lessons.http import make_handler
from tests.http_support import Client


STAFF_KEY = 'pointwise-handout-staff-key'


def staff_headers(key=STAFF_KEY):
    return {'X-Handout-Staff': key}


def staff_request(client, method, path, body=None, *, status=200, error=None, key=STAFF_KEY):
    return client.request(
        method, path, body, status=status, error=error, headers=staff_headers(key),
    )


def prepare_controlled_pair(client):
    """Build the K lesson with R1=[101] and R2=[102] as controlled releases."""
    drafts = prepare_drafts(client)
    r1 = staff_request(client, 'POST', '/releases',
                      {'release_id': 'R1', 'draft_id': drafts['R1'], 'controlled': True})
    r2 = staff_request(client, 'POST', '/releases',
                      {'release_id': 'R2', 'draft_id': drafts['R2'], 'controlled': True})
    return drafts, r1, r2


def pickup_request(client, batch_id, student_id, pickup_id, *, status=200, error=None):
    return client.request('POST', '/handout-pickups', {
        'batch_id': batch_id, 'student_id': student_id, 'pickup_id': pickup_id,
    }, status=status, error=error)


def expected_execution(batch_id, student_id, pickup_id, site, release_id, samples, receipt):
    return {
        'batch_id': batch_id, 'student_id': student_id, 'pickup_id': pickup_id,
        'site': site, 'release_id': release_id, 'samples': samples, 'source': receipt,
    }


def ready_handler(base):
    class ReadyHandler(base):
        def do_GET(self):
            if self.path == "/health":
                self._respond(200, {"status": "ready"})
            else:
                super().do_GET()

    return ReadyHandler


@contextmanager
def station(data_dir, *, factory=make_handler, drop_reply=None):
    """Serve one isolated data directory and optionally drop its first matching 200."""
    lock = Lock()
    pending = drop_reply

    class Handler(ready_handler(factory(data_dir))):
        def log_message(self, format, *args):
            pass

        def _respond(self, status, payload):
            nonlocal pending
            with lock:
                drop = status == 200 and pending == (self.command, self.path)
                if drop:
                    pending = None
            if drop:
                self.close_connection = True
                self.connection.shutdown(socket.SHUT_WR)
                return
            super()._respond(status, payload)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        worker.start()
        try:
            yield Client(server.server_port)
        finally:
            server.shutdown()
            worker.join()


def prepare_drafts(client):
    client.request("POST", "/lessons", {"lesson_id": "K", "name": "配音换发练习"})
    take = client.request("POST", "/takes", {
        "lesson_id": "K", "source_id": "C", "sample_rate": 8000,
        "samples": [100, 101, 102, 103],
    })
    drafts = {}
    for release_id, start in (("R1", 1), ("R2", 2)):
        drafts[release_id] = client.request("POST", "/drafts", {
            "lesson_id": "K",
            "excerpts": [{"take_id": take["take_id"], "start": start, "end": start + 1}],
        })["draft_id"]
    return drafts


def check_fixture():
    with TemporaryDirectory() as directory:
        classroom = Path(directory) / "classroom"
        branch = Path(directory) / "branch"
        with station(classroom, drop_reply=("POST", "/releases")) as client:
            drafts = prepare_drafts(client)
            first = {"release_id": "R1", "draft_id": drafts["R1"]}
            try:
                client.request("POST", "/releases", first)
            except RemoteDisconnected:
                pass
            else:
                raise AssertionError("the selected response was not dropped")
            old = client.request("GET", "/releases/R1")
            if client.request("POST", "/releases", first) != old:
                raise AssertionError("retry changed the signed receipt")
            client.request("POST", "/releases", {"release_id": "R2", "draft_id": drafts["R2"]})
        with station(branch) as client:
            client.request("GET", "/health")
            client.request("GET", "/releases/R1", status=404, error="no_release")
        with station(classroom) as client:
            found = {rid: client.request("GET", f"/releases/{rid}") for rid in drafts}
            if found["R1"] != old:
                raise AssertionError("reopening changed the signed receipt")
            listed = [item["release_id"] for item in client.request("GET", "/lessons/K")["handouts"]]
    samples = {rid: receipt["samples"] for rid, receipt in found.items()}
    if samples != {"R1": [101], "R2": [102]} or listed != ["R1", "R2"]:
        raise AssertionError(f"unexpected classroom releases: {samples!r}, {listed!r}")
    print(json.dumps({"samples": samples, "listed": listed}, ensure_ascii=False))


def _case_branch_policy(root):
    """The HANDOUTS work sample: policy=branch, lost QA reply, B takes R2 at branch."""
    classroom_dir = root / 'classroom-branch-policy'
    branch_dir = root / 'branch-branch-policy'
    facts = {'policy': 'branch', 'batch_id': 'P'}
    with station(classroom_dir) as classroom:
        _, r1, r2 = prepare_controlled_pair(classroom)
        classroom.request('GET', '/releases/R1', status=404, error='no_release')
        listed = [item['release_id'] for item in classroom.request('GET', '/lessons/K')['handouts']]
        if listed != []:
            raise AssertionError(f'controlled releases must not be listed: {listed}')
        staff_request(classroom, 'GET', '/staff/releases/R1')
        staff_request(classroom, 'GET', '/staff/releases/R1', key='wrong-key',
                      status=409, error='staff_unauthorized')
        classroom.request('POST', '/handout-batches', {
            'batch_id': 'P', 'release_id': 'R1',
            'students': ['A', 'B', 'C'], 'delegated': ['A', 'B'], 'policy': 'branch',
        }, status=409, error='staff_unauthorized')
        created = staff_request(classroom, 'POST', '/handout-batches', {
            'batch_id': 'P', 'release_id': 'R1',
            'students': ['A', 'B', 'C'], 'delegated': ['A', 'B'], 'policy': 'branch',
        })
        load = created['load']
        if load['kind'] != 'handout-load' or load['batch_id'] != 'P' or load['policy'] != 'branch':
            raise AssertionError(f'bad load piece: {load!r}')
        if load['receipt']['samples'] != [101] or load['delegated'] != ['A', 'B']:
            raise AssertionError(f'bad load content: {load!r}')
        facts['load'] = load

    # Classroom is down; the branch has only its independent store.
    with station(branch_dir, drop_reply=('POST', '/handout-pickups')) as branch:
        staff_request(branch, 'POST', '/handout-batches/P/load', {'load': load})
        staff_request(branch, 'POST', '/handout-batches/P/load', {'load': load})
        branch.request('GET', '/releases/R1', status=404, error='no_release')
        try:
            pickup_request(branch, 'P', 'A', 'QA')
        except RemoteDisconnected:
            facts['dropped_qa_reply'] = True
        else:
            raise AssertionError('the QA success reply was not dropped')
        qa = pickup_request(branch, 'P', 'A', 'QA')
        if qa != expected_execution('P', 'A', 'QA', 'branch', 'R1', [101], r1):
            raise AssertionError(f'QA first execution mismatch: {qa!r}')
        if pickup_request(branch, 'P', 'A', 'QA') != qa:
            raise AssertionError('QA replay changed the first execution')
        # Same successful number with a changed student parameter -> 409.
        branch.request('POST', '/handout-pickups',
                       {'batch_id': 'P', 'student_id': 'B', 'pickup_id': 'QA'},
                       status=409, error='pickup_conflict')
        # Same student opening a second number -> 409.
        pickup_request(branch, 'P', 'A', 'QA2', status=409, error='pickup_conflict')
        facts['qa_first_execution'] = qa

        with station(classroom_dir) as classroom2:
            reopened = staff_request(classroom2, 'GET', '/handout-batches/P')
            if reopened != {'batch_id': 'P', 'release_id': 'R1', 'policy': 'branch',
                           'state': 'original', 'confirmed': {}}:
                raise AssertionError(f'classroom did not reopen the batch: {reopened!r}')
            replaced = staff_request(classroom2, 'POST', '/handout-batches/P/replace',
                                     {'replace_id': 'RP1', 'release_id': 'R2'})
            switch = replaced['switch']
            if replaced['state'] != 'pending' or switch['kind'] != 'handout-switch':
                raise AssertionError(f'bad replace response: {replaced!r}')
            replay_replace = staff_request(classroom2, 'POST', '/handout-batches/P/replace',
                                           {'replace_id': 'RP1', 'release_id': 'R2'})
            if replay_replace['switch'] != switch or replay_replace['state'] != 'pending':
                raise AssertionError('replace replay did not return the original switch')
            staff_request(classroom2, 'POST', '/handout-batches/P/replace',
                         {'replace_id': 'RP2', 'release_id': 'R2'},
                         status=409, error='replace_conflict')
            staff_request(classroom2, 'POST', '/handout-batches/P/replace',
                         {'replace_id': 'RP1', 'release_id': 'R1'},
                         status=409, error='replace_conflict')

            qc = pickup_request(classroom2, 'P', 'C', 'QC')
            if qc != expected_execution('P', 'C', 'QC', 'classroom', 'R2', [102], r2):
                raise AssertionError(f'C did not receive R2 at classroom: {qc!r}')
            if pickup_request(classroom2, 'P', 'C', 'QC') != qc:
                raise AssertionError('QC replay mismatch')
            pickup_request(classroom2, 'P', 'C', 'QC2', status=409, error='pickup_conflict')
            wait_b = pickup_request(classroom2, 'P', 'B', 'QB-WAIT', status=202)
            if wait_b.get('status') != 'awaiting_confirmation':
                raise AssertionError(f'B classroom wait should be 202: {wait_b!r}')
            if pickup_request(classroom2, 'P', 'B', 'QB-WAIT', status=202) != wait_b:
                raise AssertionError('waiting same-number retry changed response')
            pending_view = staff_request(classroom2, 'GET', '/handout-batches/P')
            if pending_view['state'] != 'pending' or pending_view['release_id'] != 'R2' \
                    or pending_view['confirmed'] != {}:
                raise AssertionError(f'bad pending batch view: {pending_view!r}')
            facts['c_classroom_r2'] = qc
            facts['b_classroom_wait'] = wait_b

            switched = staff_request(branch, 'POST', '/handout-batches/P/switch',
                                     {'switch': switch})
            confirmation = switched['confirmation']
            if switched['batch_id'] != 'P' or switched['replace_id'] != 'RP1':
                raise AssertionError(f'bad switch response: {switched!r}')
            if staff_request(branch, 'POST', '/handout-batches/P/switch',
                             {'switch': switch})['confirmation'] != confirmation:
                raise AssertionError('switch replay changed confirmation')
            facts['confirmation'] = confirmation

            # The confirmation is withheld from the classroom; the branch is
            # already switched, so under policy=branch B first-takes R2 there.
            qb = pickup_request(branch, 'P', 'B', 'QB')
            if qb != expected_execution('P', 'B', 'QB', 'branch', 'R2', [102], r2):
                raise AssertionError(f'B did not receive R2 at branch after switch: {qb!r}')
            if pickup_request(branch, 'P', 'B', 'QB') != qb:
                raise AssertionError('QB replay mismatch')
            pickup_request(branch, 'P', 'B', 'QB2', status=409, error='pickup_conflict')
            if pickup_request(classroom2, 'P', 'B', 'QB-WAIT', status=202) != wait_b:
                raise AssertionError('B should still wait at classroom before confirm')
            if pickup_request(branch, 'P', 'A', 'QA') != qa:
                raise AssertionError('A QA replay after switch must keep R1 first execution')
            pickup_request(branch, 'P', 'A', 'QA-LATE', status=409, error='pickup_conflict')
            facts['b_branch_r2'] = qb

            done = staff_request(classroom2, 'POST', '/handout-batches/P/confirm',
                                 {'confirmation': confirmation})
            if done != {'batch_id': 'P', 'replace_id': 'RP1', 'state': 'complete'}:
                raise AssertionError(f'confirm response mismatch: {done!r}')
            if staff_request(classroom2, 'POST', '/handout-batches/P/confirm',
                             {'confirmation': confirmation}) != done:
                raise AssertionError('confirm replay mismatch')
            final_view = staff_request(classroom2, 'GET', '/handout-batches/P')
            if final_view['state'] != 'complete' or final_view['release_id'] != 'R2':
                raise AssertionError(f'bad complete view: {final_view!r}')
            if final_view['confirmed'] != {'A': r1, 'B': 'branch'}:
                raise AssertionError(f'confirmed map mismatch: {final_view["confirmed"]!r}')
            facts['final_batch'] = final_view

            # Policy=branch: classroom never first-delivers to delegated after核回.
            pickup_request(classroom2, 'P', 'B', 'QB-WAIT', status=409,
                           error='remaining_at_branch')
            pickup_request(classroom2, 'P', 'B', 'QB-CL', status=409,
                           error='remaining_at_branch')
            pickup_request(classroom2, 'P', 'A', 'QA-CL', status=409,
                           error='already_delivered')
            if pickup_request(classroom2, 'P', 'C', 'QC') != qc:
                raise AssertionError('C replay after completion changed')

    # Reopen both stations on the same stores: first executions and batch survive.
    with station(classroom_dir) as classroom3, station(branch_dir) as branch2:
        view = staff_request(classroom3, 'GET', '/handout-batches/P')
        if view['state'] != 'complete' or view['confirmed'] != {'A': r1, 'B': 'branch'}:
            raise AssertionError(f'batch did not survive restart: {view!r}')
        if pickup_request(branch2, 'P', 'A', 'QA') != qa:
            raise AssertionError('QA first execution did not survive branch restart')
        if pickup_request(branch2, 'P', 'B', 'QB') != qb:
            raise AssertionError('QB first execution did not survive branch restart')
        if pickup_request(classroom3, 'P', 'C', 'QC') != qc:
            raise AssertionError('QC first execution did not survive classroom restart')
    facts['restart_replays'] = 'ok'
    return facts


def _case_classroom_policy(root):
    """policy=classroom: residual R2 waits for核回 then opens at the classroom."""
    classroom_dir = root / 'classroom-classroom-policy'
    branch_dir = root / 'branch-classroom-policy'
    facts = {'policy': 'classroom', 'batch_id': 'P2'}
    with station(classroom_dir) as classroom:
        _, r1, r2 = prepare_controlled_pair(classroom)
        created = staff_request(classroom, 'POST', '/handout-batches', {
            'batch_id': 'P2', 'release_id': 'R1',
            'students': ['A2', 'B2', 'C2'], 'delegated': ['A2', 'B2'],
            'policy': 'classroom',
        })
        load = created['load']
        if load['policy'] != 'classroom':
            raise AssertionError(f'load policy mismatch: {load!r}')

    with station(branch_dir) as branch:
        staff_request(branch, 'POST', '/handout-batches/P2/load', {'load': load})
        qa2 = pickup_request(branch, 'P2', 'A2', 'QA2')
        if qa2 != expected_execution('P2', 'A2', 'QA2', 'branch', 'R1', [101], r1):
            raise AssertionError(f'A2 old first execution mismatch: {qa2!r}')
        pickup_request(branch, 'P2', 'C2', 'QC2', status=409, error='not_delegated')

        with station(classroom_dir) as classroom2:
            replaced = staff_request(classroom2, 'POST', '/handout-batches/P2/replace',
                                    {'replace_id': 'RP2', 'release_id': 'R2'})
            switch = replaced['switch']
            qc2 = pickup_request(classroom2, 'P2', 'C2', 'QC2')
            if qc2 != expected_execution('P2', 'C2', 'QC2', 'classroom', 'R2', [102], r2):
                raise AssertionError(f'C2 R2 mismatch: {qc2!r}')
            wait = pickup_request(classroom2, 'P2', 'B2', 'QB2W', status=202)
            if pickup_request(classroom2, 'P2', 'B2', 'QB2W', status=202) != wait:
                raise AssertionError('B2 waiting retry mismatch')

            switched = staff_request(branch, 'POST', '/handout-batches/P2/switch',
                                      {'switch': switch})
            confirmation = switched['confirmation']
            if confirmation['policy'] != 'classroom':
                raise AssertionError(f'confirmation policy mismatch: {confirmation!r}')
            # Before核回 reaches the classroom, the branch must not open R2 to B2.
            pickup_request(branch, 'P2', 'B2', 'QB2', status=409,
                           error='returned_to_classroom')
            if pickup_request(classroom2, 'P2', 'B2', 'QB2W', status=202) != wait:
                raise AssertionError('B2 should keep waiting at classroom')

            done = staff_request(classroom2, 'POST', '/handout-batches/P2/confirm',
                                 {'confirmation': confirmation})
            if done['state'] != 'complete':
                raise AssertionError(f'P2 confirm not complete: {done!r}')
            view = staff_request(classroom2, 'GET', '/handout-batches/P2')
            if view['confirmed'] != {'A2': r1, 'B2': 'classroom'}:
                raise AssertionError(f'P2 confirmed map mismatch: {view["confirmed"]!r}')
            facts['final_batch'] = view

            # Same waiting number now continues as the successful classroom first take.
            qb2 = pickup_request(classroom2, 'P2', 'B2', 'QB2W')
            if qb2 != expected_execution('P2', 'B2', 'QB2W', 'classroom', 'R2', [102], r2):
                raise AssertionError(f'B2 classroom R2 mismatch: {qb2!r}')
            if pickup_request(classroom2, 'P2', 'B2', 'QB2W') != qb2:
                raise AssertionError('B2 replay mismatch')
            pickup_request(classroom2, 'P2', 'B2', 'QB2N', status=409,
                           error='pickup_conflict')
            pickup_request(branch, 'P2', 'B2', 'QB2X', status=409,
                           error='returned_to_classroom')
            pickup_request(classroom2, 'P2', 'A2', 'QA2C', status=409,
                           error='already_delivered')
            if pickup_request(branch, 'P2', 'A2', 'QA2') != qa2:
                raise AssertionError('A2 old replay changed')
            facts['b_classroom_r2'] = qb2
    return facts


def _case_prepick_old(root):
    """Equivalent drill: B takes R1 before switch; confirmation keeps B on [101]."""
    classroom_dir = root / 'classroom-prepick'
    branch_dir = root / 'branch-prepick'
    facts = {'policy': 'branch', 'batch_id': 'P3'}
    with station(classroom_dir) as classroom:
        _, r1, r2 = prepare_controlled_pair(classroom)
        created = staff_request(classroom, 'POST', '/handout-batches', {
            'batch_id': 'P3', 'release_id': 'R1',
            'students': ['A3', 'B3', 'C3'], 'delegated': ['A3', 'B3'],
            'policy': 'branch',
        })
        load = created['load']

    with station(branch_dir) as branch:
        staff_request(branch, 'POST', '/handout-batches/P3/load', {'load': load})
        qb_old = pickup_request(branch, 'P3', 'B3', 'QB3OLD')
        if qb_old != expected_execution('P3', 'B3', 'QB3OLD', 'branch', 'R1', [101], r1):
            raise AssertionError(f'B3 pre-switch old delivery mismatch: {qb_old!r}')

        with station(classroom_dir) as classroom2:
            replaced = staff_request(classroom2, 'POST', '/handout-batches/P3/replace',
                                      {'replace_id': 'RP3', 'release_id': 'R2'})
            switch = replaced['switch']
            qc3 = pickup_request(classroom2, 'P3', 'C3', 'QC3')
            if qc3['samples'] != [102] or qc3['site'] != 'classroom':
                raise AssertionError(f'C3 R2 mismatch: {qc3!r}')
            switched = staff_request(branch, 'POST', '/handout-batches/P3/switch',
                                     {'switch': switch})
            confirmation = switched['confirmation']
            kinds = {entry['student_id']: entry for entry in confirmation['entries']}
            if kinds['B3']['kind'] != 'receipt' or kinds['A3']['kind'] != 'site' \
                    or kinds['A3']['pickup_site'] != 'branch':
                raise AssertionError(f'prepick confirmation accounting wrong: {confirmation!r}')

            # A late first request after the switch is served under the new regime;
            # the old-version qualification for un-picked delegates is gone.
            qa_new = pickup_request(branch, 'P3', 'A3', 'QA3NEW')
            if qa_new != expected_execution('P3', 'A3', 'QA3NEW', 'branch', 'R2', [102], r2):
                raise AssertionError(f'A3 late request must yield R2: {qa_new!r}')
            pickup_request(branch, 'P3', 'B3', 'QB3LATE', status=409,
                           error='pickup_conflict')
            if pickup_request(branch, 'P3', 'B3', 'QB3OLD') != qb_old:
                raise AssertionError('B3 old first execution must remain [101]')

            done = staff_request(classroom2, 'POST', '/handout-batches/P3/confirm',
                                 {'confirmation': confirmation})
            if done['state'] != 'complete':
                raise AssertionError(f'P3 confirm failed: {done!r}')
            view = staff_request(classroom2, 'GET', '/handout-batches/P3')
            if view['confirmed'] != {'B3': r1, 'A3': 'branch'}:
                raise AssertionError(f'P3 confirmed map mismatch: {view["confirmed"]!r}')
            pickup_request(branch, 'P3', 'B3', 'QB3NEW2', status=409,
                          error='pickup_conflict')
            pickup_request(classroom2, 'P3', 'B3', 'QB3C', status=409,
                           error='already_delivered')
            pickup_request(classroom2, 'P3', 'A3', 'QA3C', status=409,
                           error='remaining_at_branch')
            if pickup_request(branch, 'P3', 'A3', 'QA3NEW') != qa_new:
                raise AssertionError('A3 R2 replay mismatch')
            facts['final_batch'] = view
            facts['b3_kept_old'] = qb_old
            facts['a3_new'] = qa_new
    return facts


def run_handout_scenario():
    os.environ['POINTWISE_HANDOUT_STAFF_KEY'] = STAFF_KEY
    with TemporaryDirectory() as directory:
        root = Path(directory)
        cases = [
            _case_branch_policy(root),
            _case_classroom_policy(root),
            _case_prepick_old(root),
        ]
    return {
        'case_id': 'v10.handout_station_replacement',
        'oracle': (
            'Controlled R1=[101]/R2=[102] are hidden from ordinary reads. Each batch fixes '
            'its roster and delegates a subset to one branch. The branch installs the load and '
            'delivers R1 to delegates even while the classroom is down; a lost success reply '
            'keeps the committed first execution and same-id replay returns it. Accepting the '
            'one same-lesson correction opens R2 immediately for non-delegated never-picked '
            'students; delegated classroom first-takes return 202 until confirmation. The '
            'branch switch snapshots established old first executions (kept as R1 receipts) and '
            'assigns every other delegate the published residual site: branch policy opens R2 '
            'at the branch immediately, classroom policy opens R2 at the classroom only after '
            'the confirmation is verified. Completion covers every delegate exactly once; '
            'each student gets exactly one delivery per batch and all replays are idempotent.'
        ),
        'staff_key_env': 'POINTWISE_HANDOUT_STAFF_KEY',
        'cases': cases,
        'ok': True,
    }


def run_demo():
    from tests.test_http_day import run_classroom_day
    with TemporaryDirectory() as directory:
        old_scenario = run_classroom_day(directory)
    print('POINTWISE_SCENARIO ' + json.dumps(old_scenario, ensure_ascii=False))
    handout_scenario = run_handout_scenario()
    print('POINTWISE_HANDOUT_SCENARIO ' + json.dumps(handout_scenario, ensure_ascii=False))
    print('HANDOUT_DEMO PASS branch_policy=ok classroom_policy=ok prepick_old=ok', flush=True)
    return 0


def main():
    parser = argparse.ArgumentParser(description="Classroom service and fixture")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("check")
    actions.add_parser("demo")
    start = actions.add_parser("start")
    start.add_argument("--data-dir", type=Path, required=True)
    start.add_argument("--host", choices=("127.0.0.1",), required=True)
    start.add_argument("--port", type=int, required=True)
    options = parser.parse_args()
    if options.action == "check":
        check_fixture()
        return
    if options.action == "demo":
        return run_demo()
    handler = ready_handler(make_handler(options.data_dir))
    with ThreadingHTTPServer((options.host, options.port), handler) as server:
        print(f"http://{options.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
