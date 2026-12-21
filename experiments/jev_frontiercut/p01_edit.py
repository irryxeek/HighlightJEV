"""Judge actual live scoring at the rim on the complete source timeline."""

import math
from statistics import mean

GOAL = (
    "Extract every actual live made basket from near the rim once, preserving the pass, drive or rebound, "
    "the release and the result. Consecutive putbacks count only on the final make. Exclude long shots, "
    "free throws, misses, nullified plays and replays. Commentary may lag or discuss another possession."
)


def candidates(words, duration):
    if not math.isfinite(duration) or duration < 5:
        raise ValueError("Expected full game")
    edges = [float(v) for v in range(0, int(duration) - 1, 5)] + [float(duration)]
    return list(zip(edges[:-1], edges[1:], strict=True))


def questions():
    return dict(
        rim=(
            "Where does an actual shot start in these pictures? Look at the shooter and basket, not the ball landing near the hoop.",
            dict(
                yes="A layup, dunk, close shot under or near the hoop, or tip-in is attempted here.",
                no="No shot here or the shooter releases from distance.",
                unclear="The shot location cannot be identified.",
            ),
        ),
        made=(
            "What happens to the attempt seen in this excerpt? A delayed call can confirm the outcome.",
            dict(
                yes="A basket goes in and counts. The net, inbound play or commentary confirms a make.",
                no="No score is shown, it misses or the score is disallowed.",
                unclear="The outcome is not clear.",
            ),
        ),
        live=(
            "Is this an original live field-goal play?",
            dict(
                yes="Uninterrupted game action with a shot in open play.",
                no="Replay, free throw, break, reaction or other footage.",
                unclear="Cannot verify this as a live field goal.",
            ),
        ),
        edit=(
            "Should an editor include a live finish at the rim from these five seconds?",
            dict(
                yes="Keep this occurrence. It shows a counted live basket released near the hoop.",
                no="Omit. There is no qualifying finish in the pictures.",
                unclear="Insufficient evidence to keep or omit.",
            ),
        ),
    )


def keep(scores):
    def accepts(name):
        p = scores[name]
        return p["yes"] > max(p["no"], p["unclear"])

    return all(accepts(k) for k in ("rim", "made", "live", "edit"))


def pick(rows):
    """Overlapping patches are merged, never played twice. No top-K quota on events."""
    if not rows:
        raise ValueError("No observations")
    duration = rows[-1]["end"]
    shots = []
    cuts = []
    for i, row in enumerate(rows):
        if i and row["start"] != rows[i - 1]["end"]:
            raise ValueError("Missing timeline")
        if not keep(row["scores"]):
            continue
        a = max(0.0, row["start"] - 3)
        b = min(duration, row["end"] + 1.5)
        shots.append(dict(index=i, mean_yes=mean(v["yes"] for v in row["scores"].values())))
        if cuts and a <= cuts[-1][1]:
            cuts[-1][1] = max(cuts[-1][1], b)
        else:
            cuts.append([a, b])
    return dict(
        cuts=cuts,
        kept=shots,
        rule="four affirmative choices, include lead-in and outcome",
        seconds=sum(b - a for a, b in cuts),
    )
