"""Re-use both candidate displays on P08 and add only its next legal proposal."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_sense as job
from . import story_sense_cut as cut
from . import story_sense_pool as pool
from .local_p01_arms import check_time

CODE = "P08"
ROOT = job.ROOT.parent / "story_second"
PREVIOUS = cut.ROOT / CODE
PROTOCOL = Path(__file__).with_name("story_second_1221.md")


def prepare():
    doc, opts, _ = pool.prepare(CODE)
    orig = read(PREVIOUS / "input.json")
    _, source, obs, _ = cut.story_choice.load(CODE, Cache(False))
    brief = (source.parent.parent.parent / "instruction.md").read_text().strip()
    current = job.Reader(False)
    if orig != cut.plan(CODE, current):
        raise ValueError("Input changed")
    slots = {}
    unique = {}
    for k, v in opts.items():
        if len(v) < 2:
            continue
        slot = doc["slots"][k]
        parts = cut.context(obs, dict(slot, alternate=v[1]))
        first = orig["slots"][k]["parts"]
        if parts.keys() != first.keys() or any(
            first[key] != value for key, value in parts.items() if key != "alternate"
        ):
            raise ValueError("Context mismatch")
        messages = [cut.payload(brief, slot["goal"], parts, order) for order in job.ORDERS]
        keys = []
        for text in messages:
            key = digest(text)
            if unique.setdefault(key, text) != text:
                raise ValueError("Message changed")
            keys.append(key)
        slots[k] = dict(
            parts=parts,
            keys=keys,
            missing=[name for name, t in parts.items() if not job.tokens(t)],
            interval=v[1],
        )
    if len(slots) != 27:
        raise ValueError("Unexpected second options")
    result = dict(
        code=CODE,
        program=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        parent=digest(orig),
        tag=current.tag,
        slots=slots,
        unique=unique,
    )
    save(ROOT / "input.json", result)
    print(
        "second",
        len(slots),
        "distinct messages",
        len(unique),
        "without full transcript",
        sum(bool(s["missing"]) for s in slots.values()),
        flush=True,
    )
    return result


def run(mode, part=None):
    check_time()
    plan = prepare()
    if mode == "prepare":
        return plan
    cache = job.Reader(mode == "measure")
    jobs = sorted(plan["unique"])
    if mode == "measure" and part not in (0, 1):
        raise ValueError("Expected partition")
    traces, rows = {}, {}
    for n, key in enumerate(jobs):
        if part is not None and n % 2 != part:
            continue
        p, t = cache.read_turn(plan["unique"][key])
        rows[key] = dict(key=t["key"], answers=p)
        traces[t["key"]] = t
        print(n, len(rows), cache.added, round(t["cost"]["forward_s"], 2), flush=True)
    if part is not None:
        save(ROOT / f"part{part}.json", dict(identity=digest(plan), responses=rows))
        return
    for i in range(2):
        if read(ROOT / f"part{i}.json") != dict(
            identity=digest(plan), responses={j: rows[j] for j in jobs[i::2]}
        ):
            raise ValueError("Partition mismatch")
    counts = trace_summary(list(traces.values()))
    if counts["calls"] != len(jobs) or counts["questions"] != len(jobs) * 9 or counts["visual_tokens"] != 0:
        raise ValueError("Budget mismatch")
    answers = {k: [rows[x] for x in v["keys"]] for k, v in plan["slots"].items()}
    out = dict(identity=digest(plan), records=answers, traces=traces, cost=counts)
    save(ROOT / "observed.json", out)
    print(counts)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepare", "measure", "replay"])
    parser.add_argument("--part", type=int, choices=[0, 1])
    args = parser.parse_args()
    run(args.mode, args.part)
