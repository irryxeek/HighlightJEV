"""Check both control grids before determining whether long adjacent dialogue helps editing."""

import argparse
from statistics import fmean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import story_scope as scope
from . import story_transfer_eval as transfer

ctx = scope.ctx
base = ctx.base
NAMES = ("short", "long", "only", "brief", "marked")
DEST = ctx.ROOT.parent / "story_scope"


def compare(series):
    if set(series) != set(NAMES) or any(len(x) != 5 for x in series.values()):
        raise ValueError("Incomplete factorial comparison")

    def diff(new, old):
        return [x[0] - y[0] for x, y in zip(series[new], series[old], strict=True)]

    a, b = diff("brief", "short"), diff("marked", "long")
    c, d = diff("long", "short"), diff("marked", "brief")
    interaction = [w - z for z, w in zip(a, b, strict=True)]
    if interaction != [w - z for z, w in zip(c, d, strict=True)]:
        raise ValueError("Interaction mismatch")
    tests = {n: transfer.metrics.advance(series["marked"], series[n]) for n in ("only", "brief")}
    return dict(
        scores=series,
        mark_5=a,
        mark_60=b,
        context_original=c,
        context_marked=d,
        interaction=interaction,
        tests=tests,
        supports_long=all(z["qualifies"] for z in tests.values()),
    )


def row_stats(rows):
    def chosen(p):
        return p["yes"] > max(p["no"], p["unclear"])

    if not rows:
        raise ValueError("Empty subgroup")
    return dict(n=len(rows), affirmative=sum(map(chosen, rows)), mean=fmean(r["yes"] for r in rows))


def compare_by_question(code):
    original = scope.grid.plan.sealed_answers(code)
    data = {name: read(job.ROOT / code / "answers.json")["runs"] for name, job in scope.grid.JOBS.items()}
    index = read(ctx.ROOT / code / "inputs.json")["rows"]
    groups = {"all": list(range(len(index)))}
    if code == "P08":
        groups.update(
            {
                label: [
                    i for i, m in enumerate(index) if bool(m["quoted"]["short"]["inside"].strip()) == flag
                ]
                for label, flag in (("speech", True), ("silent", False))
            }
        )
    result = {}
    end = {}
    for family in ctx.FAMILIES:
        rows = {k: original[family + "_" + k]["rows"] for k in ("short", "long")}
        rows.update({k: x[family]["rows"] for k, x in data.items()})
        if any(len(x) != len(index) for x in rows.values()):
            raise ValueError("Incomplete observations")
        for field in rows["short"][0]["scores"]:
            by_mode = {k: [r["scores"][field] for r in rows[k]] for k in NAMES}
            for label, ids in groups.items():
                result[family + "/" + field + "/" + label] = {
                    k: row_stats([x[i] for i in ids]) for k, x in by_mode.items()
                }
            if field == "ending":
                for i in range(163, 169):
                    end[str(i)] = {k: x[i] for k, x in by_mode.items()}
    return result, end


def locked():
    return {s: digest(scope.grid.locked(s)) for s in scope.grid.JOBS}


def summary():
    seals = locked()
    for code in base.CODES:
        inputs = {"original": read(ctx.ROOT / code / "comparison.json")}
        for name, job in scope.grid.JOBS.items():
            info = read(job.ROOT / code / "comparison.json")
            if info["proof"]["protocol"] != seals[name] or info["proof"]["baseline"] != digest(
                inputs["original"]
            ):
                raise ValueError("Reference or input drift")
            inputs[name] = info
        methods = {}
        for q in scope.grid.plan.USES:
            series = {
                k: inputs["original"]["timeline"]["ctx_" + q + "_" + k]["score"] for k in ("short", "long")
            }
            series.update({k: inputs[k]["timeline"][k + "_" + q]["score"] for k in scope.grid.JOBS})
            info = compare(series)
            print(
                code, q, [series[k][2] for k in NAMES], info["interaction"], info["supports_long"], flush=True
            )
            methods[q] = info
        stats, end = compare_by_question(code)
        save(
            DEST / code / "comparison.json",
            dict(
                development=True,
                official=False,
                proof=digest(inputs),
                seals=seals,
                methods=methods,
                by_question=stats,
                ending=end,
            ),
        )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=["review", "export", "audit"])
    cli.add_argument("code", choices=base.CODES, nargs="?")
    arg = cli.parse_args()
    locked()
    if arg.command == "review" and arg.code:
        cli.error("Review both tasks together")
    for name in scope.MODES:
        for code in (arg.code,) if arg.code else base.CODES:
            ctx.check_resource()
            {"review": transfer.review, "export": transfer.export, "audit": transfer.audit}[arg.command](
                name, code
            )
    if arg.command == "review":
        summary()
