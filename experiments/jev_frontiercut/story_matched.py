"""Only raw responses and unlabelled source windows enter the matched-duration comparison."""

import argparse
import math
from pathlib import Path
from statistics import fmean

from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local, p05_edit, p08_edit, pilot, story_null, story_position, story_recheck
from . import story_choice as choice
from . import story_matched_dp as dp
from .local_p01_arms import check_time

ROOT = choice.DEST.parent / "story_matched"
PROTOCOL = Path(__file__).with_name("story_matched_1221.md")
CODES = ("P05", "P08")
ARMS = ("shape", "salience", "direct", "manual", "auto", "flat", "wrong", "manual_twice", "auto_twice")
BUDGET = {"P05": 330, "P08": 240}


def ranks(xs):
    if len(xs) < 2 or not all(math.isfinite(x) for x in xs):
        raise ValueError("Bad rank input")
    order = sorted(range(len(xs)), key=xs.__getitem__)
    dest = [0.0] * len(xs)
    first = 0
    while first < len(order):
        end = first + 1
        while end < len(order) and xs[order[end]] == xs[order[first]]:
            end += 1
        for i in order[first:end]:
            dest[i] = (first + end - 1) / (2 * (len(order) - 1))
        first = end
    return dest


def slots(code):
    if code == "P05":
        return [(t,) for t in p05_edit.TOPICS for _ in range(2)]
    if code == "P08":
        return list(p08_edit._ARC)
    raise ValueError(code)


def signals(code, rows):
    fields = story_null.ROLE_ORDER[code]
    return {f: [choice.value(code, r["scores"][f]) for r in rows] for f in fields}


def role_curves(code, task_scores):
    names = story_null.ROLE_ORDER[code]
    lengths = {len(x) for x in task_scores.values()}
    if set(task_scores) != set(names) or len(lengths) != 1:
        raise ValueError("Incomplete role channels")
    return [
        ranks([max(row) for row in zip(*(task_scores[name] for name in group), strict=True)])
        for group in slots(code)
    ]


def curves(code, answers, generic, direct):
    count = len(generic)
    if len(direct) != count or len(answers["manual"]["old"]) != count:
        raise ValueError("Candidate lengths differ")
    channels = {"shape": [[0.0] * count] * len(slots(code))}
    for name, x in [("salience", generic), ("direct", direct)]:
        channels[name] = [ranks(x)] * len(slots(code))
    for version, bank in answers.items():
        old = bank["old"]
        scores = signals(code, old)
        channels[version] = role_curves(code, scores)
        together = story_recheck.recheck(old, bank["reversed"], set(range(count)))
        channels[version + "_twice"] = role_curves(code, signals(code, together))
        if version == "manual":
            channels["flat"] = [ranks([fmean(vals) for vals in zip(*scores.values(), strict=True)])] * len(
                slots(code)
            )
            fields = list(scores)
            shifted = dict(zip(fields, [scores[f] for f in fields[1:] + fields[:1]], strict=True))
            channels["wrong"] = role_curves(code, shifted)
    if set(channels) != set(ARMS):
        raise ValueError("Incomplete methods")
    return channels


def inputs(code):
    check_time()
    cache = Cache(False)
    _, src, obs, _ = choice.load(code, cache)
    generic = choice.salience(code, obs, cache)
    root = choice.DEST / code
    meta = read(root / "inputs.json")
    prev = read(root / "direct.json")
    raw = (src.parent.parent.parent / "instruction.md").read_text().strip()
    tasks = pilot.tasks(choice.SINGLE)
    if (
        meta["raw"] != raw
        or meta["observations"] != digest(obs)
        or meta["question"] != tasks
        or meta["salience"] != digest(generic)
        or prev["inputs"] != digest(meta)
        or read(root / "plans.json")["direct"] != digest(prev["rows"])
        or meta["model"] != cache.model
    ):
        raise ValueError("Single question baseline changed")
    direct = []
    for i, (o, r) in enumerate(zip(obs, prev["rows"], strict=True)):
        state = local.state({"goal": raw}, o["asr"], o["frames"])
        ans, stamp = api.call(cache, state, o["frames"], tasks)
        if (
            r["index"] != i
            or stamp["key"] != r["key"]
            or pilot.combine(ans, choice.SINGLE)["keep"] != r["probabilities"]
        ):
            raise ValueError("Single question drift")
        direct.append(choice.value(code, r["probabilities"]))
    ansdir = story_position.ROOT / code
    c = read(ansdir / "inputs.json")
    catalog = read(ansdir / "plans.json")
    if c["observations"] != digest(obs) or catalog["inputs"] != digest(c):
        raise ValueError("Position archive drift")
    answers = {}
    for kind, orig in choice.ORIGINS.items():
        cfg = read(orig / code / "inputs.json")
        rows = read(orig / code / "scores.json")["rows"]
        answers[kind] = {}
        for order in ["old", "reversed"]:
            k = kind + "_" + order
            check = story_position.one(cache, obs, rows, cfg, order)
            old = read(ansdir / (k + ".json"))
            if old != {"seal": digest(c), **check} or digest(check) != catalog["plans"][k]["answers"]:
                raise ValueError("Stale response")
            answers[kind][order] = check["rows"]
    if cache.added:
        raise ValueError("This is a replay")
    return (
        obs,
        curves(code, answers, generic, direct),
        dict(
            source=file_digest(src),
            observations=digest(obs),
            answers=digest(answers),
            raw_scores=digest([generic, direct]),
            raw_brief=digest(raw),
        ),
    )


def spans(rows):
    pool = []
    for i, first in enumerate(rows):
        for j in range(i, min(len(rows), i + 7)):
            last = rows[j]
            text = last["asr"]["inside"].strip()
            dur = last["end"] - first["start"]
            if not text or "?" in text or dur > 85 or (j > i and last["start"] - rows[j - 1]["end"] > 2.5):
                break
            if dur >= 20 and p05_edit.END.search(text) and not text.endswith("..."):
                pool.append([i, j])
    return pool


def choose(code, obs, matrix):
    check_time()
    if not obs or len(matrix) != len(slots(code)) or any(len(row) != len(obs) for row in matrix):
        raise ValueError("Misaligned channels")
    if any(not 0 <= o["start"] < o["end"] or i and o["start"] < obs[i - 1]["end"] for i, o in enumerate(obs)):
        raise ValueError("Bad timeline")
    if code == "P05":
        pool = spans(obs)
        intervals = [[obs[i]["start"], obs[j]["end"]] for i, j in pool]
        adjustment = [
            -0.25 * obs[i]["asr"]["inside"].strip()[0].islower() - 0.005 * abs((b - a) - 53)
            for (i, j), (a, b) in zip(pool, intervals, strict=True)
        ]
        values = [
            [fmean(line[i : j + 1]) + z for (i, j), z in zip(pool, adjustment, strict=True)]
            for line in matrix
        ]
        selected = dp.select(
            intervals, values, 100 * (BUDGET[code] - 3 * p05_edit.CARD_SECONDS), min_gap=0.30, tolerance=40
        )
        indices = [pool[i] for i in selected["path"]]
        cuts = [intervals[i] for i in selected["path"]]
        chapters = [
            dict(
                id=t,
                title=p05_edit.TOPICS[t][0],
                cuts=cuts[j * 2 : j * 2 + 2],
                rows=indices[j * 2 : j * 2 + 2],
            )
            for j, t in enumerate(p05_edit.TOPICS)
        ]
        secs = round(math.fsum(b - a for a, b in cuts) + 3 * p05_edit.CARD_SECONDS, 5)
        plan = dict(chapters=chapters, cuts=cuts, seconds=secs, card_seconds=p05_edit.CARD_SECONDS)
    elif code == "P08":
        intervals = [[o["start"], o["end"]] for o in obs]
        positions = [(a + b) / (2 * obs[-1]["end"]) for a, b in intervals]
        values = [
            [
                score - abs(pos - j / (len(matrix) - 1))
                if not ((j == 0 and pos > 0.30) or (j == len(matrix) - 1 and pos < 0.75))
                else -math.inf
                for pos, score in zip(positions, line, strict=True)
            ]
            for j, line in enumerate(matrix)
        ]
        selected = dp.select(intervals, values, 100 * BUDGET[code], blocks=5, tolerance=40)
        cuts = []
        indices = []
        beats = []
        for j, i in enumerate(selected["path"]):
            a, b = intervals[i]
            if cuts and a == cuts[-1][1]:
                cuts[-1][1] = b
                indices[-1][1] = i
            else:
                cuts.append([a, b])
                indices.append([i, i])
            beats.append(dict(index=i, start=a, end=b, roles=list(slots(code)[j]), utility=values[j][i]))
        secs = math.fsum(b - a for a, b in cuts)
        plan = dict(cuts=cuts, duration=secs, beats=beats, external_synopsis=False)
    else:
        raise ValueError(code)
    if abs(secs - BUDGET[code]) > 0.5 or len(cuts) != {"P05": 6, "P08": 5}[code]:
        raise ValueError("Mismatched duration or take count")
    return plan, dict(**selected, indices=indices, options=len(intervals))


def build(code):
    obs, table, proof = inputs(code)
    plans = {}
    diagnostics = {}
    for k in ARMS:
        plan, log = choose(code, obs, table[k])
        plans["take_" + k] = plan
        diagnostics[k] = log
        print(code, k, log["ticks"], len(plan["cuts"]), log["indices"], flush=True)
    if len({q["ticks"] for q in diagnostics.values()}) != 1:
        raise ValueError("Unmatched durations")
    payload = dict(
        protocol=file_digest(PROTOCOL),
        implementation=[file_digest(__file__), file_digest(dp.__file__)],
        code=code,
        inputs=proof,
        channels=table,
        plans=plans,
        diagnostics=diagnostics,
    )
    save(ROOT / code / "plans.json", payload)
    return payload


def lock():
    values = {c: digest(build(c)) for c in CODES}
    save(ROOT / "lock.json", values)
    print("locked", values, flush=True)


def frozen(code):
    doc = read(ROOT / code / "plans.json")
    if (
        digest(doc) != read(ROOT / "lock.json")[code]
        or doc["protocol"] != file_digest(PROTOCOL)
        or doc["implementation"] != [file_digest(__file__), file_digest(dp.__file__)]
    ):
        raise ValueError("Frozen run changed")
    return doc


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["lock"])
    p.parse_args()
    lock()
