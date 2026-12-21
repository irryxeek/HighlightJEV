"""Match transcript time to the displayed cut and keep the frame input fixed."""

import argparse
from collections import Counter

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_direct.slate import roster
from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit import witness as policy

from . import api
from .common import assess, freeze, ordered, picked
from .evidence import broadcast, prep
from .panels import BASE, IDS, ROOT


def context(words, cut):
    i = cut["start"] // 2
    text = [words[j] if 0 <= j < len(words) else None for j in range(i - 5, i + 10)]
    if text[5:10] != cut["lines"]:
        raise ValueError("Wrong clip")
    return text


def run(stage, measure):
    cache = Cache(measure)
    plans = {}
    records = {}
    counts = Counter()
    edits = Counter()
    calls = []
    for g in roster(stage):
        v = g["vid"]
        clips = prep(g)
        words = broadcast(g)
        ctx = {k: context(words, c) for k, c in clips.items()}
        ranks = {k: e["rank"] for k, e in ordered(g).items()}
        plans[v] = {}
        records[v] = {}
        for name in ("extended", "sync", "mismatch"):
            result = {}
            for j, k in enumerate(IDS):
                src = IDS[(j + 3) % 6] if name == "mismatch" else k
                state = policy.packet(g["sport"], clips[k], ctx[src], name != "sync")
                ans, tr = api.call(cache, state, clips[k]["frames"], policy.questions())
                result[k] = dict(**policy.resolve(ans), request=tr["key"], src=src)
                calls.append(tr)
                counts[name + "_" + result[k]["agreed"]] += 1
            records[v][name] = result
            for rule in ("agreed", "edit", "free"):
                sel = policy.choose(ranks, result, rule)
                if sel != policy.choose(
                    dict(reversed(list(ranks.items()))), dict(reversed(list(result.items()))), rule
                ):
                    raise ValueError("Depends on dictionary order")
                key = name + "_" + rule
                plans[v][key] = "".join(sorted(sel))
                edits[key] += int(plans[v][key] != picked(g))
        print(v, cache.added, flush=True)
    key = "witness_" + stage
    save(ROOT / (key + ".json"), records)
    save(BASE / (key + "_summary.json"), dict(agreed=counts, edits=edits, cost=trace_summary(calls)))
    freeze(
        key,
        stage,
        plans,
        __file__,
        dict(
            raw=digest(records),
            protocol=file_digest(BASE / "witness.md"),
            model=cache.model,
            impl=file_digest(policy.__file__),
        ),
    )
    print(counts, edits)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["pilot", "56", "211"])
    m = p.add_mutually_exclusive_group()
    m.add_argument("--measure", action="store_true")
    m.add_argument("--evaluate", action="store_true")
    args = p.parse_args()
    if args.evaluate:
        assess(
            "witness_" + args.stage,
            __file__,
            [("extended_agreed", k + "_agreed") for k in ("sync", "mismatch")],
        )
    else:
        run(args.stage, args.measure)
