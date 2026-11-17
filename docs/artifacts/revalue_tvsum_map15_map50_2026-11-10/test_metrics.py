import unittest
import numpy as np
from metrics import targets, checked_ap, video_metrics, independent_ap


class MetricsTests(unittest.TestCase):
    def test_floor_and_gt_only(self):
        y, info = targets(np.arange(19), 15)
        self.assertEqual(info['k'], 2)
        self.assertEqual(np.flatnonzero(y).tolist(), [17, 18])
        self.assertEqual(checked_ap(y, np.arange(19)), 100)
        self.assertLess(checked_ap(y, -np.arange(19)), 20)

    def test_gt_tie_rule_and_sensitivity(self):
        y, info = targets(np.ones(20), 15)
        self.assertEqual(np.flatnonzero(y).tolist(), [0, 1, 2])
        self.assertTrue(info['boundary_tie'])
        full, _ = targets(np.ones(20), 15, True)
        self.assertEqual(full.sum(), 20)

    def test_constant_and_prediction_ties(self):
        y = np.array([1, 0, 0, 1])
        self.assertEqual(checked_ap(y, np.ones(4)), 50)
        self.assertAlmostEqual(independent_ap(y, [1, 1, 0, 0]), .5)
        self.assertAlmostEqual(checked_ap(y, [1, 1, 0, 0]), 50)

    def test_consensus_and_annotators_distinct(self):
        anno = np.tile(np.linspace(1, 5, 20)[:, None], (1, 20))
        result = video_metrics(np.linspace(0, 1, 20), anno)
        self.assertEqual(result['primary']['mAP15'], 100)
        self.assertAlmostEqual(result['per_annotator']['mAP50'], 100)
        anno[:, :10] = anno[::-1, :10].copy()
        result = video_metrics(np.linspace(0, 1, 20), anno)
        self.assertNotEqual(result['primary']['mAP15'], result['per_annotator']['mAP15'])

    def test_invalid_input_rejected(self):
        for score, anno in [([.5]*20, np.ones((19,20))),
                            ([float('nan')]*20, np.ones((20,20))),
                            ([.5]*20, np.ones((20,20))*6)]:
            with self.assertRaises(ValueError): video_metrics(score, anno)
        with self.assertRaises(ValueError): targets([1,2],15)

    def test_ap_cross_check_on_random_ties(self):
        rng = np.random.default_rng(17)
        for _ in range(100):
            y = rng.integers(0,2,100); y[0] = 1
            checked_ap(y, rng.integers(0,5,100))


if __name__ == '__main__': unittest.main()
