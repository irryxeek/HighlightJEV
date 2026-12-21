"""Balance choice rotations against readout position, holding every visual input fixed."""

import argparse
from pathlib import Path
from statistics import mean

from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_attribution, p01_flanks, p01_lead, p01_veto, pilot
from . import recheck_p01 as re
from .local_p01_arms import BASE, allow, check_time

ROOT = p01_flanks.ROOT.parent / "position"
PROTOCOL = Path(__file__).with_name("p01_position_1220.md")
ORDERS = {"abc": (0, 1, 2), "bca": (1, 2, 0), "cab": (2, 0, 1), "a": (0,), "b": (1,), "c": (2,)}
BATCH = ("abc", "bca", "cab")
SOLO = ("a", "b", "c")


def questions(arm):
    source = pilot.tasks(re.SPEC)
    return {f"outcome{j}": source[f"outcome{i}"] for j, i in enumerate(ORDERS[arm])}


def average(items):
    if not items:
        raise ValueError("No answers")
    for x in items:
        allow(x)
    return {k: sum(x[k] for x in items) / len(items) for k in ("yes", "no", "unclear")}


def collect(measure):
    check_time()
    cache = Cache(measure)
    _, obs, obs_key, *_ = re.prepare(cache)
    old = read(re.DEST / "inputs.json")
    bank = read(p01_flanks.ROOT / "answers.json")
    setup = read(p01_flanks.ROOT / "inputs.json")
    if (
        digest(old) != setup["original"]
        or bank["inputs"] != digest(setup)
        or obs_key != old["observations"]
        or old["questions"] != questions("abc")
        or old["model"] != cache.model
    ):
        raise ValueError("Wrong cohort or model")
    ids = sorted(map(int, bank["table"]))
    if len(ids) != 89:
        raise ValueError("Expected 89 targets")
    lock = dict(
        inputs=digest(bank),
        protocol=file_digest(PROTOCOL),
        orders={k: list(v) for k, v in ORDERS.items()},
        model=cache.model,
    )
    save(ROOT / "inputs.json", lock)
    table = {}
    for j, i in enumerate(ids):
        check_time()
        state, frames = p01_lead.observe(obs, i, "context")
        results = {}
        # Rotate the collection order of the five new requests as well.
        cycle = list(ORDERS)[1:]
        for arm in ["abc"] + cycle[j % 5 :] + cycle[: j % 5]:
            qs = questions(arm)
            base = bank["table"][str(i)]["real"]
            if arm == "abc":
                key = api.request_key(cache.tag, state, frames, qs)
                if key != base["key"] or not (api.ROOT / "raw" / (key + ".json")).is_file():
                    raise ValueError("Refusing to rerun the original requests")
            answers, tr = api.call(cache, state, frames, qs)
            seq = [answers[k]["probabilities"] for k in qs]
            if arm == "abc" and average(seq) != base["p"]:
                raise ValueError("Archived decision changed")
            results[arm] = dict(key=tr["key"], seq=seq, cost=tr["cost"])
        if len({r["key"] for r in results.values()}) != 6:
            raise ValueError("Cache key order collision")
        table[str(i)] = results
        if j % 10 == 0:
            print("processed", j + 1, "new calls", cache.added, flush=True)
    save(ROOT / "answers.json", dict(inputs=digest(lock), table=table))
    print("new model calls", cache.added, flush=True)


def matrix(data):
    grid = [[None] * 3 for _ in range(3)]
    for arm in BATCH:
        for j, (i, p) in enumerate(zip(ORDERS[arm], data[arm]["seq"], strict=True)):
            allow(p)
            grid[i][j] = p
    if any(p is None for line in grid for p in line):
        raise ValueError("Incomplete square")
    return grid


def policies(data):
    out = {k: average(data[k]["seq"]) for k in BATCH}
    out["nine"] = average([p for k in BATCH for p in data[k]["seq"]])
    out["solo"] = average([data[k]["seq"][0] for k in SOLO])
    return out


def describe(table):
    grids = {k: matrix(r) for k, r in table.items()}
    rules = {k: policies(r) for k, r in table.items()}

    def ranges(g):
        values = [average(row)["yes"] for row in g]
        return max(values) - min(values)

    def stats(rows):
        return dict(yes=mean(x["yes"] for x in rows), accepted=sum(allow(x) for x in rows))

    return dict(
        n=len(grids),
        cells=[[stats([g[i][j] for g in grids.values()]) for j in range(3)] for i in range(3)],
        solo=[stats([r[t]["seq"][0] for r in table.values()]) for t in SOLO],
        option_range=mean(ranges(g) for g in grids.values()),
        slot_range=mean(ranges(list(zip(*g, strict=True))) for g in grids.values()),
        first_solo_mae=mean(
            abs(g[i][0]["yes"] - table[k][t]["seq"][0]["yes"])
            for k, g in grids.items()
            for i, t in enumerate(SOLO)
        ),
        abc_solo_mae=mean(abs(d["abc"]["yes"] - d["solo"]["yes"]) for d in rules.values()),
        abc_nine_mae=mean(abs(d["abc"]["yes"] - d["nine"]["yes"]) for d in rules.values()),
    )


def audit():
    check_time()
    setup = read(ROOT / "inputs.json")
    ans = read(ROOT / "answers.json")
    gate = read(p01_veto.ROOT / "inputs.json")
    old = read(re.DEST / "inputs.json")
    proof = read(p01_flanks.ROOT / "diagnosis.json")
    ref = BASE / "reference/strict.json"
    if (
        setup["protocol"] != file_digest(PROTOCOL)
        or ans["inputs"] != digest(setup)
        or proof["reference"] != file_digest(ref)
        or proof["input"] != setup["inputs"]
        or gate["previous"] != digest(old)
        or setup["orders"] != {k: list(v) for k, v in ORDERS.items()}
    ):
        raise ValueError("Unexpected decisions, inputs or reference")
    table = {int(k): r for k, r in ans["table"].items()}
    timing = {
        tag: {
            measure: mean(
                sum(row[k]["cost"][measure] for k in names) for i, row in table.items() if i != min(table)
            )
            for measure in ("forward_s", "elapsed_s", "input_tokens", "visual_tokens")
        }
        for tag, names in [*((k, [k]) for k in BATCH), ("solo", SOLO)]
    }
    print("mean for 88", timing)
    report = {}
    for group, folder in re.ROOTS.items():
        indices = gate["groups"][group]["uncertain"]
        data = {i: table[i] for i in indices}
        overview = describe(data)
        rows = read(folder / "scores.json")["rows"]
        if digest(rows) != old["banks"][group]:
            raise ValueError("Earlier cohort changed")
        shots = p01_attribution.origin(rows, read(ref)["events"])
        views = {k: {i: policies(x)[k] for i, x in data.items()} for k in (*BATCH, "nine", "solo")}
        n = {"manual": 8, "auto": 3}[group]
        results = {}
        for arm, probs in views.items():
            selected = p01_lead.rank([], indices, probs, n)
            shared = set(proof["results"][group]["real"]["selected"]) & set(selected)
            if arm == "abc" and len(shared) != n:
                raise ValueError("Old ranking changed")
            results[arm] = dict(
                selected=selected,
                shared=len(shared),
                accepted=sum(allow(p) for p in probs.values()),
                hit=[shots[i]["event"] for i in selected if i in shots],
            )
        report[group] = dict(overview=overview, results=results)
        print(group, overview, results)
    save(
        ROOT / "diagnosis.json",
        dict(
            inputs=digest(ans),
            official=False,
            scope="within-request sensitivity",
            reference=file_digest(ref),
            timing=timing,
            results=report,
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["measure", "replay", "audit"])
    args = parser.parse_args()
    if args.mode == "audit":
        audit()
    else:
        collect(args.mode == "measure")
