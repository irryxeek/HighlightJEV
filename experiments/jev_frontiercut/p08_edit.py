"""P08-0001. Select an ordered story from a film using only in-cut evidence and its clock."""

import math
import re
from bisect import bisect_left, bisect_right

GOAL = (
    "Edit If I Had Wings To Fly into a self-contained 180–300 second summary with original sound "
    "that preserves who wants what, the conflict, decisions, consequences and the actual ending."
)

# The brief supplies the roles. No plot synopsis, shot numbers, reference or other metadata is used.
_PROMPTS = {
    "identity": (
        "Can a new viewer identify a central character and their situation or relationship here?",
        "The scene establishes who someone is or how the main characters are connected.",
        "It is incidental or leaves the people and situation unidentified.",
    ),
    "goal": (
        "Does a main character show or state a specific goal that motivates their actions?",
        "A concrete desire or purpose becomes clear here.",
        "Only incidental activity or a passing preference is shown.",
    ),
    "conflict": (
        "Is a concrete obstacle, disagreement or risk to that person's aim made clear?",
        "The scene shows what stands in the way or what is at stake.",
        "There is no clear obstacle or opposing interest here.",
    ),
    "choice": (
        "Does a central character actually decide or act in a way that changes the story?",
        "A consequential commitment, refusal or action happens in this excerpt.",
        "They only speculate, react in passing or continue routine activity.",
    ),
    "consequence": (
        "Does the excerpt show what changes for the characters because of an earlier choice?",
        "An outcome is apparent and can be linked to a prior action or decision.",
        "The outcome is only predicted or there is no clear consequence.",
    ),
    "ending": (
        "Is this a closing scene that shows how the main characters' story ends?",
        "It shows or states their eventual fate, final situation or unresolved outcome.",
        "It only ends a local scene, continues the story or shows credits.",
    ),
    "playable": (
        "Would the pictures and original sound inside this cut convey an intelligible story beat?",
        "A viewer could follow this moment with its own dialogue or visible action.",
        "Its meaning relies on missing words or action outside the cut.",
    ),
    "story": (
        "Does this cut contain story footage or narration rather than a credit roll or filler?",
        "It contains actual story material, including silent narrative action or a factual epilogue.",
        "It is credits, logos, blank frames or non-narrative filler.",
    ),
}


def questions():
    return {
        k: (
            prompt + " Judge only material inside the cut. Nearby words are for context only.",
            dict(yes=yes, no=no, unclear="The evidence in this excerpt is insufficient."),
        )
        for k, (prompt, yes, no) in _PROMPTS.items()
    }


def candidates(words, duration):
    """Partition the original timeline once. Prefer sentence ends and gaps; never bisect a word."""
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Invalid duration")
    # Some ASR batches overlap in time. Use the union of the occupied spans, keeping
    # end-of-sentence markers on the latest ending word in each group.
    busy = []
    for start, end, text in sorted(words, key=lambda w: (w[0], w[1])):
        if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end < start:
            raise ValueError("Invalid word span")
        if start >= duration or start == end:
            continue
        end = min(end, duration)
        final = bool(re.search(r"""[.?!。！？]["'’”)]*\s*$""", text))
        if busy and start < busy[-1][1]:
            if end >= busy[-1][1]:
                busy[-1][1:] = [end, final]
        else:
            busy.append([start, end, final])
    count = min(220, max(1, round(duration / 24)))
    stride = duration / count
    starts = [w[0] for w in busy]
    edges = [0.0]
    for i in range(1, count):
        anchor = i * stride
        lo, hi = anchor - 0.29 * stride, anchor + 0.29 * stride
        pool = []
        for j in range(max(0, bisect_left(starts, lo) - 1), bisect_right(starts, hi) + 1):
            left = busy[j - 1][1] if j else 0.0
            right = busy[j][0] if j < len(busy) else duration
            if left > hi or right < lo:
                continue
            final = bool(j and busy[j - 1][2])
            gap = right - left
            t = min(hi, max(lo, (left + right) / 2))
            if gap >= 3:
                # In long silences preserve visual coverage rather than walking to the midpoint.
                t = min(right - 0.5, max(left + 0.5, anchor))
                t = min(hi, max(lo, t))
            strength = 2.0 * final + min(gap, 1.5) - abs(t - anchor) / stride
            pool.append((strength, -abs(t - anchor), t))
        if pool:
            edges.append(max(pool)[2])
    edges.append(duration)
    return list(zip(edges[:-1], edges[1:], strict=True))


# Extra slots allow a further complication or response without asserting a specific plot.
_ARC = (
    ("identity",),
    ("goal",),
    ("conflict",),
    ("choice", "conflict"),
    ("choice",),
    ("consequence", "conflict"),
    ("goal", "conflict", "choice"),
    ("choice", "consequence"),
    ("choice",),
    ("consequence",),
    ("ending",),
)


def _evidence(row, name):
    p = row["scores"][name]
    if not all(math.isfinite(p[k]) and 0 <= p[k] <= 1 for k in ("yes", "no", "unclear")):
        raise ValueError("Invalid probability")
    return p["yes"] - max(p["no"], p["unclear"])


def _sequence(rows, arc):
    """Keep the best path by beat and conservative whole-second duration.

    At a fixed source position the only predecessor with a continuity advantage is
    the immediately preceding excerpt. Retain its paths separately. Integer ceiling
    per beat reserves time for output rounding. Check actual time again at the end.
    """
    timeline = rows[-1]["end"]
    best = [{} for _ in range(len(arc) + 1)]
    best[0][0] = (0.0, ())
    prev = [{} for _ in best]
    for i, row in enumerate(rows):
        nxt = [{} for _ in best]
        story = _evidence(row, "story")
        if story < 0 and row["scores"]["story"]["no"] >= row["scores"]["story"]["unclear"]:
            prev = nxt
            continue
        position = (row["start"] + row["end"]) / (2 * timeline)
        length = math.ceil(row["end"] - row["start"])
        contiguous = i > 0 and row["start"] == rows[i - 1]["end"]
        qual = 0.45 * _evidence(row, "playable") + 0.25 * story
        for j, roles in enumerate(arc):
            # Constrain the first and final beats to the film's opening and final acts.
            if (j == 0 and position > 0.30) or (j == len(arc) - 1 and position < 0.75):
                continue
            role = max(roles, key=lambda r: _evidence(row, r))
            value = _evidence(row, role) + qual - abs(position - j / (len(arc) - 1))
            for cost, (score, path) in best[j].items():
                if cost + length > 299:
                    continue
                if contiguous and cost in prev[j]:
                    local_score, local_path = prev[j][cost]
                    if local_score + 0.24 > score:
                        score, path = local_score + 0.24, local_path
                nxt[j + 1][cost + length] = (score + value, path + ((i, role),))
        for j, states in enumerate(nxt):
            for cost, node in states.items():
                if cost not in best[j] or node[0] > best[j][cost][0]:
                    best[j][cost] = node
        prev = nxt
    feasible = [
        (score, path)
        for score, path in best[-1].values()
        if sum(rows[i]["end"] - rows[i]["start"] for i, _ in path) >= 181
    ]
    return max(feasible, default=(None, ()))[1]


def pick(rows):
    if not rows:
        raise ValueError("No candidates")
    for i, row in enumerate(rows):
        if not (0 <= row["start"] < row["end"] < math.inf):
            raise ValueError("Invalid candidate")
        if i and rows[i - 1]["end"] > row["start"]:
            raise ValueError("Overlapping or out-of-order candidates")
    for missing in ((), (6,), (6, 7), (3, 6, 7), (3, 5, 6, 7), (3, 5, 6, 7, 8)):
        path = _sequence(rows, [roles for j, roles in enumerate(_ARC) if j not in missing])
        if path:
            break
    if not path:
        raise ValueError("No feasible 180-300 second story. Inspect coverage and source quality.")
    cuts = []
    beats = []
    for i, role in path:
        r = rows[i]
        a, b = r["start"], r["end"]
        if cuts and cuts[-1][1] == a:
            cuts[-1][1] = b
        else:
            cuts.append([a, b])
        beats.append(
            dict(
                index=i,
                start=a,
                end=b,
                role=role,
                margin=_evidence(r, role),
                supported=_evidence(r, role) > 0,
                spoken=r["asr"]["inside"],
            )
        )
    duration = sum(b - a for a, b in cuts)
    if not 180 <= duration <= 300:
        raise ValueError("Invalid final duration")
    return dict(
        cuts=cuts,
        duration=duration,
        beats=beats,
        external_synopsis=False,
        review_needed=[b["index"] for b in beats if not b["supported"]],
    )
