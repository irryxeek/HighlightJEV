"""Local original briefs on three TVSum videos. Never use official IDs for these examples."""

from statistics import mean

from highlightjev.joint_edit.direct import question

BRIEFS = {
    "ride": dict(
        source="EYqVtI9YWJA",
        goal="Extract all actual motorcycle trials stunts during the performance. "
        "Skip interviews, waiting, titles and repeated replays.",
        roles=[
            "The pictures show a rider actually performing a motorcycle stunt or obstacle maneuver "
            "on the bike, rather than describing or watching one."
        ],
        cap=None,
        length=3,
    ),
    "interview": dict(
        source="jcoYJXDG9sw",
        goal="Edit an interview about a rescued dachshund. Keep intact original statements by the "
        "guest or expert. Do not treat the host's question as an answer. Preserve qualifications.",
        roles=[
            "The guest explains the dog's original situation or how he came into her care.",
            "The guest or expert explains how the weight affects this dog or his movement.",
            "The guest or expert describes an actual step taken to help this dog, with limits if any.",
        ],
        cap=75,
        length=18,
    ),
    "ceremony": dict(
        source="RBCABdttQmI",
        goal="Make a stand-alone short documentary about the school's laurel chain tradition. "
        "Use original sound to carry the story in sequence.",
        roles=[
            "A newcomer learns what the ceremony is and who takes part.",
            "A concrete detail explains how the chain is made or the event is prepared.",
            "A scene or story demonstrates the link between graduates of different generations.",
            "A reflective closing statement explains what the experience will mean in years to come.",
        ],
        cap=120,
        minimum=90,
        length=25,
    ),
}


def candidates(words, duration, brief):
    """Make nonoverlapping candidates. Keep native word timings."""
    if duration <= 0:
        raise ValueError("Invalid duration")
    length = brief["length"]
    edges = [0.0]
    if brief["cap"] is None:
        while edges[-1] + length + 1 < duration:
            edges.append(edges[-1] + length)
    else:
        stops = []
        busy = 0.0
        for i, (a, b, w) in enumerate(words):
            if not 0 <= a <= b or (i > 0 and a < words[i - 1][0]):
                raise ValueError("Invalid word timestamps")
            busy = max(busy, b)
            if i + 1 == len(words):
                continue
            nxt = words[i + 1][0]
            if nxt >= busy:
                t = round((nxt + busy) / 2, 4)
                stops.append((t, w.strip().endswith((".", "!", "?")), nxt - busy))
        while duration - edges[-1] > length * 1.45:
            left = edges[-1]
            pool = [
                s for s in stops if 0.55 * length <= s[0] - left <= length * 1.45 and duration - s[0] >= 4
            ]
            if not pool:
                # A visual opening or coda can outlast all spoken material.
                # Partition only in silence. Never force a split through an ASR word.
                point = left + length
                if any(a < point < b for a, b, _ in words):
                    raise ValueError("No safe word boundary inside this candidate")
                edges.append(point)
                continue
            best = min(pool, key=lambda x: (not x[1], abs(x[0] - left - length), -x[2], x[0]))
            edges.append(best[0])
    edges.append(duration)
    return list(zip(edges[:-1], edges[1:], strict=True))


def tasks(brief):
    roles = {f"part{i}": role for i, role in enumerate(brief["roles"])}
    role_answers = {
        "yes": "Yes. The play or statement itself is in the edit and provides the requested evidence.",
        "no": "No. The requested content is missing, incidental, or only present outside the edit.",
        "unclear": "The pictures and words do not settle this.",
    }
    decisions = {
        k: ("Does the candidate itself provide this evidence? " + v, role_answers) for k, v in roles.items()
    }
    decisions["general"] = (
        "Would this candidate make an engaging highlight when viewed by itself?",
        {
            "yes": "Keep it for a short highlights compilation.",
            "no": "Omit it as routine, irrelevant or incomplete.",
            "unclear": "The evidence does not settle this.",
        },
    )
    if brief["cap"] is None:
        decisions["original"] = (
            "Is the maneuver actually occurring here?",
            {
                "yes": "Live action in progress.",
                "no": "No action, or an edited replay or reaction only.",
                "unclear": "Cannot tell.",
            },
        )
    return {f"{k}_{r}": question(q, opts, bool(r)) for r in (0, 1) for k, (q, opts) in decisions.items()}


def combine(answers):
    results = {}
    for k in answers:
        if not k.endswith("_0"):
            continue
        topic = k[:-2]
        rows = [answers[f"{topic}_{i}"] for i in [0, 1]]
        probs = {name: mean(r["probabilities"][name] for r in rows) for name in ("yes", "no", "unclear")}
        results[topic] = dict(
            choices=[r["choice"] for r in rows],
            p=probs,
            supported=probs["yes"] > max(probs["no"], probs["unclear"]),
        )
    return results


def union(intervals):
    merged = []
    for a, b in sorted(intervals):
        if b <= a:
            raise ValueError("Empty interval")
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return merged


def plan(rows, brief, generic=False):
    """Choose one monotone assignment under the given response and duration constraints."""
    if not rows:
        raise ValueError("Empty timeline")
    if brief["cap"] is None:
        keep = [
            j
            for j, r in enumerate(rows)
            if (
                r["verdict"]["general"]["supported"]
                if generic
                else r["verdict"]["part0"]["supported"] and r["verdict"]["original"]["supported"]
            )
        ]
        total = rows[-1]["end"]
        return dict(
            assignments=keep,
            cuts=union([(max(0, rows[j]["start"] - 1), min(total, rows[j]["end"] + 1)) for j in keep]),
        )
    # Keep the best additive score at each (end index, time used) state.
    dp = {(-1, 0): (0, 0.0, ())}
    for role in range(len(brief["roles"])):
        nxt = dict(dp)
        for (after, used), (count, reward, seq) in dp.items():
            for j in range(after + 1, len(rows)):
                rec = rows[j]
                ev = rec["verdict"]["general" if generic else f"part{role}"]
                if not ev["supported"]:
                    continue
                time = used + round((rec["end"] - rec["start"]) * 10000)
                if time > brief["cap"] * 10000:
                    continue
                val = (count + 1, reward + ev["p"]["yes"], seq + ((role, j),))
                if (j, time) not in nxt or val[:2] > nxt[(j, time)][:2]:
                    nxt[(j, time)] = val
        dp = nxt
    _, best = max(dp.items(), key=lambda p: (p[1][0], p[0][1] >= brief.get("minimum", 0) * 10000, p[1][1]))
    return dict(
        assignments=[list(pair) for pair in best[2]],
        cuts=union([(rows[j]["start"], rows[j]["end"]) for _, j in best[2]]),
    )
