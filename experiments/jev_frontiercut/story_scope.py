"""Two predeclared speech ranges for the same split-format decision requests."""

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
from . import story_marked as marked
from . import story_quote as quote
from . import story_transfer_plan as grid

PROTOCOL = Path(__file__).with_name("story_scope_1221.md")
MODES = ("brief", "only")


def speech(row, mode):
    short = row["quoted"]["short"]
    if mode == "brief":
        return dict(short)
    if mode == "only":
        return dict(before="", inside=short["inside"], after="")
    raise ValueError("Unknown speech condition")


class Job:
    def __init__(self, label):
        if label not in MODES:
            raise ValueError("Bad speech range")
        self.label = label
        self.ROOT = ctx.ROOT.parent / ("story_scope_" + label)
        self.PROTOCOL = PROTOCOL
        self.__file__ = __file__

    def build(self, cache, source, obs, family, i):
        _, frames, questions = marked.build(cache, source, obs, family, i)
        row = source["rows"][i]
        if row["quoted"]["short"]["inside"] != row["quoted"]["long"]["inside"]:
            raise ValueError("Target words changed")
        goal = source["goals"][family]
        signed = quote.state(goal, speech(row, self.label), frames, "marked")
        return signed, frames, questions

    def prepare(self, code):
        source, obs, _, specs = ctx.prepare(code)
        cache = Cache(False)
        requests = {
            f: [api.request_key(cache.tag, *self.build(cache, source, obs, f, i)) for i in range(len(obs))]
            for f in ctx.FAMILIES
        }
        previous = read(marked.ROOT / code / "inputs.json")
        if previous["source"] != digest(source) or previous["builder"] != file_digest(quote.__file__):
            raise ValueError("Changed marked format")
        record = dict(
            code=code,
            label=self.label,
            requests=requests,
            source=digest(source),
            original=digest(previous),
            implementation=file_digest(__file__),
            protocol=file_digest(PROTOCOL),
            controls=digest(grid.locked("marked")),
        )
        save(self.ROOT / code / "inputs.json", record)
        print(code, self.label, sum(map(len, requests.values())), flush=True)
        return record, source, obs, specs

    def collect(self, cache, data):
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
                args = self.build(cache, source, obs, f, i)
                ans, cost = api.call(cache, *args)
                if cost["key"] != key or list(ans) != list(args[2]):
                    raise ValueError("Different question or data")
                rows.append(dict(index=i, scores=ctx.pilot.combine(ans, specs[f]), key=key))
                costs.append(cost)
                if i % 50 == 0:
                    print(self.label, code, f, i + 1, len(obs), cache.added, flush=True)
            reports[f] = dict(rows=rows, cost=trace_summary(costs))
        bundle = dict(runs=reports, inputs=digest(record))
        save(self.ROOT / code / "answers.json", bundle)
        return digest(bundle)


SCOPES = {m: Job(m) for m in MODES}
grid.JOBS.update(SCOPES)


def run(mode):
    ctx.check_resource()
    jobs = {(s, c): j.prepare(c) for s, j in SCOPES.items() for c in ctx.base.CODES}
    if mode == "prepare":
        all_keys = [x for r, *_ in jobs.values() for ks in r["requests"].values() for x in ks]
        print("unique", len(set(all_keys)), "total", len(all_keys))
        return
    if mode == "measure":
        ctx.check_resource()
        ctx.verify_device()
    cache = Cache(mode == "measure")
    for label, job in SCOPES.items():
        total = cache.added
        data = {c: job.collect(cache, jobs[label, c]) for c in ctx.base.CODES}
        if cache.added - total > 843 or mode == "replay" and cache.added:
            raise ValueError("Bad request budget")
        save(job.ROOT / "answers.json", data)
        print(label, "new", cache.added - total, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepare", "measure", "replay", "plan"])
    arg = parser.parse_args()
    if arg.mode == "plan":
        for label in MODES:
            for c in ctx.base.CODES:
                grid.make(label, c)
            grid.locked(label, seal=True)
    else:
        run(arg.mode)
