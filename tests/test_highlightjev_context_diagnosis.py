import numpy as np
import pytest

from highlightjev.context_diagnosis import five_second_mean, pair_partition


def diagnostic(x, weights, single=(0.8, 0.1), truth=(1, 0), official=None):
    x, weights = np.array(x), np.array(weights)
    return pair_partition(x, single, x.mean(axis=0), weights @ x, truth, weights, official)


def test_all_dimensions_wrong_cannot_be_fixed_by_nonnegative_weights():
    result = diagnostic([[0.1, 0.8]] * 5, [0.2] * 5)
    assert result["counts"]["strict_regression_all_five_reverse"] == 1
    assert result["counts"]["strict_regression_any_dimension_can_fix_pair"] == 0


def test_weighting_can_destroy_a_correct_mean_order_and_contributions_explain_it():
    result = diagnostic(
        [[0.9, 0.1], [0.1, 0.9], [0.7, 0.2], [0.7, 0.2], [0.7, 0.2]], [0.05, 0.8, 0.05, 0.05, 0.05]
    )
    assert result["counts"]["mean_correct_weighted_reversed"] == 1
    error = result["strict_regressions"][0]
    assert error["kind"] == "any_dimension_can_fix_pair"
    assert sum(error["weighted_margin_contributions"].values()) == pytest.approx(error["weighted_raw_margin"])
    assert sum(error["weight_change_margin_contributions"].values()) == pytest.approx(
        error["weighted_raw_margin"] - error["mean_raw_margin"]
    )


def test_official_quantization_tie_is_not_reported_as_strict_reversal():
    official = {"TG_single": [0.8, 0.1], "TG5_M2M4_mean": [0.5, 0.5], "TG5_context_weighted": [0.5, 0.5]}
    result = diagnostic([[0.1, 0.8]] * 5, [0.2] * 5, official=official)
    assert result["counts"]["single_correct_weighted_tied"] == 1
    assert result["counts"]["single_correct_weighted_reversed"] == 0


def test_empty_positive_annotation_has_no_pairs_or_invented_rate():
    result = diagnostic([[0.1, 0.8]] * 5, [0.2] * 5, truth=(0, 0))
    assert result["counts"]["positive_negative_pairs"] == 0
    assert result["counts"]["all_five_reverse_share_of_strict_regressions_pct"] is None


def test_five_second_mean_includes_short_final_cell():
    assert five_second_mean([1, 2, 3, 4, 5, 8, 10]).tolist() == [3, 9]


def test_rejects_nonconvex_weights():
    with pytest.raises(ValueError):
        diagnostic([[0.1, 0.8]] * 5, [-0.1, 0.3, 0.3, 0.3, 0.2])
