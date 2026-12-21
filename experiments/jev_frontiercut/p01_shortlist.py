"""Budget first-pass filters separately from one decisive second question on a complete local source."""

import argparse
import time
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_handoff as prior
from . import p01_handoff_plan as edits

old = prior.old
base = prior.job
eq = prior.eq
ROOT = prior.ROOT.parent / "shortlist"
PROTOCOL = Path(__file__).with_name("p01_shortlist_1221.md")
SPECS = {"outcome": old.QUESTIONS["result"], "complete": prior.SPECS["complete"]}
ALL = ("all", "generic", "auto_single", "manual_single", "auto", "manual")


def prepare():
    source, obs, _, original, _ = old.prepare()
    hand, results = prior.locked()
    _, _, factor = base.locked()
    oldchecks = edits.frozen()
    earlier = read(eq.ROOT / "plans.json")["scores"]
    active = list(range(1, len(obs) - 1))
    selected = dict(all=active)
    for k in ("generic", "auto_single", "manual_single"):
        values = earlier[k]
        if len(values) != len(obs):
            raise ValueError("Different timeline")
        selected[k] = sorted(active, key=lambda i: (-values[i], i))[:111]
    selected.update(hand["selected"])
    if (
        list(selected) != list(ALL)
        or len(active) != 724
        or any(len(set(selected[k])) != 111 for k in ALL[1:])
    ):
        raise ValueError("Original footage or first pass changed")
    inputs = {str(i): old.flank.observe(obs, i, "trail") for i in active}
    tasks = {k: old.pilot.tasks(q) for k, q in SPECS.items()}
    if tasks["outcome"] != original["tasks"]["result"] or tasks["complete"] != hand["questions"]["complete"]:
        raise ValueError("Prompt mismatch")
    stored = {"outcome": factor["runs"]["trail"]["table"], "complete": results["runs"]["complete"]["table"]}
    cache = Cache(False)
    keys = {
        k: {i: api.request_key(cache.tag, state, frames, spec) for i, (state, frames) in inputs.items()}
        for k, spec in tasks.items()
    }
    if len({value for table in keys.values() for value in table.values()}) != 2 * len(active):
        raise ValueError("Collapsed duplicate requests")
    for k, known in stored.items():
        if not all(keys[k][n] == record["key"] for n, record in known.items()):
            raise ValueError("Old evidence mismatch")
    seal = dict(
        code=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        base=digest(oldchecks),
        source=file_digest(source),
        model=cache.tag,
        keys=keys,
        questions=tasks,
        selected=selected,
        known=digest(stored),
    )
    save(ROOT / "inputs.json", seal)
    print("verified", len(active), "eligible", sum(len(x) for x in stored.values()), "existing", flush=True)
    return seal, inputs, stored


def collect(seal, inputs, stored, run):
    if run:
        old.check_resource()
        old.verify_device()
    cache = Cache(run)
    if cache.tag != seal["model"]:
        raise ValueError("Model changed")
    last = time.monotonic()
    out = {}
    for name, spec in SPECS.items():
        tasks = seal["questions"][name]
        table = {}
        stamps = {}
        for j, (idx, (state, frames)) in enumerate(inputs.items()):
            last = base.timecheck(last)
            ans, trace = api.call(cache, state, frames, tasks)
            if trace["key"] != seal["keys"][name][idx] or list(ans) != list(tasks):
                raise ValueError("Different task or inputs")
            row = dict(key=trace["key"], p=old.pilot.combine(ans, spec)["outcome"])
            if idx in stored[name] and row != stored[name][idx]:
                raise ValueError("Old answers changed")
            stamps[idx] = trace
            table[idx] = row
            if j % 90 == 0:
                print(name, j + 1, "/ 724, new", cache.added, flush=True)
        costs = {
            tag: trace_summary([stamps[str(i)] for i in selected])
            for tag, selected in seal["selected"].items()
        }
        out[name] = dict(table=table, cost=costs)
        save(ROOT / (name + ".json"), dict(inputs=digest(seal), run=out[name]))
    if cache.added > 1448 - sum(len(x) for x in stored.values()) or not run and cache.added:
        raise ValueError("Unbudgeted requests")
    save(ROOT / "answers.json", dict(inputs=digest(seal), runs=out))
    print("new", cache.added, flush=True)


def locked():
    seal = read(ROOT / "inputs.json")
    payload = read(ROOT / "answers.json")
    if (
        seal["code"] != file_digest(__file__)
        or seal["protocol"] != file_digest(PROTOCOL)
        or payload["inputs"] != digest(seal)
        or seal["base"] != digest(edits.frozen())
        or seal["model"] != Cache(False).tag
        or set(payload["runs"]) != set(SPECS)
    ):
        raise ValueError("Different registered topics")
    for name, data in payload["runs"].items():
        if {n: r["key"] for n, r in data["table"].items()} != seal["keys"][name] or read(
            ROOT / (name + ".json")
        ) != dict(inputs=digest(seal), run=data):
            raise ValueError("Inputs or outputs changed")
    return seal, payload


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mode", choices=("prepare", "measure", "replay"))
    mode = ap.parse_args().mode
    work = prepare()
    if mode != "prepare":
        collect(*work, mode == "measure")
        locked()
