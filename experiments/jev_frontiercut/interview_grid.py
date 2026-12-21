"""Fixed-length P05 chapter selection from arbitrary presealed candidate curves."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_topic_plan as task

source = task.prior
ctx = task.ctx
CODE = task.CODE


def inputs():
    history = task.frozen()
    old = task.job.span.locked()[1]
    src = read(ctx.ROOT / CODE / "inputs.json")["rows"]
    return history, [
        dict(**r, initial=src[r["first"]]["quoted"]["short"]["inside"].strip()[0]) for r in old["records"]
    ]


def select(curves, rows):
    table = {}
    for n in source.BUDGETS:
        ctx.check_resource()
        versions = {}
        for key, score in curves.items():
            candidate, trace = source.choose(n, rows, score)
            versions[key] = dict(plan=candidate, trace=trace)
        table[str(n)] = versions
        print(
            n,
            len(versions),
            "settings",
            len({digest(x["plan"]) for x in versions.values()}),
            "different",
            flush=True,
        )
    return table


def stamp(module):
    return dict(
        upstream=file_digest(task.ROOT / "lock.json"),
        answers=file_digest(module.ROOT / "answers.json"),
        protocol=file_digest(module.PROTOCOL),
        solver=file_digest(__file__),
        logic=file_digest(module.__file__),
    )


def freeze(module):
    current = module.locked()
    old, rows = inputs()
    scores, match = module.scores(current, old)
    table = select(scores, rows)
    for n, inputs_ in table.items():
        for k, other in match.items():
            if inputs_[k] != old["timelines"][n][other]:
                raise ValueError(f"Changed existing comparison {n} / {k}")
    if len({len(t) for t in table.values()}) != 1 or not match:
        raise ValueError("Incomplete plan set")
    data = dict(timelines=table, scores=scores, controls=match)
    save(module.ROOT / "plans.json", data)
    save(module.ROOT / "lock.json", dict(digest=digest(data), proof=stamp(module)))


def frozen(module):
    module.locked()
    task.frozen()
    data = read(module.ROOT / "plans.json")
    if read(module.ROOT / "lock.json") != dict(digest=digest(data), proof=stamp(module)):
        raise ValueError("Changed configuration or plan")
    return data
