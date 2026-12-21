"""Use the first pass to schedule a second decision, and control for the restricted set."""

import argparse
import time
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_factor_plan as previous

job = previous.job
old = job.old
eq = job.eq
ROOT = job.ROOT.parent / "handoff"
PROTOCOL = Path(__file__).with_name("p01_handoff_1221.md")
SEEDS = ("auto", "manual")
ARMS = ("original", "same_pool", "outcome", "complete", "split")
SPECS = {
    "complete": {
        "outcome": (
            "Should this specific attempt be included in the requested reel of made shots at the rim? Choose only for a release in TARGET. Follow that same attempt to its result. Count only the final make on a putback sequence.",
            dict(
                yes="Yes. A layup, dunk, close shot or putback from near the rim in live play goes in and counts.",
                no="No. There is no such release, it is a long shot, a free throw or replay, or this particular attempt misses or does not count.",
                unclear="The release, distance, live status or result of this specific attempt cannot be established.",
            ),
        )
    },
    "attempt": {
        "outcome": (
            "Where does the shooter release the ball during actual play in TARGET? Judge the type and release location even when the result is not clear.",
            dict(
                yes="A live layup, dunk, close-range shot at the rim or putback is released here, made or missed.",
                no="A shot from further out, a free throw, a replay, or no live field-goal attempt is released here.",
                unclear="The release, its location or whether the play is live is unclear.",
            ),
        )
    },
}


def prepare():
    old.check_resource()
    source, obs, _, historical, _ = old.prepare()
    prev = previous.frozen()
    initial, grid, answers = job.locked()
    if digest(historical) != initial["prior"] or file_digest(source) != prev["source"]:
        raise ValueError("Prior footage changed")
    selected = {k: grid["selected"][k]["111"] for k in SEEDS}
    indices = sorted(set().union(*selected.values()))
    if len(indices) != 138 or any(len(set(seq)) != 111 for seq in selected.values()):
        raise ValueError("Changed first pass")
    questions = {k: old.pilot.tasks(q) for k, q in SPECS.items()}
    cache = Cache(False)
    inputs = {str(i): old.flank.observe(obs, i, "trail") for i in indices}
    keys = {k: {} for k in questions}
    for label, (state, pics) in inputs.items():
        control = api.request_key(cache.tag, state, pics, historical["tasks"]["result"])
        if answers["runs"]["trail"]["table"][label]["key"] != control:
            raise ValueError("Changed inputs to the outcome question")
        for k, q in questions.items():
            keys[k][label] = api.request_key(cache.tag, state, pics, q)
    if len({key for v in keys.values() for key in v.values()}) != 276:
        raise ValueError("Different forward budget")
    seal = dict(
        code=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        prior=digest(prev),
        source=prev["source"],
        model=cache.tag,
        questions=questions,
        keys=keys,
        selected=selected,
    )
    save(ROOT / "inputs.json", seal)
    print("controls verified", len(inputs), "windows", flush=True)
    return seal, inputs


def collect(seal, inputs, measure):
    if measure:
        old.check_resource()
        old.verify_device()
    cache = Cache(measure)
    if cache.tag != seal["model"]:
        raise ValueError("Changed model")
    runs = {}
    last = time.monotonic()
    for k, spec in SPECS.items():
        table = {}
        stamps = []
        for n, (i, (state, images)) in enumerate(inputs.items()):
            last = job.timecheck(last)
            tasks = seal["questions"][k]
            ans, trace = api.call(cache, state, images, tasks)
            if trace["key"] != seal["keys"][k][i] or list(ans) != list(tasks):
                raise ValueError("Question order mismatch")
            table[i] = dict(key=trace["key"], p=old.pilot.combine(ans, spec)["outcome"])
            stamps.append(trace)
            if n % 40 == 0:
                print(k, n + 1, len(inputs), cache.added, flush=True)
        runs[k] = dict(table=table, cost=trace_summary(stamps))
        save(ROOT / (k + ".json"), dict(inputs=digest(seal), record=runs[k]))
    if cache.added > 276 or not measure and cache.added:
        raise ValueError("Extra requests")
    save(ROOT / "answers.json", dict(inputs=digest(seal), runs=runs))
    print("new", cache.added, flush=True)


def locked():
    seal = read(ROOT / "inputs.json")
    payload = read(ROOT / "answers.json")
    if (
        payload["inputs"] != digest(seal)
        or seal["code"] != file_digest(__file__)
        or seal["protocol"] != file_digest(PROTOCOL)
        or seal["prior"] != digest(previous.frozen())
        or seal["model"] != Cache(False).tag
    ):
        raise ValueError("Mismatched question responses")
    for name in SPECS:
        output = payload["runs"][name]
        if {k: v["key"] for k, v in output["table"].items()} != seal["keys"][name] or read(
            ROOT / (name + ".json")
        ) != dict(inputs=digest(seal), record=output):
            raise ValueError("Changed answers")
    return seal, payload


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "measure", "replay"))
    mode = parser.parse_args().mode
    meta, inputs = prepare()
    if mode != "prepare":
        collect(meta, inputs, mode == "measure")
        locked()
