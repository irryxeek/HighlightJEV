"""Follow the registered quote-boundary experiment on all candidates, with no quotes sent."""

import argparse
import time
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_context as ctx
from . import story_quote as quote

ROOT = ctx.ROOT.parent / "story_marked"
PROTOCOL = Path(__file__).with_name("story_marked_1221.md")


def condition():
    decision = read(quote.ROOT / "decision.json")
    if decision["registered_next"] is not True or set(decision["review"]) != set(ctx.base.CODES):
        raise ValueError("Predeclared transfer condition missing")
    for code, expected in decision["review"].items():
        review = read(quote.ROOT / code / "review.json")
        if digest(review) != expected or not review["proceed"]:
            raise ValueError("Different quote evidence")
    return digest(decision)


def build(cache, source, obs, family, i):
    frames = obs[i]["frames"]
    speech = source["rows"][i]["quoted"]["long"]
    goal = source["goals"][family]
    questions = source["questions"][family]
    old = quote.state(goal, speech, frames, "original")
    if api.request_key(cache.tag, old, frames, questions) != source["requests"][family + "_long"][i]:
        raise ValueError("Different control")
    marked = quote.state(goal, speech, frames, "marked")
    return marked, frames, questions


def prepare(code):
    gate = condition()
    source, obs, _, specs = ctx.prepare(code)
    cache = Cache(False)
    requests = {
        f: [api.request_key(cache.tag, *build(cache, source, obs, f, i)) for i in range(len(obs))]
        for f in ctx.FAMILIES
    }
    if any(set(ids).intersection(source["requests"][k + "_long"]) for k, ids in requests.items()):
        raise ValueError("Same message in two conditions")
    record = dict(
        code=code, source=digest(source), decision=gate, requests=requests,
        implementation=file_digest(__file__), protocol=file_digest(PROTOCOL),
        builder=file_digest(quote.__file__),
    )
    save(ROOT / code / "inputs.json", record)
    print(code, "candidates", len(obs), "requests", sum(map(len, requests.values())), flush=True)
    return record, source, obs, specs


def collect(cache, data):
    record, source, obs, specs = data
    code = record["code"]
    reports = {}
    last = 0.0
    for f, ids in record["requests"].items():
        rows, costs = [], []
        for i, key in enumerate(ids):
            ctx.check_time()
            if time.monotonic() - last > 6:
                ctx.check_resource()
                last = time.monotonic()
            args = build(cache, source, obs, f, i)
            ans, cost = api.call(cache, *args)
            if cost["key"] != key or list(ans) != list(args[2]):
                raise ValueError("Changed response or question order")
            rows.append(dict(index=i, scores=ctx.pilot.combine(ans, specs[f]), key=key))
            costs.append(cost)
            if i % 50 == 0:
                print(code, f, i + 1, len(obs), "new", cache.added, flush=True)
        reports[f] = dict(cost=trace_summary(costs), rows=rows)
    bundle = dict(runs=reports, inputs=digest(record))
    save(ROOT / code / "answers.json", bundle)
    return digest(bundle)


def main(mode):
    ctx.check_resource()
    jobs = {c: prepare(c) for c in ctx.base.CODES}
    if mode == "prepare":
        return
    if mode == "measure":
        ctx.check_resource()
        ctx.verify_device()
    cache = Cache(mode == "measure")
    answers = {c: collect(cache, x) for c, x in jobs.items()}
    if cache.added > 843 or (mode == "replay" and cache.added):
        raise ValueError("Unexpected request count")
    save(ROOT / "answers.json", answers)
    print("new", cache.added, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepare", "replay", "measure"])
    main(parser.parse_args().mode)
