from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

with patch.object(sys, 'path', [str(Path(__file__).resolve().parents[1]), *sys.path]):
    import history
    import compare_detector
    import compare_parcels


class HistoryTests(unittest.TestCase):
    def test_no_experiment_in_service_and_detector_matches_original(self):
        root = Path(__file__).resolve().parents[3]
        source = root / 'backend/app/vision/box_analysis.py'
        self.assertEqual(compare_detector.harness.normalized(source.read_bytes()), compare_detector.BASELINE)
        for path in (root/'backend/app').rglob('*.py'):
            self.assertNotIn('experimental_detector', path.read_text(encoding='utf8'))
            self.assertNotIn('parcel_probe', path.read_text(encoding='utf8'))

    def test_paired_counts_separate_extra_and_missed_with_equal_totals(self):
        rows = [
            dict(expected=2, runs=[[[0, 1], 2, 10], [[0], 2, 8]]),
            dict(expected=1, runs=[[[], 0, 20], [[0], 1, 6]]),
            dict(expected=0, runs=[[[], 0, 30], [[], 0, 9]]),
        ]
        original, trial = (compare_parcels.summarize(rows, i) for i in (0, 1))
        self.assertEqual(original['exact'], 2)
        self.assertEqual(trial['expected'], trial['predicted'])
        self.assertEqual(trial['matched'], 2)
        self.assertEqual(trial['extra'], 1)
        self.assertEqual(trial['missed'], 1)
        self.assertEqual(trial['lost_matches'], 1)
        self.assertEqual(trial['worse_images'], 1)
        self.assertEqual(trial['median_ms'], 8)
        self.assertIn('lost_matches', compare_detector.reject_reasons(original, trial))

    def test_speed_and_accuracy_are_both_required(self):
        base = dict(images=10, matched=8, exact=5, missed=2, extra=2, under=1,
                    over=1, lost_matches=0, median_ms=100, p95_ms=150)
        better = dict(base, matched=9, exact=6, missed=1, median_ms=90, p95_ms=130)
        self.assertEqual(compare_detector.reject_reasons(base, better), [])
        for key, value in [('matched',8), ('exact',5), ('images',9), ('lost_matches',1), ('worse_images',1),
                           ('median_ms',101), ('p95_ms',150), ('under',2), ('over',2),
                           ('missed',3), ('extra',3)]:
            with self.subTest(key=key):
                self.assertTrue(compare_detector.reject_reasons(base, {**better, key:value}))

    def test_controls_check_marker_assignment_even_with_perfect_boxes(self):
        truth = [dict(bounds=[0,0,10,10], marker_id=8), dict(bounds=[11,0,20,10], marker_id=9)]
        result = dict(boxes=[dict(bounds=q['bounds'], suggested_marker_id=mid)
                             for q, mid in zip(truth, [9,8])])
        markers = [dict(marker_id=8), dict(marker_id=8)]
        errors, hits = compare_detector.control_score(truth, markers, [8,9], result)
        self.assertEqual(hits, {0,1})
        self.assertEqual(errors, dict(missed=0, extra=0, wrong_type=2, missing_ids=1, extra_ids=1))

    def test_controls_empty_scene_rejects_false_box(self):
        result = dict(boxes=[{'bounds':[2,2,20,20]}])
        errors, hits = compare_detector.control_score([], [], [], result)
        self.assertFalse(hits)
        self.assertEqual(errors['extra'], 1)

    def test_interrupted_measurement_cannot_pass(self):
        from unittest.mock import Mock
        with patch.object(compare_detector.time, 'perf_counter', side_effect=[1, 61]):
            with self.assertRaises(TimeoutError):
                compare_detector.measure(Mock(), None, Mock())

    def test_excludes_incomplete_duplicate_conflicting_and_known_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            storage = Path(tmp)
            reviews = storage / 'a/data/reviews'
            captures = storage / 'a/captures'
            reviews.mkdir(parents=True)
            captures.mkdir()
            for i, (raw, x) in enumerate([(b'a', 1), (b'a', 1), (b'b', 1), (b'b', 2),
                                           (b'known', 1), (None, 1), (b'bad', 12), (b'draft', 1)]):
                if raw:
                    (captures / f'{i}.jpg').write_bytes(raw)
                doc = dict(image_url=f'/api/captures/{i}.jpg', width=10, height=10,
                           inventory_recorded=raw != b'draft',
                           human_review=dict(boxes=[dict(bounds=[0, 0, x, 3], reviewed=True)]))
                (reviews / f'{i}.json').write_text(json.dumps(doc), encoding='utf8')
            stats = Counter()
            rows = history.collect(storage, {sha256(b'known').digest()}, stats)
            self.assertEqual(list(rows), [sha256(b'a').digest()])
            self.assertEqual(stats, dict(duplicate_reviews=2, conflicting_images=1,
                                         known_dataset=1, missing_files=1, invalid_reviews=1))

    def test_equal_counts_are_not_sufficient_for_exact_matching(self):
        stats = Counter()
        history.score(stats, [(0, 0, 5, 5), (6, 6, 10, 10)], [{'bounds': [0, 0, 5, 5]}] * 2)
        self.assertEqual(stats['matches'], 1)
        self.assertEqual(stats['exact'], 0)
        self.assertEqual(stats['undercount'], 0)
