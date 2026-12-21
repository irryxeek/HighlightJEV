"""Seal all context edits before reading local content witnesses."""

import argparse
from pathlib import Path
from statistics import fmean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_context as job
from . import story_matched as base
from . import story_matched_clock as clock

USES = ("direct", "loss", "manual", "flat")
POLICY = Path(__file__)


def channels(code, bank):
    result = {}
    for mode in job.MODES:
        for family in ("direct", "loss"):
            rows = bank[f"{family}_{mode}"]["rows"]
            v = base.ranks([base.choice.value(code, x["scores"]["keep"]) for x in rows])
            result[f"{family}_{mode}"] = [v] * len(base.slots(code))
        values = base.signals(code, bank["manual_" + mode]["rows"])
        result["manual_" + mode] = base.role_curves(code, values)
        pooled = base.ranks([fmean(z) for z in zip(*values.values(), strict=True)])
        result["flat_" + mode] = [pooled] * len(base.slots(code))
    return result


def sealed_answers(code):
    directory = job.ROOT / code
    meta = read(directory / "inputs.json")
    records = {}
    if (
        meta["grid"] != digest(base.frozen(code))
        or meta["protocol"] != file_digest(job.PROTOCOL)
        or meta["implementation"] != file_digest(job.__file__)
    ):
        raise ValueError("Changed prompts")
    for k, expected in meta["requests"].items():
        r = read(directory / (k + ".json"))
        if (
            r["inputs"] != digest(meta)
            or [q["key"] for q in r["rows"]] != expected
            or [q["index"] for q in r["rows"]] != list(range(len(expected)))
        ):
            raise ValueError("Inconsistent answer keys")
        records[k] = r
    return records


def select(code, target, obs, scores):
    job.check_resource()
    original = base.BUDGET[code]
    prior = read(base.ROOT / code / "clock" / f"{target}.json")
    if prior["source"] != digest(base.frozen(code)):
        raise ValueError("Prior duration control changed")
    plans = {}
    logs = {}
    try:
        base.BUDGET[code] = target
        for use in USES:
            for mode in job.MODES:
                arm = use + "_" + mode
                tag = "ctx_" + arm
                if mode == "short" and use != "loss":
                    p, log = prior["plans"]["take_" + use], prior["diagnostics"][use]
                else:
                    p, log = base.choose(code, obs, scores[arm])
                if clock.total_ticks(code, log) != 100 * target:
                    raise ValueError("No matched duration")
                plans[tag] = p
                logs[tag] = log
    finally:
        base.BUDGET[code] = original
    return dict(
        plans=plans,
        logs=logs,
        baseline=digest(prior),
        answer_ranks=digest(scores),
        policy=file_digest(POLICY),
    )


def make(code):
    job.check_resource()
    folder = job.ROOT / code
    binding, obs, _, _ = job.prepare(code)
    records = sealed_answers(code)
    scores = channels(code, records)
    for kind in ("direct", "manual", "flat"):
        if scores[kind + "_short"] != base.frozen(code)["channels"][kind]:
            raise ValueError("Changed scores")
    save(
        folder / "channels.json",
        dict(inputs=digest(binding), answers={k: digest(v) for k, v in records.items()}, scores=scores),
    )
    out = {}
    for delta in (0, -2, -1, 1, 2):
        target = base.BUDGET[code] + delta
        data = select(code, target, obs, scores)
        save(folder / "plans" / f"{target}.json", data)
        out[str(target)] = digest(data)
        print(code, target, len(data["plans"]), flush=True)
    save(folder / "locked.json", out)
    return out


def checked(code):
    folder = job.ROOT / code
    bank = sealed_answers(code)
    expected = read(job.ROOT / "answers.json")[code]
    scores = read(folder / "channels.json")
    if (
        expected != {name: digest(value) for name, value in bank.items()}
        or scores["answers"] != expected
        or scores["scores"] != channels(code, bank)
    ):
        raise ValueError("Altered model output")
    locked = read(folder / "locked.json")
    grids = {}
    for delta in clock.OFFSETS:
        target = base.BUDGET[code] + delta
        grid = read(folder / "plans" / f"{target}.json")
        if (
            digest(grid) != locked[str(target)]
            or grid["answer_ranks"] != digest(scores["scores"])
            or grid["policy"] != file_digest(POLICY)
            or grid["baseline"] != digest(read(base.ROOT / code / "clock" / f"{target}.json"))
        ):
            raise ValueError("Changed time grid")
        grids[str(target)] = grid
    return grids


def freeze():
    grids = {code: checked(code) for code in base.CODES}
    save(job.ROOT / "lock.json", {code: digest(x) for code, x in grids.items()})
    print("sealed", sum(len(q["plans"]) for g in grids.values() for q in g.values()))


def frozen(code):
    runs = checked(code)
    if digest(runs) != read(job.ROOT / "lock.json")[code]:
        raise ValueError("Changed edit")
    return runs


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["freeze", *base.CODES])
    arg = p.parse_args()
    if arg.command == "freeze":
        freeze()
    else:
        make(arg.command)
