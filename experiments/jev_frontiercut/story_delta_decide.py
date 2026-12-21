"""Choose at most one replacement from actual alternatives. Never use duplicate checks to edit."""

import argparse
import math
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_axes as previous
from . import story_delta as job
from . import story_replace as task
from . import story_replace_ask as ask
from . import story_replace_decide as original
from .local_p01_arms import check_time

METHODS = {k + ("Safe" if safe else ""): (k, safe) for safe in (False, True) for k in job.STEMS}


def label(scores):
    if (
        scores.keys() != job.ANSWERS.keys()
        or not all(0 <= p <= 1 for p in scores.values())
        or not math.isclose(sum(scores.values()), 1, abs_tol=1e-4)
    ):
        raise ValueError("Invalid probability")
    first, second, _ = sorted(scores, key=scores.get, reverse=True)
    return first if scores[first] > scores[second] else "tie"


def aligned(record, order):
    if record["scores"].keys() != set(job.SIDES):
        raise ValueError("Expected both sides")
    results = {}
    for side, key in zip(job.SIDES, order, strict=True):
        scores = record["scores"][side]
        results[key] = dict(display=side, label=label(scores), signal=scores["yes"] - scores["no"])
    return results


def verdict(pair, safe):
    if len(pair) != 2 or pair[0]["key"] == pair[1]["key"]:
        raise ValueError("Need two independent orientations")
    details = []
    for rec, order in zip(pair, ask.ORDERS, strict=True):
        signals = aligned(rec, order)
        gain = signals["alternate"]["signal"] - signals["original"]["signal"]
        win, lose = ("alternate", "original") if gain > 0 else ("original", "alternate")
        if gain == 0 or (safe and (signals[win]["label"], signals[lose]["label"]) != ("yes", "no")):
            win = "abstain"
        display = signals[win]["display"] if win in signals else "abstain"
        details.append(dict(sides=signals, gain=gain, winner=win, display=display))
    a, b = details
    decision = a["winner"] if a["winner"] == b["winner"] else "disputed"
    margin = min(abs(x["gain"]) for x in details) if decision in ask.ORDERS[0] else 0
    return dict(decision=decision, margin=margin, details=details, display=[x["display"] for x in details])


def prepared(code):
    check_time()
    doc = task.locked(code)
    old = previous.unseal(task.ROOT / code / "record.json")
    data = previous.unseal(job.ROOT / code / "record.json")
    if old["proof"]["proposals"] != digest(doc) or data["proof"] != job.evidence(old):
        raise ValueError("Mismatched prior, questions or protocol")
    if set(data["records"]) != {k for k, v in doc["slots"].items() if v["alternate"]}:
        raise ValueError("Candidate pool changed")
    if data["costs"] != job.costs(data["traces"], code, "replay"):
        raise ValueError("Unverified allocation")
    for mode in job.MODES:
        for kind in job.STEMS:
            keys = {r["key"] for v in data["records"].values() for r in v[mode][kind]}
            if keys != set(data["traces"][mode][kind]):
                raise ValueError("Unexpected evidence")
    return doc, data


def select(code):
    doc, data = prepared(code)
    rows = task.base.sources(code)[0]
    plans = dict(doc["starts"])
    changed = {}
    decisions = {}
    for base, start in doc["starts"].items():
        for method, (kind, safe) in METHODS.items():
            tag = base + "_" + method
            local = {
                k: dict(index=doc["slots"][k]["index"], **verdict(v["real"][kind], safe))
                for k, v in data["records"].items()
                if doc["slots"][k]["base"] == base
            }
            pick = original.strongest(local)
            if pick is None:
                plans[tag] = start
            else:
                item = doc["slots"][pick]
                plans[tag] = task.replace(rows[item["arm"]], start, item["index"], item["alternate"])
            changed[tag] = pick
            decisions[tag] = local
    if len(plans) != 20 or sum(len(x) for x in decisions.values()) != len(data["records"]) * len(METHODS):
        raise ValueError("Unaccounted edits")
    result = dict(
        code=code,
        implementation=file_digest(__file__),
        record=digest(data),
        plans=plans,
        changed=changed,
        decisions=decisions,
    )
    save(job.ROOT / code / "plans.json", result)
    print(code, len(changed), "variants", sum(v is not None for v in changed.values()), "applied")
    return result


def delivery(code, grid):
    subset = {k: v for k, v in grid["plans"].items() if k in grid["changed"]}
    folder = job.ROOT / code / "delivery"
    save(folder / "plans.json", dict(code=code, grid=digest(grid), plans=subset))
    return folder, subset


def archive(code, folder):
    places = [
        task.ROOT / code,
        previous.ROOT / code / "delivery",
        previous.ROOT.parent / "story_priority" / code / "delivery",
    ]
    plans = {}
    movies = {}
    checked = {}
    for source in places:
        receipts = read(source / "movies.json")
        for tag, plan in read(source / "plans.json")["plans"].items():
            info = receipts[tag]
            file = Path(info["path"])
            if file not in checked:
                checked[file] = file_digest(file)
            if checked[file] != info["sha256"]:
                raise ValueError("Changed video")
            exact = read(file.with_suffix(".mp4.json"))["plan"] if code == "P05" else plan
            key = task.base.physical(plan)
            if key != task.base.physical(exact):
                raise ValueError("Archived cuts changed")
            plans.setdefault(key, exact)
            movies.setdefault(key, info)
    index = folder / "reuse"
    save(index / "plans.json", dict(plans=plans))
    save(index / "movies.json", movies)
    return index, plans


def export(code):
    folder, plans = delivery(code, select(code))
    index, prior = archive(code, folder)
    requested = {k: prior.get(task.base.physical(p), p) for k, p in plans.items()}
    print(code, len(set(map(task.base.physical, plans.values())) - prior.keys()), "new movies", flush=True)
    task.base.story_choice.export(code, task.base.pilot.inputs(code)[0], requested, folder, reuse=[index])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("select", "export"))
    cli.add_argument("code", choices=task.prev.CODES)
    args = cli.parse_args()
    (select if args.mode == "select" else export)(args.code)
