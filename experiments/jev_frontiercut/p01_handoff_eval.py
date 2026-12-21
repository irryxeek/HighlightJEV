"""Audit the final decision under fixed shortlists using the actual exported P01 reels."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import p01_handoff_plan as frozen
from . import p01_tail_eval as previous

job = frozen.task
audit = previous.audit
ROOT = job.ROOT
CONTROLS = ("original", "same_pool", "outcome")


def reel(grid, name, obs, events):
    curve, k = name.rsplit("_", 1)
    values = grid["scores"][curve]
    recipe, log = job.eq.choose(obs, values, int(k))
    if grid["details"][name] != dict(signature=digest(recipe["cuts"]), **log):
        raise ValueError("Stale clip trace")
    record = dict(
        plan=recipe,
        forced=log["nonpositive"],
        positions={e["id"]: audit.slot(e, obs, recipe["cuts"], log, values) for e in events},
    )
    return audit.inspect(name, record, folder_name=ROOT.name)


def satisfies(earlier, candidate):
    """17 must strictly improve on both criteria and 8 may tie."""
    if set(earlier) != {"8", "17"} or earlier.keys() != candidate.keys():
        raise ValueError("Both budgets are required")
    for key in ("8", "17"):
        a, b = earlier[key], candidate[key]
        if len(a["passed"]) > len(b["passed"]) or a["score"] > b["score"]:
            return False
        if key == "17" and (len(a["passed"]) == len(b["passed"]) or a["score"] == b["score"]):
            return False
    return True


def contrast(systems, pool, tag):
    summary = {}
    for arm in job.ARMS:
        lines = {}
        for k in job.eq.BUDGETS:
            item = systems[f"{tag}_{arm}_{k}"]
            accepted = set(item["plan"]["kept"])
            if len(accepted) != k or (arm != "original" and not accepted <= pool):
                raise ValueError("Shortlist or count changed")
            desc = previous.by_target(item)
            lines[str(k)] = dict(**desc, outside=sorted(accepted - pool), forced=len(item["forced"]))
            print(
                tag,
                arm,
                k,
                len(desc["passed"]),
                len(desc["core"]),
                round(desc["score"], 3),
                len(item["forced"]),
                "out",
                len(accepted - pool),
                flush=True,
            )
        summary[arm] = lines
    tests = {}
    for arm in ("complete", "split"):
        comparisons = {}
        for control in CONTROLS:
            changes = {
                str(k): audit.summarize_pair(systems[f"{tag}_{control}_{k}"], systems[f"{tag}_{arm}_{k}"])
                for k in job.eq.BUDGETS
            }
            comparisons[control] = dict(passed=satisfies(summary[control], summary[arm]), changes=changes)
        tests[arm] = dict(
            comparisons=comparisons, supported=all(item["passed"] for item in comparisons.values())
        )
    return dict(summary=summary, tests=tests)


def main():
    job.old.check_resource()
    seal, _ = job.locked()
    grid = frozen.frozen()
    ref = read(audit.BASE / "reference/strict.json")
    prior = read(job.previous.ROOT / "comparison.json")
    if (
        ref["input_sha256"] != seal["source"]
        or len(ref["events"]) != 20
        or prior["official"]
        or prior["protocol"] != seal["prior"]
        or prior["reference"] != digest(ref)
    ):
        raise ValueError("Unmatched comparison")
    obs = read(job.eq.rev.ROOTS["manual"] / "scores.json")["rows"]
    systems = {k: reel(grid, k, obs, ref["events"]) for k in grid["details"]}
    for seed in job.SEEDS:
        for n in job.eq.BUDGETS:
            if systems[f"{seed}_original_{n}"] != prior["systems"][f"{seed}_111_trail_{n}"]:
                raise ValueError("Reference condition differs")
    checks = {k: contrast(systems, set(seal["selected"][k]), k) for k in job.SEEDS}
    supported = all(v["tests"]["complete"]["supported"] for v in checks.values())
    print("primary", supported, flush=True)
    save(
        ROOT / "comparison.json",
        dict(
            official=False,
            known_source=True,
            protocol=digest(grid),
            reference=digest(ref),
            prior=digest(prior),
            systems=systems,
            checks=checks,
            supported=supported,
        ),
    )


if __name__ == "__main__":
    main()
