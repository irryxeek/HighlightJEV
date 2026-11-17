"""Keep the sport-conditioned treatment separate from the completed generic run."""

import json

import pytest

from highlightjev.contracts import DIMENSIONS
from highlightjev.tg_m2m4_pilot import COMMON, OLD_SUFFIX, RULES
from highlightjev.tg_svhighlights import questions, sport_conditioned_questions

SPORTS = ('american_football', 'baseball', 'ice_hockey', 'race', 'rugby', 'soccer', 'volleyball')


@pytest.mark.parametrize('sport', SPORTS)
def test_every_dimension_retains_control_task_and_exact_existing_value_rule(sport):
    row = {'key': f'svh_{sport}_1', 'dataset': 'svhighlights', 'sport': sport,
           'query_condition': f'Highlight of this {sport} video.'}
    old, revised = questions(row), sport_conditioned_questions(row)
    assert revised[0] == old[0]
    assert len(revised) == 6
    prefix = f'Within moments satisfying the user request {json.dumps(row["query_condition"])}, '
    for dim, before, after in zip(DIMENSIONS, old[1:], revised[1:], strict=True):
        assert {k: v for k, v in after.items() if k != 'query'} == {
            k: v for k, v in before.items() if k != 'query'}
        assert after['query'] == prefix + 'locate highlight moments where ' + RULES[dim] + '. ' + COMMON + OLD_SUFFIX
        assert after['query'].removeprefix(prefix) == before['query'].removeprefix('Within this video, ')


def test_task_scope_cannot_disagree_with_registered_sport():
    row = {'key': 'svh_soccer_1', 'dataset': 'svhighlights', 'sport': 'soccer',
           'query_condition': 'Highlight of this baseball video.'}
    with pytest.raises(ValueError, match='Unexpected SVHighlights task'):
        sport_conditioned_questions(row)


def test_labels_and_predictions_cannot_affect_prompt_generation():
    row = {'key': 'svh_baseball_1', 'dataset': 'svhighlights', 'sport': 'baseball',
           'query_condition': 'Highlight of this baseball video.'}
    changed = row | {'AP': 99, 'saliency_scores': [1, 0], 'predictions': [0.9, 0.1]}
    assert sport_conditioned_questions(row) == sport_conditioned_questions(changed)
