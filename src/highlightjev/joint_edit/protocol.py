"""One shared observation, one event question and one question per feasible playback cut."""

import hashlib
import math

# The anchor is the left edge of the detected two-second cell. Intervals are half-open.
OFFSETS = {"short": (-4, 2), "early": (-8, 2), "late": (-4, 6), "full": (-8, 6)}
VALUE = {
    "routine": "Routine play with little highlight value.",
    "useful": "A memorable play worth including.",
    "standout": "One of the most important plays of this match.",
    "unknown": "Insufficient evidence to assess the event.",
}
BOUNDARY = {
    "complete": "The decisive action and its outcome are clear.",
    "start": "The necessary start of the action is missing.",
    "outcome": "The necessary result of the action is missing.",
    "both": "Both the start and the outcome are missing.",
    "unrelated": "Only a reaction or unrelated footage is visible.",
    "unknown": "The sampled evidence is insufficient to decide.",
}
MANIFEST_SHA = "d83ad5e2bf5b31fe2bc13dd5a2a2e1d6f3636c47b6344595b4329692686561c4"


def cuts(t, duration):
    if not math.isfinite(t) or not math.isfinite(duration) or t < 0 or t + 2 > duration:
        raise ValueError("Invalid two-second anchor")
    return {k: (t + a, t + b) for k, (a, b) in OFFSETS.items() if t + a >= 0 and t + b <= duration}


def questions(vid, event, variants, frames):
    """Shuffle cut order independently of rank, scores, probabilities and annotations."""

    def key(name):
        return hashlib.sha256(f"joint-v1/{vid}/{event['id']}/{name}".encode()).digest()

    q = {
        "value": {
            "type": "choice",
            "criteria": VALUE,
            "instructions": "How valuable is the target play for a short match highlight compilation?",
        }
    }
    for name in sorted(variants, key=key):
        start, end = variants[name]
        indices = [i for i, f in enumerate(frames, 1) if start <= f["pts"] < end]
        if not indices:
            raise ValueError("No evidence for cut")
        q[name] = {
            "type": "choice",
            "instructions": (
                f"Consider ONLY frames {indices[0]} through {indices[-1]} inclusive. "
                "If only this clip were shown, would a viewer understand the target action and its outcome? "
                "Do not count evidence from outside this cut."
            ),
            "criteria": BOUNDARY,
        }
    return q


def validate(answers, variants):
    if set(answers) != {"value", *variants}:
        raise ValueError("Unexpected set of answers")
    for qid, item in answers.items():
        p = item["probabilities"]
        criteria = VALUE if qid == "value" else BOUNDARY
        if (
            set(p) != set(criteria)
            or not all(0 <= v <= 1 for v in p.values())
            or abs(sum(p.values()) - 1) > 1e-6
        ):
            raise ValueError("Malformed choice probabilities")
