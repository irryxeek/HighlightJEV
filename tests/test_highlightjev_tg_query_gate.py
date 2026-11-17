"""Contracts for fixed query gating without model calls or fitted parameters."""

import copy

import numpy as np
import pytest

from highlightjev.contracts import DIMENSIONS
from highlightjev.tg_pilot import project_curve
from highlightjev.tg_query_gate import INPUT_FIELDS, NEW, assert_alignment, gate_native


def test_one_gate_preserves_fusion_and_zero_gate_suppresses_all_dimensions():
    curves = {d: [.1 * (i + 1), .1 * (i + 1)] for i, d in enumerate(DIMENSIONS)}
    got = gate_native([1., 0.], curves)
    assert got[NEW[0]] == [.5, 0.]
    assert got[NEW[1]] == [.3, 0.]


def test_gate_is_common_to_all_five_and_does_not_require_all_dimensions_high():
    curves = {d: [.9 if i == 0 else 0., .4] for i, d in enumerate(DIMENSIONS)}
    got = gate_native([.8, .25], curves)
    assert np.allclose(got[NEW[0]], [.72, .1], atol=1e-15)
    assert np.allclose(got[NEW[1]], [.144, .1], atol=1e-15)
    assert max(got[NEW[0]]) < 1.  # No per-video normalization.


def test_multiplication_precedes_projection_and_is_not_product_of_dense_means():
    curves = {d: [0., 1.] for d in DIMENSIONS}
    bounds = [[0., 1.], [1., 2.]]
    actual = project_curve(gate_native([1., 0.], curves)[NEW[0]], bounds, 2)[0]['score']
    assert actual == 0.
    assert project_curve([1., 0.], bounds, 2)[0]['score'] * project_curve([0., 1.], bounds, 2)[0]['score'] == .25


@pytest.mark.parametrize('query', [[], [.5], [.5, float('nan')], [-.1, .5], [1.1, .5]])
def test_invalid_or_partial_query_probabilities_stop(query):
    with pytest.raises(ValueError):
        gate_native(query, {d: [.4, .6] for d in DIMENSIONS})


def test_missing_dimension_cannot_be_silently_dropped():
    with pytest.raises(ValueError):
        gate_native([.5], {d: [.4] for d in DIMENSIONS[:-1]})


def fixture_inputs():
    row = {'key': 'qv_x', 'query': 'Original request'}
    single = {'key': row['key'], 'question': {'query': row['query'], 'task': 'grounding'},
        'times': [0., 1.], 'bounds': [[0., 1.], [1., 2.]]}
    five = {k: single[k] for k in ('key', 'times', 'bounds')}
    record = dict.fromkeys(INPUT_FIELDS, 'same') | {'score_times': single['times'], 'score_bounds': single['bounds']}
    return row, single, five, record, copy.deepcopy(record)


def test_alignment_accepts_identical_recorded_inputs():
    assert_alignment(*fixture_inputs())


@pytest.mark.parametrize('change', ['bounds', 'pixels', 'query'])
def test_alignment_rejects_different_grid_pixels_or_query(change):
    row, single, five, first, second = fixture_inputs()
    if change == 'bounds':
        five['bounds'] = [[0., .5], [.5, 2.]]
    elif change == 'pixels':
        second['raw_rgb_sha256'] = 'different'
    else:
        single['question']['query'] = 'Different request'
    with pytest.raises(ValueError):
        assert_alignment(row, single, five, first, second)
