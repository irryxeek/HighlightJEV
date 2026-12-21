"""Compare the cost of the recheck loop with matched cached alternatives."""

import argparse
import random
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_choice, story_followup, story_null, story_position
from . import story_recheck as re
from .local_p01_arms import check_time

ROOT = re.ROOT.parent / "story_equal"
PROTOCOL = Path(__file__).with_name("story_equal_1220.md")
SAMPLES = 100


def margin(row):
    def top_two(p):
        high, runner, _ = sorted(p.values(), reverse=True)
        return high - runner

    return mean(top_two(p) for p in row["scores"].values())


def policies(rows, first, budget, identity):
    """Select indices without using a single answer from the second order."""
    pool = sorted(set(range(len(rows))) - first)
    size = budget - len(first)
    if not first.issubset(range(len(rows))) or not 0 < size <= len(pool):
        raise ValueError("Invalid review budget")

    def take(order):
        return sorted(first.union(order[:size]))

    groups = {"uncertain": [take(sorted(pool, key=lambda i: margin(rows[i])))]}
    if first:
        center = [(r["start"] + r["end"]) / 2 for r in rows]
        groups["near"] = [take(sorted(pool, key=lambda i: min(abs(center[i] - center[j]) for j in first)))]
    groups["random"] = [
        take(random.Random(digest([20261220, identity, j])).sample(pool, size)) for j in range(SAMPLES)
    ]
    return groups


def inputs(code):
    path = story_position.ROOT / code
    data = read(path / "plans.json")
    cfg = read(path / "inputs.json")
    group = read(re.ROOT / code / "plans.json")
    follow = read(re.ROOT / code / "followup.json")
    if (
        data["inputs"] != digest(cfg)
        or cfg["policy"] != file_digest(story_choice.TASKS[code].__file__)
        or cfg["protocol"] != file_digest(story_position.PROTOCOL)
        or group["source"] != digest(data)
        or group["protocol"] != file_digest(re.PROTOCOL)
        or follow["source"] != digest(data)
        or follow["protocol"] != file_digest(story_followup.PROTOCOL)
    ):
        raise ValueError("Changed experiment inputs")
    answers = {}
    for tag, item in data["plans"].items():
        doc = read(path / (tag + ".json"))
        if doc.pop("seal") != data["inputs"] or digest(doc) != item["answers"]:
            raise ValueError("Changed answer cache")
        answers[tag] = doc["rows"]
    return answers, group, follow


def compact(p):
    return None if p is None else story_null.fields(p)


def compute(key):
    code, tag, side = key
    check_time()
    bank, base, records = inputs(code)
    old = tag.split("_")[0] + "_old"
    a, b = (old, tag) if side == "original" else (tag, old)
    rows = bank[a]
    mod = story_choice.TASKS[code]

    def pick(r):
        check_time()
        return re.decide(mod, r)

    # Regenerate the observed budget without reading later decisions or reference labels.
    start = pick(rows)
    first = re.chosen(start, rows)
    follow = story_followup.follow(rows, bank[b], start, pick)
    if follow != records["records"][tag][side] or sorted(first) != follow["steps"][0]["added"]:
        raise ValueError("Failed to replay adaptive allocation")
    extra = len(follow["rechecked"]) - len(first)
    versions = {"total": set()}
    if extra:
        versions["second"] = first
    budget = len(first) + extra
    table = {}
    unique = {}
    saved = {}
    for label, fixed in versions.items():
        trials = policies(rows, fixed, budget, [*key, label])
        trials["follow"] = [follow["rechecked"]]
        table[label] = {}
        for method, samples in trials.items():
            output = []
            for ids in samples:
                if len(ids) != budget or len(set(ids)) != budget or not fixed.issubset(ids):
                    raise ValueError("Review sets are not matched")
                subset = tuple(ids)
                if subset not in unique:
                    p = pick(re.recheck(rows, bank[b], ids))
                    signature = digest(compact(p))
                    saved[signature] = p
                    unique[subset] = signature
                sig = unique[subset]
                if method == "follow" and sig != digest(compact(follow["plan"])):
                    raise ValueError("Replaying a fixed subset changed the edit")
                output.append({"ids": ids, "edl": sig})
            table[label][method] = output
    out = dict(
        identity=key,
        protocol=file_digest(PROTOCOL),
        archive=digest(records),
        seed_plans=digest(base),
        first=sorted(first),
        extra=extra,
        budget=budget,
        samples=table,
        plans=saved,
    )
    save(ROOT / code / (tag + "_" + side + ".json"), out)
    return key, budget, extra, len(unique), len(saved)


def keys(code):
    for kind in story_choice.ORIGINS:
        for layout in ("reversed", "grouped"):
            for side in ("original", "other"):
                yield code, kind + "_" + layout, side


def simulate(workers):
    tasks = [k for code in story_choice.TASKS for k in keys(code)]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for k, n, extra, distinct, cuts in pool.map(compute, tasks):
            print(k, "calls", n, "extra", extra, "sets", distinct, "edls", cuts, flush=True)
    for code in story_choice.TASKS:
        files = {
            tag + "_" + side: file_digest(ROOT / code / (tag + "_" + side + ".json"))
            for _, tag, side in keys(code)
        }
        save(ROOT / code / "index.json", dict(protocol=file_digest(PROTOCOL), files=files))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--workers", type=int, default=4, choices=range(1, 9))
    simulate(cli.parse_args().workers)
