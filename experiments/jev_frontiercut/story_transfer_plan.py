"""Apply unchanged duration controls to new decision inputs, without access to content references."""

import argparse
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_context as ctx
from . import story_context_plan as plan
from . import story_marked as marked

base = ctx.base
JOBS = {"marked": marked}


def bundle(job, code):
    folder = job.ROOT / code
    previous = plan.sealed_answers(code)
    spec = read(folder / "inputs.json")
    data = read(folder / "answers.json")
    if (
        read(job.ROOT / "answers.json")[code] != digest(data)
        or spec["implementation"] != file_digest(job.__file__)
        or spec["protocol"] != file_digest(job.PROTOCOL)
        or spec["source"] != digest(read(ctx.ROOT / code / "inputs.json"))
        or data["inputs"] != digest(spec)
        or set(data["runs"]) != set(ctx.FAMILIES)
    ):
        raise ValueError("Answers changed")
    bank = dict(previous)
    for family, run in data["runs"].items():
        rows = run["rows"]
        if (
            [x["key"] for x in rows] != spec["requests"][family]
            or [x["index"] for x in rows] != list(range(len(rows)))
            or len(rows) != len(previous[family + "_long"]["rows"])
        ):
            raise ValueError("Changed candidate order")
        bank[family + "_long"] = run
    original = plan.channels(code, previous)
    if original != read(ctx.ROOT / code / "channels.json")["scores"]:
        raise ValueError("Previous channel calculation changed")
    scores = plan.channels(code, bank)
    if any(scores[k] != x for k, x in original.items() if not k.endswith("_long")):
        raise ValueError("Changed control scores")
    return dict(
        answers=digest(data), policy=file_digest(Path(__file__)), source=file_digest(plan.__file__),
        controls=digest(plan.frozen(code)), scores={u: scores[u + "_long"] for u in plan.USES},
    )


def select(code, target, obs, scores, label):
    previous = base.BUDGET[code]
    edits, diagnostics = {}, {}
    try:
        base.BUDGET[code] = target
        for use in plan.USES:
            ctx.check_resource()
            edit, log = base.choose(code, obs, scores[use])
            if plan.clock.total_ticks(code, log) != 100 * target:
                raise ValueError("Changed run time")
            name = label + "_" + use
            edits[name], diagnostics[name] = edit, log
    finally:
        base.BUDGET[code] = previous
    return dict(plans=edits, logs=diagnostics, scores=digest(scores))


def make(name, code):
    job = JOBS[name]
    ctx.check_resource()
    folder = job.ROOT / code
    meta, _, obs, _ = job.prepare(code)
    if meta != read(folder / "inputs.json"):
        raise ValueError("Changed input")
    data = bundle(job, code)
    save(folder / "channels.json", data)
    index = {}
    for offset in (0, -2, -1, 1, 2):
        target = base.BUDGET[code] + offset
        grid = select(code, target, obs, data["scores"], name)
        save(folder / "plans" / f"{target}.json", grid)
        index[str(target)] = digest(grid)
        print(code, target, len(grid["plans"]), flush=True)
    save(folder / "locked.json", index)


def locked(name, seal=False):
    job = JOBS[name]
    result = {}
    for code in base.CODES:
        ctx.check_resource()
        folder = job.ROOT / code
        data = bundle(job, code)
        if data != read(folder / "channels.json"):
            raise ValueError("Changed ranking inputs")
        index = read(folder / "locked.json")
        grid = {}
        for offset in plan.clock.OFFSETS:
            target = base.BUDGET[code] + offset
            x = read(folder / "plans" / f"{target}.json")
            if (
                x["scores"] != digest(data["scores"])
                or digest(x) != index[str(target)]
                or set(x["plans"]) != {name + "_" + u for u in plan.USES}
                or set(x["logs"]) != set(x["plans"])
                or any(plan.clock.total_ticks(code, z) != target * 100 for z in x["logs"].values())
            ):
                raise ValueError("Unverified edit")
            grid[str(target)] = x
        result[code] = grid
    key = digest(result)
    if seal:
        save(job.ROOT / "lock.json", key)
    if read(job.ROOT / "lock.json") != key:
        raise ValueError("Unsealed edits")
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("job", choices=JOBS)
    cli.add_argument("command", choices=[*base.CODES, "freeze"])
    args = cli.parse_args()
    if args.command == "freeze":
        print(digest(locked(args.job, seal=True)))
    else:
        make(args.job, args.command)
