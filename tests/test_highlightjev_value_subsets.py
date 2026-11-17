import importlib.util
from pathlib import Path

import pytest

from highlightjev.contracts import DIMENSIONS
from highlightjev.tg_fusion_analysis import mean_fusion
from highlightjev.tg_svh_context import weighted_curve

spec = importlib.util.spec_from_file_location(
    "value_subsets", Path(__file__).parents[1] / "scripts/diagnose_highlightjev_value_subsets.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def inputs():
    return {d: [0.03 * (i + 1), 0.8 - 0.05 * i] for i, d in enumerate(DIMENSIONS)}


def test_original_five_dimension_arithmetic_and_single_dimension_are_exact():
    x = inputs()
    w = dict(zip(DIMENSIONS, [0.1, 0.3, 0.15, 0.4, 0.05], strict=True))
    assert module.subset_curve(x, DIMENSIONS) == mean_fusion(x)
    assert module.subset_curve(x, DIMENSIONS, w) == weighted_curve(x, w)
    for d in DIMENSIONS:
        assert module.subset_curve(x, [d], w) == x[d]


def test_removed_probability_has_zero_influence_and_weights_are_renormalized():
    x = inputs()
    w = dict(zip(DIMENSIONS, [0.1, 0.3, 0.15, 0.4, 0.05], strict=True))
    before = module.subset_curve(x, ["outcome", "information"], w)
    assert before == pytest.approx(
        [0.25 * a + 0.75 * b for a, b in zip(x["outcome"], x["information"], strict=True)]
    )
    x["sensory"] = [1, 1]
    assert module.subset_curve(x, ["outcome", "information"], w) == before


def test_unknown_equal_fallback_stays_equal_and_never_reinterprets_unknown():
    x, keep = inputs(), DIMENSIONS[:3]
    assert module.subset_curve(x, keep, dict.fromkeys(DIMENSIONS, 0.2)) == module.subset_curve(x, keep)
    assert len(module.SUBSETS) == len(set(module.SUBSETS)) == 31


def test_holdout_source_label_changes_do_not_change_training_selection():
    rows = [{"key": k, "source_video": v} for k, v in [("a", "same"), ("b", "same"), ("c", "other")]]
    metrics = {k: {"x": {"AP": 10}, "y": {"AP": 20}} for k in ["a", "b", "c"]}
    selected, train, _ = module.select_without_source(metrics, rows, "AP", ["x", "y"], "same")
    assert selected == "y" and train == ["c"]
    for k in ("a", "b"):
        metrics[k]["x"]["AP"] = 100
        metrics[k]["y"]["AP"] = 0
    assert module.select_without_source(metrics, rows, "AP", ["x", "y"], "same")[0] == "y"


def test_invalid_subset_and_retained_zero_weight_are_rejected():
    for keep in ([], ["outcome", "outcome"], ["unknown"]):
        with pytest.raises(ValueError):
            module.subset_curve(inputs(), keep)
    with pytest.raises(ValueError, match="zero total"):
        module.subset_curve(
            inputs(), ["outcome"], dict(zip(DIMENSIONS, [0, 0.25, 0.25, 0.25, 0.25], strict=True))
        )
