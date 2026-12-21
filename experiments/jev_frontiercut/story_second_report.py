"""Distinguish positions from distinct footage. All observations remain outside the editing path."""

from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_evidence
from . import story_factors_eval as metrics
from . import story_replace as task
from . import story_replace_eval as changes
from . import story_second as job
from . import story_second_decide as decide


def scopes(events):
    return dict(
        pairs=len(events),
        positions=len({r["position"] for r in events}),
        starts=len({r["start"] for r in events}),
        intervals=sorted({tuple(r["interval"]) for r in events}),
        plots=dict(Counter(p for r in events for p in r["gained"])),
        lost=dict(Counter(p for r in events for p in r["lost"])),
    )


def run():
    grid = read(job.ROOT / "plans.json")
    report = read(job.ROOT / "review.json")
    if digest(grid) != report["seal"] or report["official"]:
        raise ValueError("Review not matched to a development trace")
    primary = read(job.PREVIOUS / "observed.json")
    extra = read(job.ROOT / "observed.json")
    if grid["record"] != digest(extra) or read(job.PREVIOUS / "plans.json")["record"] != digest(primary):
        raise ValueError("Model output changed")
    doc, options, rows = job.pool.prepare(job.CODE)
    marks = story_evidence.examples(job.CODE)
    hits = []
    for k, pool in options.items():
        slot = doc["slots"][k]
        base = slot["base"]
        source = rows[slot["arm"]]
        for rank, alt in enumerate(pool, 1):
            p = task.replace(source, doc["starts"][base], slot["index"], alt)
            change = changes.diff(report["starting"][base], metrics.metrics(job.CODE, p, marks))
            if rank <= 2 and change != report["proposals"][k + "@" + str(rank)]["effect"]:
                raise ValueError("Unexpected coverage shift")
            if change["delta"] > 0:
                hits.append(
                    dict(
                        position=k,
                        start=base,
                        rank=rank,
                        interval=task.interval(source, alt),
                        gained=change["gained"],
                        lost=change["lost"],
                    )
                )
    opportunities = {
        label: scopes([v for v in hits if v["rank"] <= n])
        for label, n in (("first", 1), ("two", 2), ("all", max(map(len, options.values()))))
    }
    if opportunities["two"]["positions"] != report["summary"]["both"]["positions"]:
        raise ValueError("Changed denominator")
    total = {**primary["traces"], **extra["traces"]}
    cost = {}
    for policy in decide.POLICIES:
        keys = {
            entry["key"]
            for key, opts in options.items()
            if opts
            for rank in decide.include(policy, len(opts) > 1)
            for entry in (primary if rank == 1 else extra)["records"][key]
        }
        cost[policy] = job.trace_summary([total[k] for k in sorted(keys)])
    cost["additional"] = job.trace_summary(
        [total[k] for k in sorted(total.keys() - primary["traces"].keys())]
    )
    cost["reused"] = len(primary["traces"].keys() & extra["traces"].keys())
    lean = {}
    for method in job.job.STEMS:
        lean[method] = {}
        for scope in ("all_valid", "more_coverage"):
            items = [
                v["responses"][method]
                for k, v in grid["proposals"].items()
                if v["responses"][method]["decision"] != "missing"
                and (scope == "all_valid" or report["proposals"][k]["effect"]["delta"] > 0)
            ]
            lean[method][scope] = dict(
                Counter(
                    {
                        label: sum(r["relative"]["pick"] == pick for r in items)
                        for pick, label in (
                            (0, "original"),
                            (1, "alternate"),
                            ("conflict", "conflict"),
                            ("skip", "tie"),
                        )
                    }
                )
            )
    out = dict(
        official=False,
        posthoc=True,
        program=file_digest(__file__),
        seal=digest(report),
        opportunities=opportunities,
        cost=cost,
        lean=lean,
    )
    save(job.ROOT / "scope.json", out)
    for name, v in opportunities.items():
        print(name, v)
    print(
        {k: (v["calls"], round(v["forward_s"], 2)) for k, v in cost.items() if k != "reused"},
        "reused",
        cost["reused"],
    )
    print(lean)


if __name__ == "__main__":
    run()
