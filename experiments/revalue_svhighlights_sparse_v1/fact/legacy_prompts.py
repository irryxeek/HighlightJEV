"""Common highlight task; memory content is the experimental intervention."""

from util import digest
from .anchors import render_choice_table


VALUE_RUBRIC = """The five optional viewing-value perspectives are:
outcome: a visible key result, completion, failure, turning point or state change;
information: a visible crucial step, answer or new information needed to understand the video;
emotion: a visible change or unusually strong reaction of the relevant person or group;
action: a visibly distinctive action, skill, completion or meaningful mistake;
sensory: a distinctive visible event or change with viewing value, not clothing color alone.
Do not add all five as mandatory conditions. Do not assume attempts succeed.
Speaking on screen does not establish speech content; no audio is supplied.
Clothing, number of people and appearance are not by themselves highlight-value tests.
Unobserved moments and unclear details are unknown, not evidence of absence.
Ground a viewing reason in the actual scene, not generic praise or invented causes.
"""


def content(row, positions, text):
    items = [{'type':'text', 'text':text}]
    for index in positions:
        frame = row['frames'][index]
        items.extend([{'type':'text','text':f"Frame {frame['id']} at {frame['pts']:.6f} seconds:"},
                      {'type':'image','image':'provided_frame'}])
    return items


def render(processor, row, positions, text):
    return processor.tokenizer.apply_chat_template(
        [{'role':'user','content':content(row,positions,text)}],
        tokenize=False, add_generation_prompt=True, enable_thinking=False)


def memory_prompt(row, group):
    ids = [row['frames'][i]['id'] for i in row['groups'][group]]
    return (
        'Record a small, source-bound memory of these eight sampled instants from a longer video. '
        'This is observation initialization, before the final highlight selection. '
        'Do not read or assume any reference labels, titles, transcript or hidden frames.\n'
        + VALUE_RUBRIC +
        '\nReturn one JSON object matching the supplied schema. '
        'facts: write at most two concise observable facts (schema allows up to three); '
        'each cites only the provided frame_ids and names a reusable short event_family. '
        'Use visibility=uncertain and missing_evidence for an unresolved observation. '
        'A fact must describe the scene, not say "evidence is unavailable". '
        'Multiple frames can suggest a sequence but do not prove a completed intervening action.\n'
        'values: give the five schema fields. For supported cite 0-based fact_indices from THIS '
        'response, all clear, plus a short concrete why_watch. For unknown name the missing evidence; '
        'not_applicable means the perspective has no useful bearing here, not that it is hard to see, '
        'and its fact_indices must be empty. Unknown needs a nonempty missing_evidence; '
        'uncertain facts also need a nonempty missing_evidence. '
        'Keep each fact within about 20 words and each viewing/missing reason within about 12 words. '
        'No requirement to find any positive value; legitimate uncertainty is welcome. '
        f'Provided IDs: {",".join(ids)}. The factual source is only these images.'
    )


def base_selection_prompt(row, arm='D', views=None):
    if arm not in ('D','F','FV'):
        raise ValueError('Unknown experimental arm')
    memory = '' if arm=='D' else (views['F'] if arm=='F' else views['FV'])
    text = (
        'Select the most worthwhile highlight moments of this video, considering the whole video '
        'and the evidence actually visible. The generic task imposes no object, clothing, person-count '
        'or mandatory-action constraint.\n' + VALUE_RUBRIC +
        f'\nVideo duration: {row["duration"]:.6f} seconds. '
        f'The complete 2-second grid has clip_ids 0 through {row["clip_count"]-1}. '
        'Clip i means [2*i,2*(i+1)) seconds; seconds are not clip IDs. '
        f'Initial REZE Top-5 clip_ids: {row["original_top5"]}; these are suggestions, not truth. '
        'You may choose a source-supported moment outside that list. '
        'The images are the same 64 whole-video samples plus old candidate views, deduplicated.\n'
        'Select only a choice_id from the following pre-bound table. Each choice explicitly names '
        'a clip and a provided local source frame. Copy the whole choice_id; do not calculate or '
        'output separate timestamps, frame IDs or clip IDs. The old 0.5-second boundary tolerance '
        'is already checked by the table. Other provided frames or memory facts may supply context. '
        'A valid source index does not prove your interpretation is true.\n'
        'CHOICE TABLE (generated before labels; no model scores or importance labels):\n'
        + render_choice_table(row['choice_map']) + '\n'
        'Return one COMPACT JSON object: picks is an ordered list of at most five items. '
        'Each item has choice_id, tier (integer 0..4, nondecreasing), fact_ids (at most two '
        'supplied memory IDs, or empty), and reason (one short English sentence, at most 12 words '
        'and 100 characters). Same tier means tied. Never choose the same clip twice. '
        'missing_evidence is empty or one complete short English sentence, at most 120 characters. '
        'No indentation, line breaks outside strings, markdown or repeated frame lists. '
        'Empty picks are allowed. Do not force differences, a winner or a full quota. '
        'Do not invent an unseen moment merely to fill five slots. '
        'No scalar scores, transcript, long reasoning or arbitrary timestamps.\n'
    )
    if memory:
        text += '\nSOURCE-BOUND MEMORY (model observations/hypotheses, not ground truth):\n' + memory + '\n'
    else:
        text += '\nNo text memory is supplied; use the provided images. fact_ids must be empty.\n'
    return text


def arm_order(vid):
    arms = ('D','F','FV')
    offset = int(digest(vid),16) % 3
    return tuple(a for a in arms[offset:]+arms[:offset] if a in ('F','FV'))


def check_time_binding(parsed, row, views=None, tolerance=0.5):
    """Mechanical source locality, not semantic verification of the scene."""
    frames = {f['id']:f for f in row['frames']}
    facts = {f['id']:f for f in views['bank']['facts']} if views else {}
    audit = []
    for group in parsed['groups']:
        ids = set(group['frame_ids'])
        for fact_id in group['fact_ids']:
            ids.update(facts[fact_id]['frame_ids'])
        for clip in group['clip_ids']:
            anchors = [fid for fid in sorted(ids) if 2*clip-tolerance <= frames[fid]['pts'] <= 2*(clip+1)+tolerance]
            if not anchors:
                raise ValueError(f'Clip {clip} has no cited local source within the frozen 0.5-second tolerance')
            audit.append(dict(clip_id=clip,local_source_frame_ids=anchors,tolerance_seconds=tolerance))
    return audit


RELATIVE_VALUE_RULE = """RELATIVE VIEWING-VALUE RULE:
An observed object, action, appearance or crowd is a fact, not by itself a reason for highlight priority.
Judge each candidate's contribution relative to other observed moments in this video's context: a grounded key change or result, new relevant information, a distinctive skilled action, or a visible reaction or sensory event that adds viewing value.
Use only the supplied facts and images to infer context; do not invent a theme, transcript or unseen comparison.
A supported memory field is an observed value hypothesis, not an importance score or a command to select its moment.
For priority, use a specific source-grounded difference rather than generic distinctiveness; no perspective is mandatory and there are no fixed dimension weights.
When the evidence supplies no meaningful distinction, allow a tie or abstain. Do not force five picks, a difference or a winner.
"""


def selection_prompt(row, arm='D', views=None):
    if arm not in ('D','F','FV'):
        raise ValueError('Unknown relative selection arm')
    original=base_selection_prompt(row,arm,views)
    marker='\nVideo duration:'
    if original.count(marker)!=1:
        raise ValueError('Common relative-policy insertion marker changed')
    return original.replace(marker,'\n'+RELATIVE_VALUE_RULE+marker,1)
