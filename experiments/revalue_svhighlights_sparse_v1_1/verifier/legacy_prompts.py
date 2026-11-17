"""C/V differ only by the detailed criterion block; no stored V conclusions."""
import json
from pathlib import Path

RUBRIC = json.loads(Path(__file__).with_name('value_rubric.json').read_text())
DETAIL = '\nDETAILED VALUE CRITERIA:\n' + '\n'.join(
    d['id'] + ':\n' + '\n'.join(d['questions']) + '\n' + '\n'.join(
        k + ': ' + d[k] for k in ('support','counterevidence','unknown_if','do_not_infer'))
    for d in RUBRIC['dimensions']) + '\n'

COMMON = """Verify two fixed candidate clips for generic video highlights. The task has no object constraint or natural-language event query. Neither candidate is ground truth. Both deserve the same scrutiny.
Judge (1) what the supplied LOCAL images establish, (2) whether there is a concrete reason to watch each clip, and (3) relative priority between these two observed clips. Verify a supplied initial selection reason if present; it is a claim, not evidence. A false old reason does not preclude a different valid viewing contribution.
Look for a clear event, useful information or distinctive content rather than generic praise. Consider visible evidence of routine, repetition or lack of added contribution, but missing evidence is insufficient, not contradicted. Comparing unlike events may be legitimate on an explicit viewing criterion, or incomparable when no defensible criterion is available. No winner is required.
Facts are fallible old model observations. Each carries exact source PTS and whether its image sources are displayed here. text_only_context is not a new visual observation. Context images outside a clip can explain it but cannot prove its local action. Do not transfer an action between times or people. No audio, transcript, title metadata or hidden frames are available. Mouth movement does not establish speech content, still images do not prove an unseen completion, and unseen details are unknown.
Return compact JSON only. Each candidate has state (supported/contradicted/insufficient) for its observable event description, observation (a short visible fact, not a thought transcript), local frames, optional direct facts, contribution (supported/contradicted/insufficient), reason_check (supported/contradicted/insufficient or not_provided), why and missing. supported means visible support; contradicted requires positive counterevidence. If visibility is insufficient, retain it even when text sounds confident.
comparison.verdict is A/B/tie/insufficient/incomparable. A/B/tie requires local visual references on BOTH sides and neither event state may be insufficient. The preferred candidate must have contribution=supported. tie means adequate evidence with no defensible preference, not uncertainty. insufficient means an evidence gap; incomparable means the observed clips lack a defensible shared priority criterion. State the concrete difference, not a numeric score. Cite only supplied IDs; no duplicate IDs. Optional fact refs cannot replace visual support. A missing field must name the gap whenever any corresponding judgment is insufficient. Keep observations and reasons concise; do not fill all value dimensions or force positive judgments.
"""


def prompt(pair, arm):
    if arm not in ('C_verify','V_verify'):
        raise ValueError('Unknown arm')
    candidates = {s:{k:pair[s][k] for k in ('clip_id','interval','local_frame_ids',
        'context_frame_ids','direct_fact_ids','initial_reason')} for s in ('A','B')}
    return COMMON + (DETAIL if arm=='V_verify' else '') + '\nFIXED CANDIDATES:\n' + \
        json.dumps(candidates,ensure_ascii=False,separators=(',',':')) + \
        '\nFROZEN FACT VIEW (<=1024 tokens; same in both arms):\n' + pair['F']


def render(processor,row,positions,body):
    items=[{'type':'text','text':body}]
    for p in positions:
        f=row['frames'][p]
        items.extend([{'type':'text','text':f"Frame {f['id']} at {f['pts']:.6f} seconds:"},
                      {'type':'image','image':'provided_frame'}])
    return processor.tokenizer.apply_chat_template([{'role':'user','content':items}],
        tokenize=False,add_generation_prompt=True,enable_thinking=False)
