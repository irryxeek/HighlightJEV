"""Real local ASR re-edits. No reference table, control cases or review metrics at selection time."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_axes, story_choice
from . import story_replace as task
from . import story_replace_ask as ask
from . import story_sense as job
from .local_p01_arms import check_time

PROTOCOL = Path(__file__).with_name("story_sense_cut_1221.md")
ROOT = job.ROOT / "edits"
CODES = ("P05", "P08")


def context(obs, slot):
    return {
        k: ask.block(obs, slot[k])[0]
        for k in ("before", "after", "original", "alternate")
        if slot[k] is not None
    }


def payload(brief, goal, parts, order):
    if not parts.keys() <= {"before", "after", "original", "alternate"} or not parts.keys() & {
        "before",
        "after",
    }:
        raise ValueError("Missing retained context")
    retained = {k: parts[k] for k in ("before", "after") if k in parts}
    return job.packet(brief + "\n" + goal, retained, [parts[k] for k in ("original", "alternate")], order)


def plan(code, cache):
    check_time()
    raw = task.locked(code)
    _, source, obs, _ = story_choice.load(code, Cache(False))
    goal = (source.parent.parent.parent / "instruction.md").read_text().strip()
    verified = story_axes.verify_old(code, raw, obs, goal, Cache(False).tag)
    slots = {}
    for k, s in raw["slots"].items():
        if not s["alternate"]:
            continue
        inputs = context(obs, s)
        texts = [payload(goal, s["goal"], inputs, order) for order in job.ORDERS]
        slots[k] = dict(
            parts=inputs, missing=[k for k, t in inputs.items() if not job.tokens(t)], messages=texts
        )
    if len(slots) != {"P05": 22, "P08": 31}[code] or set(slots) != set(verified["records"]):
        raise ValueError("Not the same proposals")
    header = dict(
        prior=digest(raw),
        old=digest(verified),
        tag=cache.tag,
        program=file_digest(__file__),
        model_questions=job.questions(),
        protocol=file_digest(PROTOCOL),
        common=file_digest(job.PROTOCOL),
        slots=slots,
    )
    save(ROOT / code / "input.json", header)
    return header


def run(code, mode):
    cache = job.Reader(mode == "measure")
    header = plan(code, cache)
    slots = header["slots"]
    count = len({msg for v in slots.values() for msg in v["messages"]})
    print(code, len(slots), count, "missing", sum(bool(s["missing"]) for s in slots.values()), flush=True)
    if mode == "prepare":
        return
    records = {}
    calls = {}
    for k, s in slots.items():
        pair = []
        for text in s["messages"]:
            p, t = cache.read_turn(text)
            calls[t["key"]] = t
            pair.append(dict(key=t["key"], answers=p))
        if pair[0]["key"] == pair[1]["key"] and not s["missing"]:
            raise ValueError("Same question in both directions")
        records[k] = pair
        print(code, k, len(calls), cache.added, round(t["cost"]["forward_s"], 2), flush=True)
    cost = trace_summary(list(calls.values()))
    if cost["calls"] != count or cost["questions"] != count * 9 or cost["visual_tokens"] != 0:
        raise ValueError("Unaccounted inference")
    result = dict(code=code, inputs=digest(header), records=records, traces=calls, cost=cost)
    save(ROOT / code / "observed.json", result)
    print(cost, flush=True)
    return result


def verified(code):
    result = read(ROOT / code / "observed.json")
    if result != run(code, "replay"):
        raise ValueError("Stored responses differ")
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("mode", choices=["prepare", "measure", "replay"])
    cli.add_argument("code", choices=CODES)
    args = cli.parse_args()
    run(args.code, args.mode)
