"""Frozen contribution anchors. Models select options; they never generate reasons."""

import json

from .contracts import DIMENSIONS, digest

PROMPT_VERSION = "highlightjev_l123_choices_v1"
ANCHORS = {
    "outcome": (
        "No additional event progress or outcome contribution.",
        "Repeated preparation or background setup only.",
        "A recognizable local advance in the event.",
        "A key step that affects what happens next.",
        "An important outcome or a clear turning point.",
        "The outcome or turning point determining the main event's course.",
    ),
    "information": (
        "No new useful information; identity or branding alone adds no contribution.",
        "A small supporting detail.",
        "Useful new information, but not a key detail.",
        "An explanation or comparison necessary to understand the process.",
        "Information that substantially changes understanding of the event.",
        "The key answer to the main question or a revelation of its core change.",
    ),
    "affect": (
        "No additional emotional contribution to watching this event.",
        "A polite smile or routine reaction.",
        "A clear but ordinary reaction attributable to the event.",
        "A sustained, meaningful and clearly attributable reaction.",
        "An intense key reaction with clear event attribution.",
        "The reaction forming the emotional climax of the main event.",
    ),
    "kinetic": (
        "Ordinary movement or repetition without additional contribution.",
        "Routine execution or preparation.",
        "A distinctive technical part of an action.",
        "A key action or a clear difference in execution.",
        "Outstanding execution, difficulty or an action climax.",
        "The core action moment determining this event's highlight value.",
    ),
    "sensory": (
        "Ordinary clear imagery without additional visual contribution.",
        "A routine decorative visual change.",
        "A specific visual detail worth noticing.",
        "A striking presentation relevant to the event.",
        "An unusual visual change with substantial viewing contribution.",
        "The visual presentation itself is an irreplaceable core of the event.",
    ),
}
UNKNOWN = "U: Cannot judge this contribution from the sampled visual context or the required modality is absent."
COMMON = (
    "Use the full video's sampled visual context as background. Judge ONLY the target interval, "
    "not an exciting event elsewhere. Assess its contribution to keeping it as a highlight of this video. "
    "Equal scores are allowed. Presence, topic relevance and raw intensity alone do not imply high value. "
    "Do not infer unheard speech or audio. An important failure can contribute highly; an attempt is not success. "
    "Zero means no additional contribution, not that an object or action does not exist. "
)


def span(interval):
    return f"[{interval.start:.3f}, {interval.end:.3f}) seconds"


def score_question(interval, dimension, stage="L1", query=None):
    if dimension not in DIMENSIONS:
        raise ValueError("Unknown value dimension")
    condition = ""
    if query is not None:
        if not isinstance(query, str) or not query.strip() or "<|" in query:
            raise ValueError("Invalid user query")
        condition = (f"User request: {json.dumps(query, ensure_ascii=False)}. "
                     "Assess contribution ONLY to highlights relevant to this request. "
                     "Unrelated footage contributes level 0, even if it is exciting in general. "
                     "If relevance cannot be judged from the visual context, select U. "
                     "The request describes desired content; it is not evidence that this content is visible. ")
    return {"id": f"{stage}:{interval.id}:{dimension}", "task": "choice",
            "query": COMMON + condition + f"Target interval: {span(interval)}. "
                     f"How much does this interval contribute through {dimension}? Select one level.",
            "options": [f"{i}: {text}" for i, text in enumerate(ANCHORS[dimension])] + [UNKNOWN]}


def merge_question(a, b):
    return {"id": f"L2:merge:{a.id}:{b.id}", "task": "choice",
            "query": f"Using the same full video, consider A={span(a)} and B={span(b)}. "
                     "Are these parts of the same continuous event or process that can form one highlight? "
                     "Temporal proximity or the same subject alone is insufficient. Distinguish a replay "
                     "from a newly occurring action. Do not generate an explanation.",
            "options": ["Merge: parts of the same continuous event or process.",
                        "Do not merge: distinct events or an unsuitable combined interval.",
                        "U: Cannot determine from the available visual context."]}


def compare_question(a, b, dimension, direction):
    return {"id": f"L3:{a.id}:{b.id}:{direction}", "task": "choice",
            "query": f"Compare A={span(a)} with B={span(b)} in this video's context. "
                     f"Using {dimension} contribution as the common criterion, which interval is more worth "
                     "keeping as a highlight? Compare event contribution, not mere topic presence. "
                     "If a meaningful common standard does not apply, select incomparable. "
                     "If visual information is insufficient, select unknown. Do not force a winner.",
            "options": ["A is more worth keeping.", "B is more worth keeping.",
                        "Their contributions are comparable and effectively tied.",
                        "Incomparable: no meaningful shared comparison standard.",
                        "U: Cannot judge from the available visual context."]}


def prompt_digest():
    return digest({"version": PROMPT_VERSION, "anchors": ANCHORS, "common": COMMON, "unknown": UNKNOWN})
