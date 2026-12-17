import json
import sys
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1]), *sys.path]):
    import audit_summary as audit
    import marker_stress
    import run_synthetic


A = [0, 0, 20, 20]
B = [50, 50, 80, 80]


def output(bounds, pairs, ms=10):
    return dict(predicted=bounds, matches=pairs, assigned=[None]*len(bounds),
                ms=ms, peak_extra_bytes=0, marker_ids=[])


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(expected=[dict(bounds=A), dict(bounds=B)], expected_codes=None,
                        original=output([A], [(0, 0)]), trial=output([B], [(1, 0)], 8))

    def test_equal_count_can_hide_duplicate_and_miss(self):
        self.row['trial'] = output([A, A], [(0, 0)])
        values, hits, _ = audit.score(self.row, 'trial')
        self.assertEqual(hits, {0})
        self.assertEqual((values['extra_duplicate'], values['missed'], values['exact']), (1, 1, 0))

    def test_swapping_objects_blocks_faster_trial(self):
        result = audit.summarize([self.row])
        self.assertEqual(result['changes']['gained'], 1)
        self.assertEqual(result['changes']['lost'], 1)
        self.assertIn('mixed', result['regressions'])

    def test_marker_errors_separate_from_geometry(self):
        self.row['expected'][0]['marker_id'] = 5
        self.row['expected_codes'] = [5, 7]
        self.row['trial'] = output([A, B], [(0, 0), (1, 1)])
        self.row['trial'].update(assigned=[7, None], marker_ids=[7, 7])
        v, _, wrong = audit.score(self.row, 'trial')
        self.assertEqual(wrong, {0})
        self.assertEqual((v['missing_codes'], v['extra_codes'], v['exact']), (1, 1, 0))

    def test_empty_negative_with_false_code(self):
        trial = output([], [])
        trial['marker_ids'] = [8]
        v, _, _ = audit.score(dict(expected=[], expected_codes=[], trial=trial), 'trial')
        self.assertEqual((v['extra_codes'], v['exact']), (1, 0))

    def test_unverified_match_rejected(self):
        self.row['trial']['matches'] = [(0, 0)]
        with self.assertRaises(ValueError):
            audit.score(self.row, 'trial')

    def test_marker_location_id_and_uniqueness(self):
        truth = [(5, 40, 40, 10), (6, 80, 80, 10)]
        found = [(5, 40, 40), (5, 40, 40), (5, 80, 80), (6, 60, 60)]
        self.assertEqual(marker_stress.score(truth, found), {0})

    def test_partial_or_modified_report_rejected(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            (path/'rows.jsonl').write_bytes(b'{}')
            for status, data in [('running', b'{}'), ('complete', b'changed')]:
                meta = dict(status=status, rows_sha256=sha256(data).hexdigest())
                (path/'manifest.json').write_text(json.dumps(meta))
                with self.assertRaisesRegex(ValueError, 'Partial or changed'):
                    audit.report(path)

    def test_verified_runner(self):
        self.assertTrue(callable(run_synthetic.load_runner().evaluate))
