import json
from tempfile import TemporaryDirectory
import unittest
from urllib.parse import quote

from tests.http_support import serve
from tests.support import load_example, selection


def run_classroom_day(data_dir):
    recordings = load_example('recordings.json')
    day = load_example('day.json')
    lesson_id = day['lesson_id']
    listen_id = day['listen_id']
    release_id = day['release_id']
    lesson_path = f'/lessons/{quote(lesson_id, safe="")}'
    release_path = f'/releases/{quote(release_id, safe="")}'
    with serve(data_dir) as client:
        client.request('POST', '/lessons', {'lesson_id': lesson_id, 'name': day['name']})
        take_ids = {}
        for label, samples in recordings['takes'].items():
            take = client.request('POST', '/takes', {
                'lesson_id': lesson_id, 'source_id': label,
                'sample_rate': recordings['sample_rate'], 'samples': samples,
            })
            take_ids[label] = take['take_id']
        selections = [selection(take_ids[label], start, end) for label, start, end in day['excerpts']]
        long = client.request('POST', '/drafts', {'lesson_id': lesson_id, 'excerpts': selections})
        client.request('POST', '/listens', {'listen_id': listen_id, 'draft_id': long['draft_id']})
        deliveries = [client.request('POST', '/listens/block', {'listen_id': listen_id, 'ordinal': ordinal})
                      for ordinal in range(1, day['stop_after'] + 1)]
        stopped = client.request('POST', '/listens/stop', {'listen_id': listen_id})
        rejected = client.request('POST', '/releases', {'release_id': 'R-long', 'draft_id': long['draft_id']},
                                  status=409, error='insufficient_evidence')
        client.request('GET', '/releases/R-long', status=404, error='no_release')
        short = client.request('POST', '/drafts', {
            'lesson_id': lesson_id, 'excerpts': selections[:day['stop_after']],
        })
        issued = client.request('POST', '/releases', {'release_id': release_id, 'draft_id': short['draft_id']})
    with serve(data_dir) as client:
        recalled = client.request('GET', release_path)
        lesson = client.request('GET', lesson_path)
        replayed = client.request('POST', '/listens/block', {'listen_id': listen_id, 'ordinal': day['stop_after']})
    witness = issued['witnesses'][0]
    actual = {'samples': long['samples'], 'seam_offsets': [seam['offset'] for seam in long['seams']]}
    downstream_actual = {
        'delivered_samples': [receipt['block']['samples'] for receipt in deliveries],
        'stop_boundary': stopped['stop_at'],
        'missing_long_offsets': rejected['details']['missing_offsets'],
        'signed_samples': issued['samples'],
        'witness_count': len(issued['witnesses']),
        'witness_listen': witness['listen_id'],
        'witness_ordinals': [witness['left_ordinal'], witness['right_ordinal']],
        'witness_key': witness['key'],
        'witness_from_long_draft': witness['listened_draft_id'] == long['draft_id'],
        'recall_matches': recalled == issued,
        'right_replay_matches': replayed == deliveries[1],
        'listed_releases': [item['release_id'] for item in lesson['handouts']],
        'short_is_current': lesson['materials']['current_draft_id'] == short['draft_id'],
    }
    expected = {'samples': [101, 102, 20, 21, 40], 'seam_offsets': [2, 4]}
    downstream_expected = {
        'delivered_samples': [[101, 102], [20, 21]],
        'stop_boundary': 2,
        'missing_long_offsets': [4],
        'signed_samples': [101, 102, 20, 21],
        'witness_count': 1,
        'witness_listen': 'L-day',
        'witness_ordinals': [1, 2],
        'witness_key': {'left': [take_ids['C'], 1, 3], 'right': [take_ids['B'], 0, 2]},
        'witness_from_long_draft': True,
        'recall_matches': True,
        'right_replay_matches': True,
        'listed_releases': ['R-day'],
        'short_is_current': True,
    }
    assertions = unittest.TestCase()
    assertions.assertEqual(actual, expected)
    assertions.assertEqual(downstream_actual, downstream_expected)
    return {
        'case_id': 'v5.http_day',
        'input': {'recordings': recordings, 'work_order': day, 'assigned_take_ids': take_ids},
        'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream_actual,
        'code_paths': ['takes/excerpts.py', 'drafts/source_map.py', 'drafts/render.py',
                       'listening/delivery.py', 'listening/stop.py', 'listening/evidence.py',
                       'release/eligibility.py', 'release/issue.py', 'release/recall.py', 'lessons/http.py'],
        'oracle': 'Hand-slice C at indices 1 and 2, B at 0 and 1, and E at 0. Add chunk lengths 2 + 2 before E. Only blocks 1 and 2 are committed, so the seam at 2 has one witness and the seam at 4 has none.',
    }


class HttpDayTests(unittest.TestCase):
    def test_http_day(self):
        with TemporaryDirectory() as directory:
            run_classroom_day(directory)


def main():
    with TemporaryDirectory() as directory:
        scenario = run_classroom_day(directory)
    print('POINTWISE_SCENARIO ' + json.dumps(scenario, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
