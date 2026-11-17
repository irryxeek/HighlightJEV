"""Diagnostic labels and selected counterexamples must not imply causal validation."""

import importlib.util
from pathlib import Path

import numpy as np

from highlightjev.contracts import DIMENSIONS

source = Path(__file__).parents[1] / 'scripts/diagnose_highlightjev_qv_max_mean.py'
spec = importlib.util.spec_from_file_location('qv_fusion_diagnosis', source)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_selection_retains_previous_failures_and_a_mean_regression():
    cases = {'qv_3359': {'hit1_change': 'both_not_VeryGood', 'delta_mAP': 1.},
        'qv_5071': {'hit1_change': 'mean_repairs', 'delta_mAP': 2.},
        'qv_best': {'hit1_change': 'mean_repairs', 'delta_mAP': 20.},
        'qv_worst': {'hit1_change': 'mean_harms', 'delta_mAP': -15.},
        'qv_bad': {'hit1_change': 'mean_harms', 'delta_mAP': -2.}}
    selected = module.select_examples(cases)
    assert [r['key'] for r in selected[:2]] == ['qv_3359', 'qv_5071']
    assert any(r['key'] == 'qv_worst' and 'counterexample' in r['selection'] for r in selected)
    assert any(r['key'] == 'qv_best' and 'posthoc' in r['selection'] for r in selected)


def test_profile_separates_value_scores_from_benchmark_and_query_scope():
    row = {'annotation_duration': 4}
    label = {'relevant_clip_ids': [0, 1], 'relevant_windows': [[0, 2]]}
    gt = np.array([[4, 2, 1], [3, 3, 3]])
    dense = {a: [.8, .9] for a in module.ARMS}
    dims = {d: [.2, .3] for d in DIMENSIONS}
    parts = {d: [.16, .18] for d in DIMENSIONS}
    ranks = {a: [[2, 2], [1, 1]] for a in module.ARMS}
    first = module.cell_profile(0, row, label, gt, dense, dims, parts, ranks)
    second = module.cell_profile(1, row, label, gt, dense, dims, parts, ranks)
    assert first['any_annotator_VeryGood'] and first['center_in_GT_moment']
    assert second['annotated_relevant_clip'] and not second['any_annotator_VeryGood']
    assert not second['center_in_GT_moment']
    assert second['dimensions_ge_05'] == 0
