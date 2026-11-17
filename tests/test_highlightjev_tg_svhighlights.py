"""SVH transfer contracts: no GT-based selection, no QA calls, no fake fine resolution."""

import copy

import pytest

from highlightjev.contracts import DIMENSIONS
from highlightjev.tg_m2m4_pilot import value_questions
from highlightjev.tg_svhighlights import (
    cache_audit,
    coverage,
    official_metrics,
    project_svh,
    questions,
    select_ids,
)


def inventory():
    sports = ('american_football', 'baseball', 'ice_hockey', 'race', 'rugby', 'soccer', 'volleyball')
    rows = [{'vid': f'{s}_{i}', 'status': 'matched'} for s in sports for i in range(1, 9)]
    old = [f'{s}_{i}' for s in sports for i in (1, 2)]
    return rows, old


def test_selection_is_fixed_balanced_and_independent_of_order_scores():
    rows, old = inventory()
    selected = select_ids(rows, old)
    assert len(selected) == len(set(selected)) == 35
    assert set(old) < set(selected)
    changed = [r | {'AP': 1000 - i, 'saliency_scores': [i], 'duration': i} for i, r in enumerate(rows)]
    assert select_ids(changed[::-1], old[::-1]) == selected
    assert all(sum(v.rsplit('_', 1)[0] == sport for v in selected) == 5
               for sport in {r['vid'].rsplit('_', 1)[0] for r in rows})


def test_selection_does_not_replace_a_missing_paired_control():
    rows, old = inventory()
    rows[0]['status'] = 'count_mismatch'
    with pytest.raises(ValueError, match='two historical'):
        select_ids(rows, old)


def test_all_six_requests_are_grounding_with_unchanged_m2m4_wording():
    row = {'key': 'svh_soccer_1', 'dataset': 'svhighlights', 'sport': 'soccer',
           'query_condition': 'Highlight of this soccer video.'}
    qs = questions(row)
    assert len(qs) == len({q['id'] for q in qs}) == 6
    assert all(q['task'] == 'grounding' and 'options' not in q for q in qs)
    assert qs[0]['query'] == row['query_condition']
    assert qs[1:] == value_questions(row | {'dataset': 'mrhisum'})
    assert [q['id'].rsplit(':', 1)[1] for q in qs[1:]] == list(DIMENSIONS)


def test_fractional_container_tail_does_not_create_extra_annotation_clip():
    cells = project_svh([.2, .8], [[0, 3], [3, 6.04]], 6.04, 3)
    assert len(cells) == 3
    assert [r['score'] for r in cells] == pytest.approx([.2, .5, .8])
    assert cells[-1]['end'] == 6


def test_official_last_one_second_clip_is_retained():
    cells = project_svh([.2, .8], [[0, 3], [3, 7.04]], 7.04, 4)
    assert cells[-1]['start'] == 6 and cells[-1]['end'] == 7
    assert cells[-1]['score'] == pytest.approx(.8)


def test_coarse_native_probability_does_not_fabricate_subcell_ranking():
    cells = project_svh([.7, .3], [[0, 30], [30, 60]], 60, 30)
    assert [r['score'] for r in cells[:15]] == pytest.approx([.7] * 15)
    assert [r['score'] for r in cells[15:]] == pytest.approx([.3] * 15)


@pytest.mark.parametrize('values,bounds,duration,count', [
    ([.1, .2], [[0, 3], [3.1, 7.04]], 7.04, 4),
    ([.1], [[0, 4.0]], 7.04, 4),
    ([.1], [[0, 6.04]], 6.04, 4),
    ([float('nan')], [[0, 6.04]], 6.04, 3),
])
def test_no_padding_missing_cells_or_invalid_native_probabilities(values, bounds, duration, count):
    with pytest.raises(ValueError):
        project_svh(values, bounds, duration, count)


def test_frame_coverage_is_distinct_from_projected_score_coverage():
    record = {'decoded_pts': [0., 15., 30., 45.], 'score_bounds': [[0, 30], [30, 60]]}
    audit = coverage(record, {'duration': 60., 'n_clips': 30})
    assert audit['cells_with_direct_sampled_frame'] == 4
    assert audit['direct_frame_cell_fraction'] == 4 / 30
    assert audit['mean_native_cell_seconds'] == 30
    assert not audit['projection_creates_new_visual_evidence']


def test_cache_isolation_required_but_fresh_path_equivalence_not_assumed():
    first, fresh = [[.2, .7] for _ in range(6)], [[.1, .5] for _ in range(6)]
    stats = {'misses': 1, 'queries': 12, 'hits': 11}
    audit = cache_audit(first, first, fresh, stats)
    assert audit['cached_gate_passed']
    assert not audit['cross_path_equivalence_claimed']
    wrong = copy.deepcopy(first)
    wrong[4][0] += .01
    assert not cache_audit(first, wrong, fresh, stats)['cached_gate_passed']
    assert not cache_audit(first, first, fresh, stats | {'misses': 2})['cached_gate_passed']


def test_official_evaluator_cannot_silently_truncate_mismatched_labels():
    with pytest.raises(ValueError, match='exactly cover'):
        official_metrics(None, {'v': [.1, .2]}, {'v': [1]})
