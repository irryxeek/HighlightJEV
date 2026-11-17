"""Matched writers differ only in the rubric; both selectors use full criteria."""
import json
from pathlib import Path
from util import digest
from .legacy_prompts import VALUE_RUBRIC, render, check_time_binding
from .legacy_prompts import selection_prompt as old_selection_prompt

RUBRIC = json.loads(Path(__file__).with_name('value_rubric.json').read_text())
DETAILED_RUBRIC = '\nDETAILED GENERIC HIGHLIGHT CRITERIA:\n' + '\n'.join(
    d['id'] + ':\n' + '\n'.join(d['questions']) + '\n' + '\n'.join(
        k + ': ' + d[k] for k in ('support', 'counterevidence', 'unknown_if', 'do_not_infer'))
    for d in RUBRIC['dimensions']) + '\n'

ANSWER_RULES = """For each perspective answer the same three checks in a=[observation,contribution,relative]:
observation: is the relevant fact established? contribution: is there a concrete reason to watch it? relative: is it preferable to a cited other observed moment?
Use yes/no/unknown/na according to the schema. Observation unknown cannot establish contribution. A contribution=no needs visible counterevidence of no added value; it is not the default for missing frames. na means no useful bearing, not difficult visibility. Supported local value need not outrank another moment: relative=unknown is allowed and needs a missing comparison reason.
source cites clear LOCAL fact IDs for observation=yes. contrast must cite clear OTHER active facts when relative is yes/no. For contribution=no it may instead cite counterevidence of repetition or no added content; without contrasts, the negative must be justified by the local sources themselves. Other answer patterns have empty contrast. Never use the same fact or overlapping source frame IDs on both sides. Observed facts remain model observations, not ground truth; if images do not establish a supplied fact, retain unknown instead of rewriting it. Text-only context is not a new visual observation or proof of same-event identity.
Use only supplied IDs. A positive value is a hypothesis, not a score or compulsory selection. No dimension is mandatory; do not force positive answers or a winner.
"""


def writer_prompt(row, group, arm, facts):
    if arm not in ('brief', 'detail'):
        raise ValueError('Unknown value arm')
    gid = f'g{group:02d}'
    local = [f['id'] for f in facts['bank']['facts']
             if f['group_id'] == gid and f['id'] in facts['fact_ids']]
    return (
        'Write value evidence ONLY for these eight old sampled instants. Do not generate or rewrite facts. '
        'The task is generic highlight selection, with no object or mandatory-action constraint. '
        'No labels, audio, transcript, video title or unseen frames are available.\n'
        + VALUE_RUBRIC + (DETAILED_RUBRIC if arm == 'detail' else '') + ANSWER_RULES
        + '\nFROZEN FACT CONTEXT (the identical <=1024-token F-read in both arms):\n' + facts['F']
        + '\nLOCAL source IDs: ' + ','.join(local) + '. All other active clear fact IDs may be contrasts.\n'
        'Return compact JSON values with exactly five perspective entries. Each contains a (three answers), '
        'source (0..2 fact IDs), contrast (0..2 fact IDs), why (<=80 characters), missing (<=64 characters). '
        'For any unknown answer missing must name the missing evidence; otherwise missing is empty. '
        'why briefly explains the judgment, including no/na; at most about ten English words. '
        'No markdown, indentation, newlines outside strings, new facts or global scores.\n')


def selection_prompt(row, views):
    # Exact same selector for both arms. Only the generated V block differs.
    original = old_selection_prompt(row, 'FV', views)
    if original.count(VALUE_RUBRIC) != 1:
        raise ValueError('Historical rubric marker drift')
    return original.replace(VALUE_RUBRIC, VALUE_RUBRIC + DETAILED_RUBRIC +
        'Value memory records separate observed evidence, contribution and comparison. '
        'not_supported means a stated lack of added value, not absence of the event. '
        'supported with relative=unknown is not established superiority. '
        'Check its cited evidence against the supplied images; never count yes answers or average dimensions. '
        'The value writer saw only each local eight-frame group plus this factual context. '
        'Its contrasts are hypotheses about observed alternatives, not complete-video coverage.\n', 1)


def arm_order(vid):
    arms = ('brief', 'detail')
    return arms if int(digest(vid), 16) % 2 == 0 else arms[::-1]


def realize_rendered_prompt(definition, views):
    prefix = '\nSOURCE-BOUND MEMORY (model observations/hypotheses, not ground truth):\n'
    empty = prefix + views['F'] + '\n\n\n'
    original = definition['empty_rendered_prompt']
    if original.count(empty) != 1:
        raise ValueError('Empty rendered V insertion anchor changed')
    return original.replace(empty, prefix + views['FV'] + '\n', 1)
