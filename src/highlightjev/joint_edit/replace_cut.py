"""Evaluate one actual ten-second playback. Execute at most one unambiguous substitution."""

from .direct import question

PROMPTS = {
    "general": "Would you keep this ten-second clip for its excitement in a short sports highlights reel?",
    "whole": "Can this ten-second clip stand on its own in a highlights reel, showing both the decisive play and its direct outcome? A reaction alone is not enough.",
    "action": "Is the decisive action itself visible in these ten seconds? A celebration, an audience shot, setup or dead time alone does not show the action.",
    "outcome": "Do these ten seconds visibly show what directly happened as a result of the play? Do not guess from cheering or a reaction shot alone.",
}
METHODS = ("general", "whole", "both")


def questions(reverse=False):
    opts = {"yes": "Yes, clearly.", "no": "No, clearly not.", "unknown": "Cannot tell from these pictures."}
    return {
        name: question(PROMPTS[name.split("_")[0]], opts, reverse)
        for name in ("general", "general_check", "whole", "whole_check", "action", "outcome")
    }


def verdict(answers, method):
    if method not in METHODS:
        raise ValueError("Unknown rule")
    if method != "both":
        a, b = answers[method]["choice"], answers[method + "_check"]["choice"]
        return a if a == b else "unknown"
    votes = {answers[k]["choice"] for k in ("action", "outcome")}
    if "no" in votes:
        return "no"
    return "yes" if votes == {"yes"} else "unknown"


def stable(forward, reverse, method):
    a, b = verdict(forward, method), verdict(reverse, method)
    if a != b:
        return "unknown"
    if method == "both" and a == "no":
        shared = any(forward[k]["choice"] == reverse[k]["choice"] == "no" for k in ("action", "outcome"))
        if not shared:
            return "unknown"
    return a


def decide(states):
    if len(states) != 6 or not set(states) <= {"yes", "no", "unknown"}:
        raise ValueError("Expected six validated states")
    index = list(range(3))
    reject = next((i for i in reversed(index) if states[i] == "no"), None)
    accept = next((i for i in range(3, 6) if states[i] == "yes"), None)
    if reject is not None and accept is not None:
        index[reject] = accept
    return index
