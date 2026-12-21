"""Select one true insertion. Never imports local reference lists or measures."""

import argparse
import math
from copy import deepcopy

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_bridge as job
from . import story_sense_decide as earlier
from .local_p01_arms import check_time

METHODS = ("lift", "raw", "add", "value", "highlight", "shared", "seconds")
RENDER = ("lift", "add", "highlight")


def insert(code, base, gap, k, legal):
    if k not in gap["pool"] or k not in legal:
        raise ValueError("Not a legal insertion")
    edited = deepcopy(base)
    i = gap["i"]
    a, b = interval = legal[k]["interval"]
    x = base["cuts"]
    if i < 0 or x[i : i + 2] != [gap["left"], gap["right"]] or not x[i][1] <= a < b <= x[i + 1][0]:
        raise ValueError("Detached or overlapping insertion")
    if code == "P05":
        n = 0
        for ch in edited["chapters"]:
            count = len(ch["cuts"])
            if n <= i < n + count - 1:
                if ch["title"] != gap["chapter"]:
                    raise ValueError("Wrong question card")
                ch["cuts"].insert(i - n + 1, interval)
                ch["rows"].insert(i - n + 1, [int(k), int(k)])
                break
            n += count
        else:
            raise ValueError("Insertion crosses a question card")
        edited["cuts"] = [r for ch in edited["chapters"] for r in ch["cuts"]]
        edited["seconds"] = round(job.duration(edited), 5)
    elif code == "P08":
        joined = []
        for lo, hi in x[: i + 1] + [interval] + x[i + 1 :]:
            if joined and joined[-1][1] == lo:
                joined[-1][1] = hi
            else:
                joined.append([lo, hi])
        edited["cuts"] = joined
        edited["duration"] = job.duration(edited)
        beats = edited["beats"]
        if any(r["index"] == int(k) for r in beats):
            raise ValueError("Already in the timeline")
        beats.append(dict(index=int(k), start=a, end=b, role="insertion", spoken=legal[k]["text"]))
        beats.sort(key=lambda z: z["start"])
        edited["review_needed"] = sorted(set(edited["review_needed"]) | {int(k)})
    else:
        raise ValueError(code)
    total = job.duration(edited)
    if total > job.LIMIT[code] or not math.isclose(total, job.duration(base) + b - a, abs_tol=1e-6):
        raise ValueError("Timing mismatch")
    if any(not any(lo <= y < z <= hi for lo, hi in edited["cuts"]) for y, z in x + [interval]):
        raise ValueError("Footage lost")
    return edited


def decision(straight, new, option):
    before = job.margin(straight["why"])
    after = job.margin(new["why"])
    delta = after - before
    priorities = dict(
        lift=delta, raw=delta, add=job.margin(new["add"]), value=job.margin(new["value"]), **option
    )
    accept = {m: True for m in METHODS}
    accept.update(lift=after > 0 and delta > 0, add=priorities["add"] > 0, value=priorities["value"] > 0)
    if set(priorities) != set(METHODS) or not all(map(math.isfinite, priorities.values())):
        raise ValueError("Invalid ranking")
    return dict(before=before, after=after, score=priorities, accept=accept)


def choose(available, method, seconds=math.inf):
    if method not in METHODS:
        raise ValueError("Invalid arm")
    eligible = [
        k for k, v in available.items() if v["accept"][method] and v["score"]["seconds"] <= seconds + 1e-8
    ]
    return max(
        eligible, key=lambda k: (available[k]["score"][method], -int(available[k]["option"])), default=None
    )


def select(header, obs):
    if digest(header) != obs["inputs"]:
        raise ValueError("Observation drift")
    code = header["code"]
    answers = obs["answers"]
    plans = dict(header["starts"])
    decisions, choices = {}, {}
    for base, p in header["starts"].items():
        pool = {}
        for name, gap in header["gaps"].items():
            if gap["base"] != base:
                continue
            for k in gap["short"]:
                key = name + "@" + k
                out = decision(answers[gap["keys"]["none"]], answers[gap["keys"][k]], gap["pool"][k])
                pool[key] = dict(gap=name, option=k, **out)
        if not pool:
            raise ValueError("Empty comparison")
        decisions.update(pool)
        main = choose(pool, "lift")
        bound = 0 if main is None else pool[main]["score"]["seconds"]
        for m in METHODS + ("highlight_cap", "shared_cap", "seconds_cap"):
            tag = base + "_" + m
            key = choose(pool, m.removesuffix("_cap"), bound if m.endswith("_cap") else math.inf)
            choices[tag] = key
            if key is None:
                plans[tag] = p
            else:
                entry = pool[key]
                plans[tag] = insert(code, p, header["gaps"][entry["gap"]], entry["option"], header["legal"])
        if choices[base + "_lift"] != main:
            raise ValueError("Changed decision")
    return dict(
        code=code,
        source=file_digest(__file__),
        observation=digest(obs),
        plans=plans,
        decisions=decisions,
        choices=choices,
    )


def lock():
    all_edits = {}
    for code in job.CODES:
        check_time()
        header, obs = job.run(code, "replay")
        grid = select(header, obs)
        save(job.ROOT / code / "plans.json", grid)
        all_edits[code] = grid
    save(job.ROOT / "locked.json", {code: digest(g) for code, g in all_edits.items()})
    return all_edits


def frozen(code):
    seals = read(job.ROOT / "locked.json")
    if set(seals) != set(job.CODES):
        raise ValueError("Missing task")
    for k, expected in seals.items():
        if digest(read(job.ROOT / k / "plans.json")) != expected:
            raise ValueError("Plan changed")
    header = read(job.ROOT / code / "input.json")
    obs = read(job.ROOT / code / "outputs.json")
    edit = select(header, obs)
    if digest(edit) != seals[code]:
        raise ValueError("Irreproducible plan")
    return header, edit


def delivery(code):
    doc, grid = frozen(code)
    subset = {b + "_" + m: grid["plans"][b + "_" + m] for b in doc["starts"] for m in RENDER}
    root = job.ROOT / code / "delivery"
    save(root / "plans.json", dict(code=code, seal=digest(grid), plans=subset))
    return root, subset


def export(code):
    root, subset = delivery(code)
    physical = job.story_replace.base.physical
    index, prior = earlier.archive(code, root, subset)
    share = {k: prior.get(physical(p), p) for k, p in subset.items()}
    print(code, len(set(map(physical, subset.values())) - prior.keys()), "new", flush=True)
    job.story_choice.export(code, job.pilot.inputs(code)[0], share, root, reuse=[index])


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=("lock", "export"))
    cli.add_argument("--code", choices=job.CODES)
    args = cli.parse_args()
    if args.action == "lock":
        for c, grid in lock().items():
            print(c, len(grid["choices"]), len(grid["decisions"]))
    else:
        for c in [args.code] if args.code else job.CODES:
            export(c)
