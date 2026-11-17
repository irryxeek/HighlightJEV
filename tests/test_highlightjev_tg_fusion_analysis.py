import pytest

from highlightjev.contracts import DIMENSIONS
from highlightjev.tg_fusion_analysis import (
    mean_fusion,
    rank_ranges,
    verify_reference_metrics,
    winner_contributions,
)
from highlightjev.tg_pilot import project_curve


def test_mean_probability_not_logit_or_softmax():
    curves = {d: [v, 0.] for d, v in zip(DIMENSIONS, (1., .5, 0., 0., 0.), strict=True)}
    assert mean_fusion(curves) == [.3, 0.]


@pytest.mark.parametrize('bad', ['missing', 'length', 'nan', 'outside'])
def test_mean_rejects_incomplete_or_invalid_probabilities(bad):
    curves = {d: [.2, .8] for d in DIMENSIONS}
    if bad == 'missing':
        curves.pop(DIMENSIONS[0])
    elif bad == 'length':
        curves[DIMENSIONS[0]] = [.2]
    elif bad == 'nan':
        curves[DIMENSIONS[0]][0] = float('nan')
    else:
        curves[DIMENSIONS[0]][0] = 1.1
    with pytest.raises(ValueError):
        mean_fusion(curves)


def test_mean_commutes_with_unequal_temporal_support():
    curves = {d: [i / 10, .8 - i / 10] for i, d in enumerate(DIMENSIONS)}
    bounds = [[0., .75], [.75, 1.8]]
    value = project_curve(mean_fusion(curves), bounds, 2., 2.)[0]['score']
    expected = sum(project_curve(v, bounds, 2., 2.)[0]['score'] for v in curves.values()) / 5
    assert value == pytest.approx(expected)


def test_max_contributions_are_before_projection_and_ties_are_symmetric():
    curves = {d: [0., 0.] for d in DIMENSIONS}
    curves['outcome'] = [.8, 0.]
    curves['information'] = [.8, 0.]
    curves['affect'] = [0., .6]
    result = winner_contributions(curves, [[0., 1.], [1., 2.]], 2., 2.)
    assert result == {'outcome': [.2], 'information': [.2], 'affect': [.3], 'kinetic': [0.], 'sensory': [0.]}
    assert sum(v[0] for v in result.values()) == pytest.approx(.7)


def test_rank_ranges_do_not_invent_order_within_ties():
    assert rank_ranges([.2, .7, .7, .1]) == [[3, 3], [1, 2], [1, 2], [4, 4]]


def test_reference_mapping_uses_m2m4_max_instead_of_original_prompt_max():
    metrics = {'TG5_mean': {'mAP50': 61.}, 'TG5_max': {'mAP50': 62.}, 'QA5': {'mAP50': 67.}}
    old = {'TG5_M2M4_max': {'mAP50': 62.}, 'TG5_original_max': {'mAP50': 64.}, 'QA5': {'mAP50': 67.}}
    verify_reference_metrics(metrics, old, {'TG5_max': 'TG5_M2M4_max'})
    with pytest.raises(ValueError, match='TG5_max'):
        verify_reference_metrics(metrics, old, {'TG5_max': 'TG5_original_max'})
    with pytest.raises(ValueError, match='TG5_max'):
        verify_reference_metrics(metrics, old)


def test_default_mapping_still_checks_every_reference_metric():
    metrics = {'TG5_mean': {'mAP50': 1.}, 'TG5_max': {'mAP50': 2., 'F1': 3.}}
    verify_reference_metrics(metrics, metrics)
    with pytest.raises(ValueError):
        verify_reference_metrics(metrics, {'TG5_max': {'mAP50': 2.}})
