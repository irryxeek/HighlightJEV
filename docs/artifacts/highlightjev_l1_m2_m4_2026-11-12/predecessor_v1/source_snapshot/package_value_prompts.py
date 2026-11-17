"""M2/M4 value definitions adapted to the existing fixed-window L1 contract.

The attachment classifies independently selectable events, not ordinal grades.
This treatment appends definitions/exclusions; the original 0..5/U anchors,
question, temporal scope, query condition and probability head stay unchanged.
"""

from .contracts import DIMENSIONS, digest

VERSION = "m2_m4_value_guidance_v1"
AXIS_MAPPING = {"outcome": "outcome", "information": "informational", "affect": "affective",
                "kinetic": "kinetic", "sensory": "sensory"}
ADDITIONAL_COMMON = (
    "Additional viewing-value definition: apply a removal test. Ask what non-trivial viewing benefit "
    "would be lost if this target interval were omitted from its event. Value is not mere topic "
    "relevance, scene presence or raw intensity. Judge the target's contribution to an independently "
    "watchable episode; this fixed short window need not contain the entire episode. Context may "
    "clarify its role but cannot supply an action or result absent from the target. "
    "Do not dismiss content solely because it is routine, conversational, quiet, low-motion, "
    "a vlog, or lacks narration. An embedded or quoted performance or demonstration can have its "
    "own viewing value. Do not infer activity between sampled frames: insufficient observation "
    "is unknown, not a negative observation. No audio, ASR, or separate OCR cues have been supplied; "
    "use only what is verifiable from the sampled visual context, including actually readable text. "
    "If judging this value requires an unavailable modality, use U. "
)
AXIS_GUIDANCE = {
    "outcome": (
        "An outcome value is a consequential result, reveal or state change. Check the visible "
        "change and result confirmation; a preview, promise, introduction or preparation is not "
        "a completed result. An unsuccessful outcome may still be consequential."
    ),
    "information": (
        "Informational value supplies reusable knowledge, a concrete explanation, demonstration, "
        "instruction, conclusion, decision-relevant fact or substantive testimony. Merely naming "
        "a place, schedule, itinerary, activity start, routine status or brand is insufficient. "
        "Talking without observable information gain is not automatically informational value. "
        "Do not infer spoken testimony or explanations from visible talking alone."
    ),
    "affect": (
        "Affective value requires a clearly triggered and observable emotional response. Establish "
        "the connection between the event or stimulus and the reaction. A routine social expression, "
        "smile, or the presence of a reacting person alone does not establish a distinct viewing benefit."
    ),
    "kinetic": (
        "Kinetic value comes from a skilled, difficult, risky, fast, physically impactful or meaningfully "
        "completed action. Motion without challenge, generic walking, routine preparation or a "
        "functional transition is not automatically valuable. A dance or demonstration embedded "
        "in another scene may independently supply this value. Sparse frames cannot safely rule "
        "out a brief action between them; insufficient observation calls for U rather than level 0."
    ),
    "sensory": (
        "Sensory value is a sustained, self-contained, distinctive audiovisual or aesthetic experience. "
        "A presentation of scenery, architecture, food, craft, artwork, performance or atmosphere can "
        "qualify without speech or a plot result. A brief clear view, attractive scenery without a "
        "sustained experience, generic walking or a functional transition alone is insufficient. "
        "In this visual-only run, do not infer natural sound, music or an audible atmosphere."
    ),
}


def apply_guidance(question, dimension):
    if dimension not in DIMENSIONS:
        raise ValueError("Unknown value dimension")
    if set(question) != {"id", "task", "query", "options"} or question["task"] != "choice":
        raise ValueError("Expected the unchanged L1 choice contract")
    if len(question["options"]) != 7 or not question["options"][-1].startswith("U:"):
        raise ValueError("Do not change the seven-option ordinal/unknown output")
    return question | {"query": question["query"] + " " + ADDITIONAL_COMMON + AXIS_GUIDANCE[dimension]}


def specification():
    body = {"version": VERSION, "axis_mapping": AXIS_MAPPING, "common": ADDITIONAL_COMMON,
            "axis_guidance": AXIS_GUIDANCE,
            "adaptation": "M2/M4 definitions and eligibility only; ordinal anchors are unchanged local L1 design",
            "not_implemented": ["M2 variable-length segmentation", "top-two value truncation", "M3 query generation",
                                "M4 evidence generation/correction calls", "M5 boundary selection", "M6 compilation",
                                "audio/ASR/OCR tools"]}
    return body | {"sha256": digest(body)}
