"""CPU counterfactuals preserve ties, native endpoints and frozen-budget F1."""

import numpy as np
import pytest

from highlightjev.summary_diagnosis import (
    f1,
    mask_from_picks,
    quantile_transfer,
    segment_scores,
    top_seconds_expected,
)


def test_distribution_transfer_preserves_order_without_breaking_source_ties():
    assert quantile_transfer([.1, .4, .4, .9], [4, 1, 3, 2]).tolist() == [1, 2.5, 2.5, 4]
    assert quantile_transfer([.2, .2], [1, 5]).tolist() == [3, 3]


def test_transfer_rejects_incomplete_or_nonfinite_vector():
    with pytest.raises(ValueError):
        quantile_transfer([1, 2], [1])
    with pytest.raises(ValueError):
        quantile_transfer([1, np.nan], [1, 2])


def test_native_renderer_keeps_N_minus_1_padding_instead_of_shifting_spans():
    assert mask_from_picks([1], [2, 3], 6).tolist() == [0, 0, 1, 1, 1, 0]
    with pytest.raises(ValueError):
        mask_from_picks([1], [2, 3], 4)


def test_endpoint_intervention_only_changes_the_segment_average():
    cps = np.array([[0, 2], [2, 3]])
    assert segment_scores([0, 4, 0, 2], cps).tolist() == pytest.approx([4 / 3, 1])
    assert segment_scores([0, 4, 0, 2], cps, False).tolist() == [2, 0]


def test_zero_cost_final_native_segment_is_preserved_without_nan_or_extra_second():
    cps = np.array([[0, 2], [2, 2]])
    assert segment_scores([.1, .2, .9], cps, False).tolist() == pytest.approx([.15, .9])
    assert mask_from_picks([0, 1], [2, 0], 3).tolist() == [1, 1, 0]


def test_top_seconds_ties_use_exact_fixed_budget_expected_F1():
    mask = top_seconds_expected([9, 5, 5, 1], 2)
    assert mask.tolist() == [1, .5, .5, 0]
    assert mask.sum() == 2
    expected = np.mean([f1([1, 1, 0, 0], [1, 1, 0, 0]), f1([1, 0, 1, 0], [1, 1, 0, 0])])
    assert f1(mask, [1, 1, 0, 0]) == pytest.approx(expected)
    assert f1(mask, [1, 1, 0, 0]) == pytest.approx(75)


def test_F1_matches_original_epsilon_convention_and_handles_empty_selection():
    mask, truth = np.array([1, 0, 1, 0]), np.array([1, 1, 1, 0])
    overlap = np.bitwise_and(mask, truth).sum()
    precision = overlap / np.sum(mask + 1e-8)
    recall = overlap / np.sum(truth + 1e-8)
    assert f1(mask, truth) == pytest.approx(200 * precision * recall / (precision + recall))
    assert f1([0, 0], [1, 0]) == 0
