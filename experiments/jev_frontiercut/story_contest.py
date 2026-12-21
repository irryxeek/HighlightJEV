"""Recheck the positions where pre-existing answer subsets produce competing edits."""

import argparse
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_order, story_choice, story_equal, story_followup, story_order, story_rotate
from . import story_recheck as re
from .local_p01_arms import check_time

PROTOCOL = Path(__file__).with_name("story_contest_1220.md")
ROOT = story_rotate.ROOT.parent / "story_contest"
FORMS = ("fixed", "rotate")
SIDES = ("front", "back")


def order(rows, members):
    """Rank by the number of feasible pairs of edits disagreeing on the candidate."""
    seed = members["all"]
    valid = [s for s in members.values() if s is not None]
    if not seed or any(not group.issubset(range(len(rows))) for group in valid):
        raise ValueError("Invalid membership")
    counts = [sum(i in group for group in valid) for i in range(len(rows))]
    votes = [n * (len(valid) - n) for n in counts]
    ranked = sorted(
        range(len(rows)), key=lambda i: (-votes[i], i not in seed, story_equal.margin(rows[i]), i)
    )
    return ranked, votes


def locate(key):
    c, k, form, side = key
    return ROOT / c / k / form / side


def generation(code, kind, arm):
    src = story_rotate.path(code, "novel", kind)
    lock = read(src / "inputs.json")
    if lock["protocol"] != file_digest(story_rotate.PROTOCOL) or lock["policy"] != file_digest(
        story_choice.TASKS[code].__file__
    ):
        raise ValueError("Wrong layout, task or selector")
    doc = read(src / (arm + ".json"))
    if doc.pop("seal") != digest(lock) or doc["order"] != lock["order"][arm]:
        raise ValueError("Wrong answer order")
    return doc


def propose(key):
    check_time()
    c, k, form, side = key
    arm = form + "_" + side
    doc = generation(c, k, arm)
    cfg = read(story_choice.ORIGINS[k] / c / "inputs.json")
    qs = {x: cfg["questions"][x] for x in doc["order"]}
    rows = doc["rows"]
    variants = [story_order.recover(x, qs) for x in rows]
    edits = {}
    members = {}
    elapsed = 0
    for group in p01_order.GROUPS:
        check_time()
        batch = [dict(x, scores=y[group]) for x, y in zip(rows, variants, strict=True)]
        start = perf_counter()
        edit = re.decide(story_choice.TASKS[c], batch)
        if group != "all":
            elapsed += perf_counter() - start
        edits[group] = story_equal.compact(edit)
        members[group] = re.chosen(edit, batch) if edit else None
    if members["all"] is None:
        raise ValueError("No initial edit")
    ranking, votes = order(rows, members)
    first = sorted(members["all"])
    n = len(first)
    trials = story_equal.policies(rows, set(), n, ["contest", *key])
    trials.update(kept=[first], compete=[sorted(ranking[:n])])
    if any(len(ids) != n or len(set(ids)) != n for group in trials.values() for ids in group):
        raise ValueError("Unequal calls")
    info = dict(
        source=digest(doc),
        protocol=file_digest(PROTOCOL),
        initial=edits["all"],
        edits=edits,
        votes=votes,
        requests=trials,
        n=n,
    )
    save(locate(key) / "schedule.json", info)
    return (*key, n, len(set(trials["compete"][0]) - set(first)), round(elapsed, 4))


def plan(key):
    check_time()
    c, k, form, side = key
    mod = story_choice.TASKS[c]
    schedule = read(locate(key) / "schedule.json")
    plans, answers = story_rotate.verified(c, "novel", k)
    start = form + "_" + side
    initial = plans["plans"][start]["plan"]
    if (
        schedule["protocol"] != file_digest(PROTOCOL)
        or schedule["source"] != digest(answers[start])
        or schedule["initial"] != story_equal.compact(initial)
    ):
        raise ValueError("Schedule mismatch")
    src = answers[start]["rows"]
    other = answers[form + "_" + ("front" if side == "back" else "back")]["rows"]

    def pick(rows):
        check_time()
        return re.decide(mod, rows)

    follow = story_followup.follow(src, other, initial, pick)
    trials = dict(
        schedule["requests"], initial=[[]], all=[list(range(len(src)))], follow=[follow["rechecked"]]
    )
    bank = {}
    done = {}
    results = {}
    for arm, batch in trials.items():
        samples = []
        for ids in batch:
            subset = tuple(ids)
            if subset not in done:
                cut = pick(re.recheck(src, other, ids))
                sig = digest(story_equal.compact(cut))
                bank[sig] = cut
                done[subset] = sig
            samples.append(dict(edl=done[subset], calls=len(ids), ids=ids))
        results[arm] = samples
    if results["follow"][0]["edl"] != digest(story_equal.compact(follow["plan"])) or results["initial"][0][
        "edl"
    ] != digest(schedule["initial"]):
        raise ValueError("Path mismatch")
    save(
        locate(key) / "cuts.json",
        dict(lock=digest(schedule), answers=digest(plans), trials=results, plans=bank),
    )
    return (*key, len(bank))


def jobs():
    return [
        (c, k, form, side)
        for c in story_choice.TASKS
        for k in story_choice.ORIGINS
        for form in FORMS
        for side in SIDES
    ]


def main(action, workers):
    using = "schedule.json" if action == "propose" else "cuts.json"
    if action == "plan":
        verify("schedule.json")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for info in pool.map(propose if action == "propose" else plan, jobs()):
            print(action, *info, flush=True)
    save(ROOT / using, manifest(using))


def manifest(name):
    return dict(
        protocol=file_digest(PROTOCOL),
        records={"/".join(key): file_digest(locate(key) / name) for key in jobs()},
    )


def verify(name):
    if manifest(name) != read(ROOT / name):
        raise ValueError("Changed assignment or plan")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("plan", "propose"))
    p.add_argument("--workers", type=int, choices=range(1, 9), default=4)
    args = p.parse_args()
    main(args.action, args.workers)
