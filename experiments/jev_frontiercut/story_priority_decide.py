"""Take a strict pairwise winner or retain the pre-existing edit. No review labels."""

import argparse
from itertools import combinations
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_priority as job
from . import story_replace as task
from .local_p01_arms import check_time


def winner(options, previous, table):
    if len(set(options)) != len(options) or (previous not in options if options else previous is not None):
        raise ValueError("Starting edit does not match eligibility")
    if len(options) < 2:
        return {"chosen": previous, "reason": "sole" if options else "none"}
    wins = dict.fromkeys(options, 0)
    for pair in combinations(sorted(options), 2):
        if pair not in table:
            raise ValueError("Incomplete contest")
        name = table[pair]
        if name is not None:
            if name not in pair:
                raise ValueError("Foreign contender")
            wins[name] += 1
    best = [k for k, count in wins.items() if count == len(options) - 1]
    if not best:
        return dict(chosen=previous, reason="fallback")
    return dict(chosen=best[0], reason="winner")


def compare(entry, kind):
    # The earlier verdict helper calls the two content identities original and alternate.
    keys = entry["keys"]
    record = job.previous.old.verdict(entry["results"][kind])
    pick = {"original": keys[0], "alternate": keys[1], "abstain": None, "disputed": None, "tie": None}
    return dict(
        winner=pick[record["decision"]],
        display=record["display"],
        choices=[pick[k] for k in record["identity"]],
        margin=record["margin"],
    )


def select(code):
    check_time()
    folder = job.ROOT / code
    doc, grid, valid, pairs = job.locked(code)
    raw = job.previous.axis.unseal(folder / "record.json")
    proof = raw["proof"]
    if (
        proof["implementation"] != file_digest(job.__file__)
        or proof["protocol"] != file_digest(job.PROTOCOL)
        or proof["prior"] != digest(grid)
        or proof["input"] != digest(doc)
        or proof["pairs"] != pairs
        or proof["valid"] != valid
        or [r["keys"] for r in raw["records"]] != pairs
    ):
        raise ValueError("Inconsistent records")
    rows = task.base.sources(code)[0]
    runs, edits, matchups = {}, {}, {}
    for kind in job.QUESTIONS:
        ballots = [dict(keys=e["keys"], **compare(e, kind)) for e in raw["records"]]
        matchups[kind] = ballots
        table = {tuple(v["keys"]): v["winner"] for v in ballots}
        for key, active in valid.items():
            origin = key.rsplit("_", 1)[0]
            prev = grid["changed"][key]
            decision = winner(active, prev, table)
            tag = key + "_" + kind
            runs[tag] = dict(**decision, previous=prev, options=active)
            chosen = decision["chosen"]
            if chosen == prev:
                edits[tag] = grid["plans"][key]
                continue
            slot = doc["slots"][chosen]
            if slot["base"] != origin or decision["reason"] != "winner":
                raise ValueError("Unjustified edit")
            edits[tag] = task.replace(
                rows[slot["arm"]], doc["starts"][origin], slot["index"], slot["alternate"]
            )
    result = dict(
        code=code,
        implementation=file_digest(__file__),
        raw=digest(raw),
        contests=matchups,
        runs=runs,
        plans=edits,
    )
    save(folder / "plans.json", result)
    print(
        code,
        len(edits),
        "trials",
        sum(r["chosen"] != r["previous"] for r in runs.values()),
        "modified",
        flush=True,
    )
    return result


def export(code, grid):
    folder = job.ROOT / code / "delivery"
    changes = {tag: grid["plans"][tag] for tag, r in grid["runs"].items() if r["chosen"] != r["previous"]}
    save(folder / "plans.json", dict(code=code, grid=digest(grid), plans=changes))
    if not changes:
        save(folder / "movies.json", {})
        return
    reuse = [task.ROOT / code, job.previous.axis.ROOT / code / "delivery"]
    prior = {}
    for place in reuse:
        records = read(place / "movies.json")
        for tag, p in read(place / "plans.json")["plans"].items():
            movie = Path(records[tag]["path"])
            if file_digest(movie) != records[tag]["sha256"]:
                raise ValueError("Archived movie changed")
            # The render receipt contains the exact plan used for an earlier production.
            orig = read(movie.with_suffix(".mp4.json"))["plan"] if code == "P05" else p
            if task.base.physical(orig) != task.base.physical(p):
                raise ValueError("Previous cut drift")
            prior[task.base.physical(p)] = orig
    needed = {k: prior.get(task.base.physical(v), v) for k, v in changes.items()}
    task.base.story_choice.export(code, task.base.pilot.inputs(code)[0], needed, folder, reuse=reuse)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("select", "export"))
    args = parser.parse_args()
    grids = {k: select(k) for k in task.prev.CODES}
    if args.mode == "export":
        for name, d in grids.items():
            export(name, d)
