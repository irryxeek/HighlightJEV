"""P05 decision decomposition with immutable evidence and no access to answer annotations."""

import argparse
import time
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_isolation_plan as trial

source = trial.job
earlier = source.job
ctx = source.ctx
ROOT = ctx.ROOT.parent / "story_alone"
PROTOCOL = Path(__file__).with_name("story_alone_1221.md")
TOPICS = trial.TOPICS
FAMILIES = trial.FAMILIES


def subset(prompt, keep):
    if len(set(keep)) != len(keep) or not keep or set(keep) - set(TOPICS):
        raise ValueError("Unknown or repeated chapter")
    keys = {k + str(i) for k in keep for i in range(3)}
    questions = {k: v for k, v in prompt["questions"].items() if k in keys}
    if set(questions) != keys:
        raise ValueError("Missing an original question")
    return dict(goal=prompt["goal"], questions=questions)


def assemble(prompts):
    output = {}
    for family in FAMILIES:
        full = prompts[family]
        reverse = prompts[family + "_reverse"]
        if full != reverse:
            raise ValueError("Different question text or goal")
        for origin, step in ((full, ""), (reverse, "_reverse")):
            view = subset(origin, TOPICS)
            order = TOPICS if not step else TOPICS[::-1]
            if list(view["questions"]) != [k + str(i) for i in range(3) for k in order]:
                raise ValueError("Changed topic order")
            output[family + step] = view
        for k in TOPICS:
            output[family + "_" + k] = subset(full, (k,))
    return output


def prepare():
    ctx.check_resource()
    source.locked()
    originals = trial.old_runs()
    prior = read(source.ROOT / "inputs.json")
    cache = Cache(False)
    if cache.tag != source.QuestionCache(False).original_tag:
        raise RuntimeError("Different base model")
    state = earlier.span.locked()[1]
    records = state["records"]
    for name, prompt in prior["prompts"].items():
        ids = [api.request_key(cache.tag, *earlier.request(row, prompt)) for row in records]
        if ids != [r["key"] for r in originals[name]["rows"]]:
            raise ValueError("Original evidence changed")
    prompts = assemble(prior["prompts"])
    keys = {
        k: [api.request_key(cache.tag, *earlier.request(row, v)) for row in records]
        for k, v in prompts.items()
    }
    if len({s for ids in keys.values() for s in ids}) != 2280:
        raise ValueError("Mismatched request budget")
    seal = dict(
        previous=digest(prior),
        source=digest(state),
        model=cache.tag,
        logic=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        prompts=prompts,
        keys=keys,
    )
    save(ROOT / "inputs.json", seal)
    print("Verified", len(keys), "groups of", len(records), flush=True)
    return seal, records, originals["manual"]["rows"][0]["scores"]


def run(mode):
    seal, records, fields = prepare()
    if mode == "prepare":
        return
    if mode == "measure":
        ctx.check_resource()
        ctx.verify_device()
    cache = Cache(mode == "measure")
    if cache.tag != seal["model"]:
        raise ValueError("Wrong cache")
    sessions = {}
    last = 0.0
    for name, prompt in seal["prompts"].items():
        spec = {k: (None, fields[k]) for k in TOPICS if k + "0" in prompt["questions"]}
        rows = []
        stamps = []
        for i, row in enumerate(records):
            ctx.check_time()
            if time.monotonic() - last > 6:
                ctx.check_resource()
                last = time.monotonic()
            args = earlier.request(row, prompt)
            result, stamp = api.call(cache, *args)
            if stamp["key"] != seal["keys"][name][i] or list(result) != list(args[2]):
                raise ValueError("Request not as planned")
            rows.append(dict(index=i, key=stamp["key"], scores=ctx.pilot.combine(result, spec)))
            stamps.append(stamp)
            if i % 75 == 0:
                print(name, i + 1, len(records), cache.added, flush=True)
        sessions[name] = dict(rows=rows, cost=trace_summary(stamps))
        save(ROOT / (name + ".json"), dict(response=sessions[name], inputs=digest(seal)))
    if cache.added > 2280 or mode == "replay" and cache.added:
        raise ValueError("Unexpected inference")
    save(ROOT / "answers.json", dict(runs=sessions, inputs=digest(seal)))
    print("new", cache.added, flush=True)


def locked():
    seal = read(ROOT / "inputs.json")
    session = read(ROOT / "answers.json")
    if (
        seal["previous"] != digest(read(source.ROOT / "inputs.json"))
        or seal["source"] != digest(earlier.span.locked()[1])
        or seal["model"] != Cache(False).tag
        or seal["logic"] != file_digest(__file__)
        or seal["protocol"] != file_digest(PROTOCOL)
        or session["inputs"] != digest(seal)
        or set(session["runs"]) != set(seal["keys"])
    ):
        raise ValueError("Mismatch in question panel")
    for name, expected in seal["keys"].items():
        r = session["runs"][name]
        if (
            read(ROOT / (name + ".json")) != dict(response=r, inputs=digest(seal))
            or [row["key"] for row in r["rows"]] != expected
        ):
            raise ValueError("Unexpected response")
    return session["runs"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "measure", "replay"))
    mode = parser.parse_args().mode
    run(mode)
    if mode != "prepare":
        locked()
