"""Budget-matched P01 checks for redundant prerequisites in a generated editing brief."""

import argparse
import copy
import time
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_restart as old

eq = old.eq
ROOT = old.ROOT.parent / "factor"
PROTOCOL = Path(__file__).with_name("p01_factor_1221.md")
NEW = ("distance", "play", "both")
ALL = ("auto", "manual", *NEW)
BUDGETS = (23, 111)
VIEWS = ("core", "trail")
FILTER = "The action is a genuine eligible occurrence, not a replay or excluded kind."
LIVE = "This is the original live field-goal attempt, not a replay or a free throw. The attempt may go in or miss."


def modify(questions, rule):
    if rule not in NEW:
        raise ValueError("Invalid question variant")
    revised = copy.deepcopy(questions)
    for i in range(3):
        old_rim = revised[f"rim{i}"]
        live = revised[f"live{i}"]
        if old_rim["instructions"].count("a made live-ball") != 1 or not live["instructions"].endswith(
            FILTER
        ):
            raise ValueError("Question no longer matches stored template")
        if rule in ("distance", "both"):
            old_rim["instructions"] = old_rim["instructions"].replace("a made live-ball", "a live-ball")
        if rule in ("play", "both"):
            live["instructions"] = live["instructions"].removesuffix(FILTER) + LIVE
    return revised


def shortlist(bank, amount):
    if type(amount) is not int or not 0 < amount <= len(bank) - 2:
        raise ValueError("Invalid number of playable candidates")
    return sorted(
        range(1, len(bank) - 1), key=lambda i: (-min(eq.margin(bank[i][q]) for q in ("live", "rim")), i)
    )[:amount]


def request(record, goal, prompt):
    return eq.local.state(dict(goal=goal), record["asr"], record["frames"]), record["frames"], prompt


def prepare():
    src, obs, banks, meta, _ = old.prepare()
    cfg = read(eq.rev.ROOTS["auto"] / "inputs.json")
    if not cfg.get("generation") or list(cfg["questions"]) != cfg["order"]:
        raise ValueError("Unverified auto branch")
    cache = Cache(False)
    initial = read(eq.rev.ROOTS["auto"] / "scores.json")["rows"]
    if [api.request_key(cache.tag, *request(row, cfg["goal"], cfg["questions"])) for row in obs] != [
        r["key"] for r in initial
    ]:
        raise ValueError("Changed base request")
    rows = {k: modify(cfg["questions"], k) for k in NEW}
    ids = {
        k: [api.request_key(cache.tag, *request(row, cfg["goal"], v)) for row in obs] for k, v in rows.items()
    }
    if len({item for group in ids.values() for item in group}) != 2178:
        raise ValueError("Request count differs")
    records = dict(
        questions=rows,
        keys=ids,
        goal=cfg["goal"],
        model=cache.tag,
        prior=digest(meta),
        protocol=file_digest(PROTOCOL),
        code=file_digest(__file__),
        source=meta["source"],
    )
    save(ROOT / "inputs.json", records)
    print("verified 2,178 requests", flush=True)
    return src, obs, banks, records, meta


def timecheck(last):
    eq.arms.check_time()
    if time.monotonic() - last > 6:
        old.check_resource()
        return time.monotonic()
    return last


def first(cache, obs, banks, seal, meta):
    runs = {}
    last = 0
    spec = {k: (None, p) for k, p in banks["auto"][0].items()}
    for rule in NEW:
        stamps = []
        answers = []
        for i, row in enumerate(obs):
            last = timecheck(last)
            args = request(row, seal["goal"], seal["questions"][rule])
            result, stamp = api.call(cache, *args)
            if list(result) != list(args[2]) or stamp["key"] != seal["keys"][rule][i]:
                raise ValueError("Wrong candidate order")
            stamps.append(stamp)
            answers.append(old.pilot.combine(result, spec))
            if i % 100 == 0:
                print(rule, i + 1, len(obs), cache.added, flush=True)
        banks[rule] = answers
        runs[rule] = dict(rows=answers, cost=trace_summary(stamps))
        save(ROOT / (rule + ".json"), dict(inputs=digest(seal), response=runs[rule]))
    selected = {k: {str(n): shortlist(banks[k], n) for n in BUDGETS} for k in ALL}
    for k, ids in meta["groups"].items():
        if sorted(selected[k][str(len(ids))]) != ids:
            raise ValueError("Old active group differs")
    ids = sorted({i for k in ALL for i in selected[k][str(max(BUDGETS))]})
    ids_per_view = {}
    for v in VIEWS:
        ids_per_view[v] = {
            str(i): api.request_key(cache.tag, *old.flank.observe(obs, i, v), meta["tasks"]["result"])
            for i in ids
        }
    controls = read(old.ROOT / "answers.json")
    grid = dict(
        inputs=digest(seal),
        banks=banks,
        selected=selected,
        keys=ids_per_view,
        previous=digest(controls),
        costs={k: v["cost"] for k, v in runs.items()},
    )
    save(ROOT / "gates.json", grid)
    print("follow up", len(ids), flush=True)
    return grid, controls


def follow(cache, grid, obs, meta, controls):
    out = {}
    last = 0
    for view, keys in grid["keys"].items():
        old_rows = controls["runs"]["result_" + view]["table"]
        table = {}
        stamps = []
        for k, key in keys.items():
            last = timecheck(last)
            args = (*old.flank.observe(obs, int(k), view), meta["tasks"]["result"])
            res, stamp = api.call(cache, *args)
            if stamp["key"] != key or list(res) != list(args[2]):
                raise ValueError("Different follow-up")
            stamps.append(stamp)
            table[k] = dict(key=key, p=old.pilot.combine(res, old.QUESTIONS["result"])["outcome"])
            if k in old_rows and old_rows[k] != table[k]:
                raise ValueError("Archived decision changed")
        out[view] = dict(table=table, cost=trace_summary(stamps))
        print(view, "new including earlier", cache.added, flush=True)
    if cache.added > 2178 + 2 * len(ALL) * max(BUDGETS):
        raise ValueError("Too many new requests")
    save(ROOT / "answers.json", dict(gates=digest(grid), runs=out))


def locked():
    seal = read(ROOT / "inputs.json")
    gates = read(ROOT / "gates.json")
    results = read(ROOT / "answers.json")
    if (
        seal["code"] != file_digest(__file__)
        or seal["protocol"] != file_digest(PROTOCOL)
        or seal["prior"] != digest(read(old.ROOT / "inputs.json"))
        or gates["inputs"] != digest(seal)
        or seal["model"] != Cache(False).tag
        or results["gates"] != digest(gates)
        or gates["previous"] != digest(read(old.ROOT / "answers.json"))
    ):
        raise ValueError("Different provenance")
    for k in ALL:
        if gates["selected"][k] != {str(n): shortlist(gates["banks"][k], n) for n in BUDGETS}:
            raise ValueError("Changed gate")
        if k in NEW and gates["banks"][k] != read(ROOT / (k + ".json"))["response"]["rows"]:
            raise ValueError("Changed decision")
    for v in VIEWS:
        if {k: x["key"] for k, x in results["runs"][v]["table"].items()} != gates["keys"][v]:
            raise ValueError("Mismatched views")
    return seal, gates, results


def run(mode):
    _, obs, banks, seal, meta = prepare()
    if mode == "prepare":
        return
    if mode == "measure":
        old.check_resource()
        old.verify_device()
    cache = Cache(mode == "measure")
    if cache.tag != seal["model"]:
        raise RuntimeError("Runtime changed")
    grid, controls = first(cache, obs, banks, seal, meta)
    follow(cache, grid, obs, meta, controls)
    if mode == "replay" and cache.added:
        raise RuntimeError("Unexpected inference")
    locked()
    print("total new", cache.added)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "measure", "replay"))
    run(parser.parse_args().action)
