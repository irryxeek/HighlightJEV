"""Unchanged detailed rubric, shared across D/F/FV; only memory blocks vary."""
from .legacy_prompts import render, check_time_binding
from .legacy_prompts import memory_prompt as original_memory_prompt
from .value_prompts import writer_prompt as original_value_prompt
from .value_prompts import selection_prompt as original_selection_prompt
from .value_prompts import RUBRIC
from util import digest


def memory_prompt(row, group):
    return (
        f"Record faithful local observations from these {len(row['groups'][group])} sampled instants. "
        'Use only these images and their printed source PTS; no audio, labels or hidden frames. '
        'Return compact JSON containing facts only, with zero to four concise facts. '
        'Do not generate value judgments or a whole-group synopsis. '
        'Each fact describes ONE visible action, state, reaction or directly observed change at ONE local moment. '
        'Cite 1..3 supplied frame_ids, earliest first; all source PTS must span at most 2.1 seconds. '
        'Do not fuse distant shots into an event or transfer an action between people or times. '
        'Record distinct observable action stages when present, without filling a quota or forcing a climax. '
        'Use plain visible descriptions; name equipment, contact, success, failure or intent only when established. '
        'If identity or completion is unclear, describe what is visible and retain the specific uncertainty. '
        'A title or standing person is not evidence of the action or its outcome. '
        'Consecutive samples do not prove what happened between them. '
        'Each fact has frame_ids, event_family (short reusable name), text (one sentence, about 14 words), '
        'visibility (clear or uncertain), missing_evidence (empty for clear, specific short gap for uncertain). '
        'A fact must describe a visible scene, never just say evidence is unavailable. '
        'No timestamps to estimate, new frame IDs, duplicated observations, scores or inferred motives. '
        'If the group has no describable evidence, an empty facts list is valid. '
        'Choose only the supplied frame IDs. No markdown or formatting outside compact JSON.')


def writer_prompt(row, group, facts):
    return original_value_prompt(row, group, 'detail', facts).replace(
        'these eight old sampled instants', f"these {len(row['groups'][group])} sampled instants", 1)


def selection_prompt(row, arm, views=None):
    if arm not in ('D', 'F', 'FV'):
        raise ValueError('Unexpected arm')
    memory = '' if arm == 'D' else views['F'] if arm == 'F' else views['FV']
    text = original_selection_prompt(row, {'FV': memory}).replace(
        'each local eight-frame group', 'each local sampling group', 1)
    old = 'Other provided frames or memory facts may supply context.'
    new = ('Other frames or facts may supply context. In FACT_MEMORY, clip_ids list where ALL cited PTS '
           'are local within the same 0.5-second tolerance; ctx means context only. '
           'fact_ids in a pick must cite only its local facts. Otherwise use the local image and empty fact_ids. '
           'Background facts cannot establish this clip\'s action.')
    if text.count(old) != 1:
        raise ValueError('Frozen evidence-role insertion changed')
    return text.replace(old, new, 1)


def arm_order(vid):
    arms = ('D', 'F', 'FV')
    offset = int(digest(vid), 16) % 3
    return arms[offset:] + arms[:offset]
