"""Ask for first/second soundbite functions while preserving P05 question content and evidence."""

import argparse
import time
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_alone as base

ctx = base.ctx
ROOT = ctx.ROOT.parent / "story_roles"
PROTOCOL = Path(__file__).with_name("story_roles_1221.md")
JOBS = ("forward", "reverse")
ROLES = {
    "start": "This passage gives a first-time viewer the starting situation, problem or motivation needed to understand that topic.",
    "answer": "This passage develops that topic with a concrete action, example, result or qualification in the guest's own words.",
}
SLOTS = tuple((k, label) for k in base.TOPICS for label in ROLES)
FIELDS = tuple(k + "_" + label for k, label in SLOTS)


def prompt(origin, mode):
    if mode not in JOBS:
        raise ValueError("Unknown order")
    questions = {}
    order = SLOTS if mode == "forward" else SLOTS[::-1]
    for i in range(3):
        for k, label in order:
            src = origin["questions"][k + str(i)]
            text = src["instructions"]
            if not text.startswith("Does the evidence inside this excerpt support the following statement? "):
                raise ValueError("Different auto prompt")
            questions[k + "_" + label + str(i)] = dict(src, instructions=text + " " + ROLES[label])
    if len(questions) != 18:
        raise RuntimeError("Different number of questions")
    return dict(goal=origin["goal"], questions=questions)


def prepare():
    ctx.check_resource()
    base.locked()
    cache = Cache(False)
    old = read(base.ROOT / "inputs.json")
    rows = base.earlier.span.locked()[1]["records"]
    original = old["prompts"]["auto"]
    if [api.request_key(cache.tag, *base.earlier.request(row, original)) for row in rows] != old["keys"][
        "auto"
    ]:
        raise ValueError("Changed frame inputs")
    prompts = {name: prompt(original, name) for name in JOBS}
    if prompts["forward"] != prompts["reverse"]:
        raise ValueError("Not just order")
    keys = {
        k: [api.request_key(cache.tag, *base.earlier.request(row, v)) for row in rows]
        for k, v in prompts.items()
    }
    if len({a for values in keys.values() for a in values}) != 456:
        raise ValueError("Count or order collapse")
    metadata = dict(
        protocol=file_digest(PROTOCOL),
        implementation=file_digest(__file__),
        parent=digest(old),
        keys=keys,
        prompts=prompts,
        model=cache.tag,
        evidence=digest(rows),
    )
    save(ROOT / "inputs.json", metadata)
    print("456 requests verified", flush=True)
    return metadata, rows


def run(mode):
    spec, records = prepare()
    if mode == "prepare":
        return
    if mode == "measure":
        ctx.check_resource()
        ctx.verify_device()
    cache = Cache(mode == "measure")
    last = 0.0
    session = {}
    for name in JOBS:
        current = spec["prompts"][name]
        fields = {k: (None, current["questions"][k + "0"]["criteria"]) for k in FIELDS}
        stamps = []
        rows = []
        for i, row in enumerate(records):
            ctx.check_time()
            if time.monotonic() - last > 6:
                ctx.check_resource()
                last = time.monotonic()
            args = base.earlier.request(row, current)
            res, stamp = api.call(cache, *args)
            if list(res) != list(args[2]) or stamp["key"] != spec["keys"][name][i]:
                raise ValueError("Order mismatch")
            rows.append(dict(index=i, scores=ctx.pilot.combine(res, fields), key=stamp["key"]))
            stamps.append(stamp)
            if i % 50 == 0:
                print(name, i + 1, len(records), cache.added, flush=True)
        session[name] = dict(rows=rows, cost=trace_summary(stamps))
        save(ROOT / (name + ".json"), dict(inputs=digest(spec), run=session[name]))
    if cache.added > 456 or mode == "replay" and cache.added:
        raise RuntimeError("Out of budget")
    save(ROOT / "answers.json", dict(inputs=digest(spec), runs=session))
    print("new", cache.added, flush=True)


def locked():
    spec = read(ROOT / "inputs.json")
    session = read(ROOT / "answers.json")
    if (
        spec["protocol"] != file_digest(PROTOCOL)
        or spec["implementation"] != file_digest(__file__)
        or spec["parent"] != digest(read(base.ROOT / "inputs.json"))
        or spec["model"] != Cache(False).tag
        or spec["evidence"] != digest(base.earlier.span.locked()[1]["records"])
        or session["inputs"] != digest(spec)
    ):
        raise ValueError("Old evidence changed")
    for n in JOBS:
        rec = session["runs"][n]
        if [z["key"] for z in rec["rows"]] != spec["keys"][n] or read(ROOT / (n + ".json")) != dict(
            inputs=digest(spec), run=rec
        ):
            raise ValueError("Decision mismatch")
    return session["runs"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "measure", "replay"))
    mode = parser.parse_args().mode
    run(mode)
    if mode != "prepare":
        locked()
