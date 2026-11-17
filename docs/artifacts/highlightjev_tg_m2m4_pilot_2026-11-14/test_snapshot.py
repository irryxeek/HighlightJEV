"""M2/M4 changes only TG query text, retaining baseline scope and native outputs."""

import copy
import json

import pytest
from test_highlightjev_tg_value_pilot import plan

from highlightjev.contracts import DIMENSIONS, digest
from highlightjev.tg_m2m4_pilot import (
    COMMON,
    OLD_SUFFIX,
    RULES,
    VERSION,
    check_plan,
    prompt_spec,
    value_questions,
    visual_prefix,
)
from highlightjev.tg_value_pilot import value_questions as original_questions


@pytest.mark.parametrize('dataset,query', [
    ('qv', 'A man says "hello" near a café.'), ('mrhisum', 'Highlight of this video.')])
def test_rule_transfer_retains_identity_request_and_native_grounding_contract(dataset, query):
    row = {'key': 'fixed_case', 'dataset': dataset, 'query': query}
    old, new = original_questions(row), value_questions(row)
    assert [{k: v for k, v in q.items() if k != 'query'} for q in new] == [
        {k: v for k, v in q.items() if k != 'query'} for q in old]
    for d, before, after in zip(DIMENSIONS, old, new, strict=True):
        assert before['query'] != after['query']
        assert after['query'].endswith(OLD_SUFFIX)
        assert COMMON in after['query'] and RULES[d] in after['query']
        assert after['task'] == 'grounding' and set(after) == {'id', 'task', 'query'}
        if dataset == 'qv':
            assert after['query'].startswith(f'Within moments satisfying the user request {json.dumps(query, ensure_ascii=False)}, ')
        else:
            assert after['query'].startswith('Within this video, ')
            assert query not in after['query']


def test_prefix_boundary_excludes_question_text_but_includes_all_video_frames():
    # 2 = video_pad, 3 = vision_end, 9 = decide. Text changes must not change the cache prefix.
    original = [10, 2, 2, 3, 11, 2, 2, 3, 50, 9]
    rewritten = original[:-2] + [60, 61, 62, 9]
    assert visual_prefix(original, 3, 2) == visual_prefix(rewritten, 3, 2) == original[:8]
    rewritten[4] = 12
    assert visual_prefix(original, 3, 2) != visual_prefix(rewritten, 3, 2)
    with pytest.raises(ValueError, match='prefix boundary'):
        visual_prefix([10, 11, 50, 9], 3, 2)


def test_changed_prompt_does_not_allow_budget_fusion_or_scope_expansion():
    spec = plan() | {'version': VERSION, 'value_descriptions': copy.deepcopy(RULES),
        'prompt_spec': prompt_spec(), 'prompt_sha256': digest(prompt_spec()),
        'reference_value_arm': 'TG5_original_max'}
    check_plan(spec)
    for k, v in [('retries', 1), ('max_attempts', 601), ('fusion', 'mean'),
                 ('execution_authorized', False), ('prompt_sha256', 'different')]:
        changed = copy.deepcopy(spec)
        changed[k] = v
        with pytest.raises(ValueError):
            check_plan(changed)
    spec['prompt_spec']['rules']['information'] = 'any talking'
    with pytest.raises(ValueError):
        check_plan(spec)
