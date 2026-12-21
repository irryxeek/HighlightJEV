"""Ask JEV about actual merged cuts. No prior scores, examples or caller strategy in the request."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_release as old

job = old.job
eq = old.eq
ROOT = old.ROOT.parent / "playback"
PROTOCOL = Path(__file__).with_name("p01_playback_1221.md")
GOAL = (
    "Extract actual made live-ball layups, dunks, close-range shots around the rim and final made putbacks. "
    "Keep the immediate pass, drive or rebound, release, and ball going through. Exclude free throws, long shots, misses, disallowed attempts and replays."
)
SPECS = {
    "ready": (
        "Should this cut play as it is? Judge only what the viewer can see and hear within these boundaries.",
        dict(
            yes="Yes. A qualifying made shot is shown with its immediate lead-in, release and result.",
            no="No. No qualifying basket is shown, or the cut lacks the necessary lead-in, release or result.",
            unclear="The content or cut is too ambiguous to decide.",
        ),
    ),
    "present": (
        "Does a qualifying made basket occur in this cut? Judge the event itself, even if its lead-in is missing.",
        dict(
            yes="Yes. A qualifying near-rim shot goes in and counts in live play.",
            no="No. No qualifying made basket occurs within the cut.",
            unclear="The attempt, its location or its result cannot be verified.",
        ),
    ),
}


def clip_id(start, end):
    if end - start not in (9.5, 14.5, 19.5) or start < 0 or int(2 * start) != 2 * start:
        raise ValueError("Not an existing P01 clip")
    return f"{int(2 * start)}_{int(2 * end)}"


def get_inputs():
    job.old.check_resource()
    previous, _ = old.locked()
    cache = Cache(False)
    _, obs, _, _, _ = eq.arms.prepare(cache)
    src, _, words, _ = eq.pilot.inputs("P01")
    if file_digest(src) != previous["seal"]["source"]:
        raise ValueError("Wrong material")
    frames = [f for r in obs for f in r["frames"]]
    table = {}
    piles = {}
    for seed in job.prior.SEEDS:
        tag = seed + "_complete"
        row = previous["details"][tag]
        plan = eq.arms.plan(obs, row["kept"])
        if digest(plan["cuts"]) != row["signature"] or len(plan["cuts"]) != {"auto": 19, "manual": 60}[seed]:
            raise ValueError("Wrong draft")
        items = {}
        for a, b in plan["cuts"]:
            key = clip_id(a, b)
            group = [i for i in row["kept"] if a <= obs[i]["start"] and obs[i]["end"] <= b]
            if eq.arms.plan(obs, group)["cuts"] != [[a, b]]:
                raise ValueError("Merged interval inconsistency")
            items[key] = group
            if key not in table:
                pics = [v for v in frames if a <= v["pts"] < b]
                if len(pics) != round(2 * (b - a)) or len({v["pts"] for v in pics}) != len(pics):
                    raise ValueError(("Inconsistent original frames", a, b, len(pics)))
                transcript = eq.local.extract(words, a, b)["inside"]
                table[key] = dict(start=a, end=b, frames=pics, inside=transcript)
        if sorted(i for ids in items.values() for i in ids) != row["kept"]:
            raise ValueError("Unassigned answer")
        piles[seed] = items
    prompts = {k: eq.pilot.tasks({"choice": v}) for k, v in SPECS.items()}
    keys = {
        k: {n: api.request_key(cache.tag, *request(row, p)) for n, row in table.items()}
        for k, p in prompts.items()
    }
    if len({x for m in keys.values() for x in m.values()}) != len(table) * len(prompts):
        raise ValueError("Different boundaries have duplicate requests")
    return dict(
        program=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        model=cache.tag,
        source=previous["seal"]["source"],
        parent=digest(previous),
        table=table,
        piles=piles,
        keys=keys,
        questions=prompts,
    )


def request(row, question):
    pictures = row["frames"]
    return eq.local.state(dict(goal=GOAL), dict(inside=row["inside"]), pictures), pictures, question


def verify():
    meta = get_inputs()
    if meta != read(ROOT / "inputs.json"):
        raise ValueError("Material or request changed")
    return meta


def measure(run):
    meta = verify()
    if run:
        job.old.verify_device()
    cache = Cache(run)
    both = {}
    for name, q in meta["questions"].items():
        rows = {}
        for i, (k, r) in enumerate(meta["table"].items()):
            if i % 4 == 0:
                job.old.check_resource()
            ans, stamp = api.call(cache, *request(r, q))
            if stamp["key"] != meta["keys"][name][k] or list(ans) != list(q):
                raise ValueError("Wrong question")
            p = eq.pilot.combine(ans, {"choice": SPECS[name]})["choice"]
            rows[k] = dict(p=p, stamp=stamp)
            if i % 24 == 0:
                print(name, i + 1, len(meta["table"]), cache.added, flush=True)
        costs = {k: trace_summary([rows[j]["stamp"] for j in idx]) for k, idx in meta["piles"].items()}
        both[name] = dict(rows=rows, costs=costs)
    if not run and cache.added:
        raise ValueError("New calls during replay")
    save(ROOT / "answers.json", dict(inputs=digest(meta), both=both))
    print("added", cache.added, flush=True)


def locked():
    meta = verify()
    ans = read(ROOT / "answers.json")
    if (
        ans["inputs"] != digest(meta)
        or {name: {k: v["stamp"]["key"] for k, v in r["rows"].items()} for name, r in ans["both"].items()}
        != meta["keys"]
    ):
        raise ValueError("Different answers")
    return meta, ans


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("prepare", "measure", "replay"))
    a = p.parse_args()
    if a.mode == "prepare":
        doc = get_inputs()
        save(ROOT / "inputs.json", doc)
        print("fixed", len(doc["table"]))
    else:
        measure(a.mode == "measure")
