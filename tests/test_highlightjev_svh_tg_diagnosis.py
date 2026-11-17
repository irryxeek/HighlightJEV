"""Keep offline temporal/fusion diagnostics distinct from new model predictions."""

import importlib.util
from pathlib import Path

import numpy as np

from highlightjev.contracts import DIMENSIONS
from highlightjev.tg_svhighlights import project_svh

source = Path(__file__).parents[1] / 'scripts/diagnose_highlightjev_svh_tg.py'
spec = importlib.util.spec_from_file_location('svh_tg_diagnosis', source)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_projection_preserves_original_ties_and_last_single_second():
    bounds, duration = [[0., 3.25], [3.25, 7.04]], 7.04
    overlap, parts = module.projection(bounds, duration, 4)
    values = [.3, .6]
    actual = module.export(values, parts).tolist()
    expected = [c['score'] for c in project_svh(values, bounds, duration, 4)]
    assert actual == expected
    assert overlap.sum(axis=1).tolist() == [2., 2., 2., 1.]


def test_rank_fusion_removes_monotonic_scales_without_creating_tie_breaks():
    curves = {d: [.1, .1, .8, .9] for d in DIMENSIONS}
    changed = {d: [x ** (i + 1) for x in curves[d]] for i, d in enumerate(DIMENSIONS)}
    assert module.rank_fusions(curves) == module.rank_fusions(changed)
    assert module.rank_fusions(curves)['rank_mean'][0] == module.rank_fusions(curves)['rank_mean'][1]


def test_positive_run_counts_respect_half_open_intervals_and_partial_tail():
    runs = module.positive_runs([0, 1, 0, 1], [0., 4., 6.5], duration=7)
    assert runs == [{'start': 2, 'end': 4, 'seconds': 2, 'sampled_frames': 0},
                    {'start': 6, 'end': 7, 'seconds': 1, 'sampled_frames': 1}]


def test_gt_density_reference_is_not_a_new_predictor():
    overlap, parts = module.projection([[0, 4], [4, 8]], 8, 4)
    labels = np.array([0, 1, 1, 1])
    diagnostic = overlap.T @ labels / overlap.sum(axis=0)
    assert diagnostic.tolist() == [.5, 1.]
    assert module.export(diagnostic, parts).tolist() == [.5, .5, 1., 1.]
