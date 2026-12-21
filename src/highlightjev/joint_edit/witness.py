"""Decide whether omitting a ten-second cut would lose a consequential play."""

import json
import math

from .direct import question
from .eligibility import state

FACT = {
    "decisive": "The pictures show a score, decisive stop, major incident or outstanding play. This play matters.",
    "ordinary": "Routine action, stoppage, buildup or discussion. The key moment, if any, is elsewhere.",
    "unknown": "Cannot establish what happened in these ten seconds.",
}
EDIT = {
    "keep": "Protect this clip. Removing it would omit a major incident from the recap.",
    "release": "Release this slot. The recap can omit these ten seconds without losing a major incident.",
    "unknown": "Insufficient evidence for this edit.",
}


def questions():
    out = {}
    for r in (0, 1):
        out[f"incident{r}"] = question(
            "Identify the actual play in the ten seconds on screen. A replay showing the move itself counts. A later call may confirm it. Do not count a different play outside the cut.",
            FACT,
            bool(r),
        )
        out[f"decision{r}"] = question(
            "You have only three ten-second slots for a match recap. Make the editing decision for these pictures. Only protect a clip if it shows the play that would be missed. Ignore commentary about other plays.",
            EDIT,
            bool(r),
        )
    return out


def packet(sport, cut, lines, outer):
    if len(lines) != 15:
        raise ValueError("Expected 15 time bins")
    obs = state(sport, cut["frames"], cut["core"], lines[5:10])
    if outer:
        blocks = obs["messages"][0]["content"]
        for lo, hi, i, name in ((-10, 0, 0, "Before"), (10, 20, 10, "After")):
            timeline = [[lo + 2 * j, s] for j, s in enumerate(lines[i : i + 5])]
            comment = dict(
                type="text",
                text=f"{name} this clip, [{lo},{hi})s, off screen. Quoted commentary [relative start, words]: "
                + json.dumps(timeline, ensure_ascii=False),
            )
            if i == 0:
                blocks.insert(2, comment)
            else:
                blocks.append(comment)
    return obs


def resolve(answers):
    def check(name, positive, negative):
        pair = [answers[f"{name}{i}"] for i in range(2)]
        votes = {p["choice"] for p in pair}
        outcome = "keep" if votes == {positive} else "release" if votes == {negative} else "unknown"
        prob = math.fsum(p["probabilities"][positive] for p in pair) / 2
        if not 0 <= prob <= 1:
            raise ValueError("Invalid probability")
        return outcome, prob

    fact, _ = check("incident", "decisive", "ordinary")
    edit, p = check("decision", "keep", "release")
    return dict(agreed=edit if fact == edit else "unknown", edit=edit, fact=fact, probability=p)


def choose(ranks, evidence, rule):
    if set(ranks) != set(evidence) or sorted(ranks.values()) != list(range(1, 7)):
        raise ValueError("Six unique ranks required")
    order = sorted(ranks, key=ranks.get)
    if rule == "free":
        return sorted(order, key=lambda k: -evidence[k]["probability"])[:3]
    if rule not in {"agreed", "edit"}:
        raise ValueError("Unknown edit")
    release = next((k for k in order[:3][::-1] if evidence[k][rule] == "release"), None)
    keep = next((k for k in order[3:] if evidence[k][rule] == "keep"), None)
    if not release or not keep:
        return order[:3]
    return [keep if k == release else k for k in order[:3]]
