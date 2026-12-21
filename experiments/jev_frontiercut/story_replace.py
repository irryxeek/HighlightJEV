"""Plan one prequalified, duration-matched edit per slot, without review labels."""

import argparse
import math
from copy import deepcopy
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_link as prev
from . import story_link_plan as base
from .local_p01_arms import check_time

ROOT = prev.FIRST.parent / "story_replace"
PROTOCOL = Path(__file__).with_name("story_replace_1220.md")


def segments(plan):
    if "chapters" in plan:
        return [s for chapter in plan["chapters"] for s in chapter["rows"]]
    return [[b["index"], b["index"]] for b in plan["beats"]]


def interval(rows, pair):
    return [rows[pair[0]]["start"], rows[pair[1]]["end"]]


def length(rows, pair):
    a, b = interval(rows, pair)
    return b - a


def fits(rows, seq, j, alt):
    i, k = alt
    return (
        0 <= i <= k < len(rows)
        and (i > seq[j - 1][1] if j else True)
        and (k < seq[j + 1][0] if j + 1 < len(seq) else True)
        and (k < seq[j][0] or i > seq[j][1])
        and abs(length(rows, alt) - length(rows, seq[j])) <= 5 + 1e-7
    )


def film_options(rows, source, seq, j):
    if not 0 < j < len(seq) - 1:
        raise ValueError("Movie endpoints are fixed")
    role = source["beats"][j]["role"]
    if role not in base.film._ARC[j]:
        raise ValueError("Role mismatch")
    others = [length(rows, x) for idx, x in enumerate(seq) if j != idx]
    before = rows[seq[j - 1][1]]
    after = rows[seq[j + 1][0]]
    for i in range(seq[j - 1][1] + 1, seq[j + 1][0]):
        r = rows[i]
        t = r["end"] - r["start"]
        if (
            not fits(rows, seq, j, [i, i])
            or sum(others) + t < 181
            or sum(map(math.ceil, others)) + math.ceil(t) > 299
        ):
            continue
        s = base.film._evidence(r, "story")
        p = r["scores"]["story"]
        if s < 0 and p["no"] >= p["unclear"]:
            continue
        quality = 0.45 * base.film._evidence(r, "playable") + 0.25 * s
        pos = (r["start"] + r["end"]) / (2 * rows[-1]["end"])
        score = base.film._evidence(r, role) + quality - abs(pos - j / (len(seq) - 1))
        score += 0.24 * ((before["end"] == r["start"]) + (r["end"] == after["start"]))
        yield [i, i], score


def talk_options(rows, source, seq, j, mode):
    topic = source["chapters"][j // 2]["id"]
    for i, k, value in base.story_cues.spans(rows, topic, j % 2, mode):
        span = [i, k]
        if not fits(rows, seq, j, span):
            continue
        t = (
            sum(length(rows, x if idx != j else span) for idx, x in enumerate(seq))
            + 3 * source["card_seconds"]
        )
        if not 301 <= t <= 359:
            continue
        neighbor = (i == seq[j - 1][1] + 1) if j % 2 else (k + 1 == seq[j + 1][0])
        yield span, value + 0.12 * neighbor


def replace(rows, source, j, alt):
    seq = segments(source)
    if not fits(rows, seq, j, alt):
        raise ValueError("Ineligible replacement")
    p = deepcopy(source)
    if "beats" in p:
        i = alt[0]
        if alt[1] != i or j in (0, len(seq) - 1):
            raise ValueError("Unsupported story edit")
        r = rows[i]
        role = p["beats"][j]["role"]
        m = base.film._evidence(r, role)
        p["beats"][j] = dict(
            index=i,
            start=r["start"],
            end=r["end"],
            role=role,
            margin=m,
            supported=m > 0,
            spoken=r["asr"]["inside"],
        )
        p["review_needed"] = [b["index"] for b in p["beats"] if not b["supported"]]
        p["cuts"] = []
        for b in p["beats"]:
            if p["cuts"] and p["cuts"][-1][1] == b["start"]:
                p["cuts"][-1][1] = b["end"]
            else:
                p["cuts"].append([b["start"], b["end"]])
        p["duration"] = sum(b - a for a, b in p["cuts"])
        if not 181 <= p["duration"] <= 299 or sum(math.ceil(length(rows, x)) for x in segments(p)) > 299:
            raise ValueError("Invalid duration")
    else:
        ch = p["chapters"][j // 2]
        ch["rows"][j % 2] = alt
        ch["cuts"][j % 2] = interval(rows, alt)
        p["cuts"] = [c for item in p["chapters"] for c in item["cuts"]]
        p["seconds"] = round(sum(b - a for a, b in p["cuts"]) + 3 * p["card_seconds"], 5)
        if not 301 <= p["seconds"] <= 359:
            raise ValueError("Invalid chapter time")
    if [k for k, (s, x) in enumerate(zip(seq, segments(p), strict=True)) if s != x] != [j]:
        raise ValueError("Changes outside replacement slot")
    return p


def prepare(code):
    check_time()
    g, _ = base.grid(code)
    rows, _, inputs = base.sources(code)
    slots = {}
    starts = {}
    for key, item in g["edits"].items():
        if item["rule"] != "always" or item["mode"] == "open":
            continue
        p = item["plan"]
        arm = item["arm"]
        r = rows[arm]
        starts[key] = p
        seq = segments(p)
        candidates = range(1, len(seq) - 1) if code == "P08" else range(len(seq))
        for j in candidates:
            if code == "P08":
                opts = list(film_options(r, p, seq, j))
                before, after = seq[j - 1], seq[j + 1]
                goal = "Narrative role for this slot: " + p["beats"][j]["role"] + "."
            else:
                opts = list(talk_options(r, p, seq, j, item["mode"]))
                before = seq[j - 1] if j % 2 else None
                after = seq[j + 1] if j % 2 == 0 else None
                goal = "Chapter question: " + p["chapters"][j // 2]["title"]
            check_time()
            alt = (
                max(
                    opts,
                    key=lambda pair: (
                        pair[1],
                        -abs(length(r, pair[0]) - length(r, seq[j])),
                        -pair[0][0],
                        -pair[0][1],
                    ),
                )[0]
                if opts
                else None
            )
            if alt:
                replace(r, p, j, alt)
            slots[f"{key}/{j}"] = dict(
                base=key,
                arm=arm,
                index=j,
                before=before,
                after=after,
                original=seq[j],
                alternate=alt,
                available=len(opts),
                goal=goal,
            )
    if len(slots) != {"P05": 24, "P08": 36}[code] or len(starts) != 4:
        raise ValueError("Missing starting edit")
    doc = dict(
        code=code,
        policy=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        source=digest(g),
        inputs=inputs,
        starts=starts,
        slots=slots,
    )
    save(ROOT / code / "slots.json", doc)
    for key in starts:
        print(code, key, [v["available"] for v in slots.values() if v["base"] == key])
    print(code, sum(bool(it["alternate"]) for it in slots.values()), "available of", len(slots), flush=True)
    return doc


def locked(code):
    doc = read(ROOT / code / "slots.json")
    if (
        doc["code"] != code
        or doc["policy"] != file_digest(__file__)
        or doc["source"] != digest(base.grid(code)[0])
        or doc["inputs"] != base.sources(code)[2]
        or doc["protocol"] != file_digest(PROTOCOL)
    ):
        raise ValueError("Changed options or protocol")
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code", choices=prev.CODES)
    prepare(parser.parse_args().code)
