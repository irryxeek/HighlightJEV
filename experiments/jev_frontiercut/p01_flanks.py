"""Matched historical flank substitutions, with no path to editing or rendering."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_attribution, p01_lead, p01_veto, pilot
from . import recheck_p01 as re
from .local_p01_arms import BASE, check_time

ROOT = p01_lead.ROOT.parent / "flanks"
PROTOCOL = Path(__file__).with_name("p01_flanks_1220.md")
SWAPS = ("before", "after", "both")
SHIFTS = (44, 45)


def change(obs, target, donor, side):
    if side not in SWAPS or abs(target - donor) < 3 or not 0 < donor < len(obs) - 1:
        raise ValueError("Overlapping contexts or invalid arm")
    state, pics = p01_lead.observe(obs, target, "context")
    body = state["messages"][0]["content"]
    if len(body) != 24 or [body[j]["text"] for j in (1, 7, 18)] != ["BEFORE", "TARGET", "AFTER"]:
        raise ValueError("Changed message template")
    if side in ("before", "both"):
        pics[:5] = obs[donor - 1]["frames"][-5:]
    if side in ("after", "both"):
        pics[-5:] = obs[donor + 1]["frames"][:5]
    if len(pics) != 20 or pics[5:15] != obs[target]["frames"]:
        raise ValueError("Target changed")
    fields = [f for f in body if f["type"] == "image_url"]
    for block, f in zip(fields, pics, strict=True):
        block["image_url"]["url"] = f["path"]
    return state, pics


def collect(measure):
    check_time()
    cache = Cache(measure)
    _, obs, obs_key, *_ = re.prepare(cache)
    old = read(re.DEST / "inputs.json")
    gate = read(p01_veto.ROOT / "inputs.json")
    lock = read(p01_lead.ROOT / "inputs.json")
    prior = read(p01_lead.ROOT / "answers.json")
    if (
        old["observations"] != obs_key
        or old["questions"] != pilot.tasks(re.SPEC)
        or old["model"] != cache.model
        or lock["old"] != digest(old)
        or lock["eligible"] != digest(gate)
        or prior["inputs"] != digest(lock)
        or read(p01_lead.ROOT / "plans.json")["proof"] != digest(prior)
    ):
        raise ValueError("Prior experiment mismatch")
    ids = lock["candidates"]
    if ids != sorted(set().union(*(set(v["uncertain"]) for v in gate["groups"].values()))) or len(ids) != 89:
        raise ValueError("Unexpected study cohort")
    plan = dict(
        protocol=file_digest(PROTOCOL),
        prior=digest(prior),
        gate=digest(gate),
        original=digest(old),
        shifts=list(SHIFTS),
        swaps=list(SWAPS),
    )
    save(ROOT / "inputs.json", plan)
    table = {}
    costs = []
    for j, i in enumerate(ids):
        check_time()
        record = {"real": prior["table"][str(i)]["context"]}
        for delta in SHIFTS:
            other = ids[(j + delta) % len(ids)]
            for side in SWAPS:
                state, frames = change(obs, i, other, side)
                raw, tr = api.call(cache, state, frames, old["questions"])
                record[f"{side}{delta}"] = dict(
                    donor=other, key=tr["key"], p=pilot.combine(raw, re.SPEC)["outcome"]
                )
                costs.append(tr)
        table[str(i)] = record
        if j % 10 == 0:
            print("target", j + 1, "of", len(ids), "new calls", cache.added, flush=True)
    save(ROOT / "answers.json", dict(inputs=digest(plan), table=table, costs=trace_summary(costs)))
    print("new model calls", cache.added, flush=True)


def measure_views(ids, views, shots, n):
    result = p01_attribution.group_stats(ids, views, shots)
    selected = {k: p01_lead.rank([], ids, probs, n) for k, probs in views.items()}
    for k, x in result.items():
        hit = [shots[i]["event"] for i in selected[k] if i in shots]
        x.update(
            selected=selected[k],
            hit=hit,
            matches=len(set(selected[k]) & set(selected["real"])),
            separation=x["target_yes"] - x["other_yes"],
        )
    return result


def audit():
    check_time()
    inputs = read(ROOT / "inputs.json")
    answers = read(ROOT / "answers.json")
    gate = read(p01_veto.ROOT / "inputs.json")
    prev = read(re.DEST / "inputs.json")
    ref = BASE / "reference/strict.json"
    if (
        answers["inputs"] != digest(inputs)
        or inputs["protocol"] != file_digest(PROTOCOL)
        or inputs["gate"] != digest(gate)
        or inputs["original"] != digest(prev)
        or file_digest(ref) != read(BASE / "p01_summary.json")["reference_sha256"]["strict"]
    ):
        raise ValueError("Changed reference or inputs")
    table = answers["table"]
    views = {arm: {int(i): a[arm]["p"] for i, a in table.items()} for arm in next(iter(table.values()))}
    report = {}
    for name, folder in re.ROOTS.items():
        rows = read(folder / "scores.json")["rows"]
        if digest(rows) != prev["banks"][name]:
            raise ValueError("Old cohort drift")
        shots = p01_attribution.origin(rows, read(ref)["events"])
        ids = gate["groups"][name]["uncertain"]
        n = {"manual": 8, "auto": 3}[name]
        stats = measure_views(ids, views, shots, n)
        keep = set(p01_attribution.lookup("lead", name + "_context")["kept"])
        base = set(p01_attribution.lookup("p01", name + "_base")["kept"])
        if keep - base != set(stats["real"]["selected"]):
            raise ValueError("Real reference decisions did not replay")
        for key, result in stats.items():
            print(
                name,
                key,
                result["accepted"],
                result["hit"],
                result["matches"],
                round(result["separation"], 4),
            )
        report[name] = stats
    save(
        ROOT / "diagnosis.json",
        dict(
            official=False,
            scope="development only, no edit",
            input=digest(answers),
            reference=file_digest(ref),
            results=report,
        ),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["measure", "replay", "audit"])
    mode = p.parse_args().mode
    if mode == "audit":
        audit()
    else:
        collect(mode == "measure")
