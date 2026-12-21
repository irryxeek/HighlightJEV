"""Single vs grouped rim questions at fixed review counts and on rendered open-length edits."""

from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import p01_depth_eval as budgets
from . import p01_release_eval as open_test
from . import p01_rim_plan as plans

ROOT = plans.ROOT
trial = plans.trial


def changes(prior, new):
    if len(prior) != len(new) or len(prior) == 0:
        raise ValueError("Unmatched questions")
    return dict(
        Counter(
            plans.release.decision(left) + "_" + plans.release.decision(right)
            for left, right in zip(prior, new, strict=True)
        )
    )


def adequate(fixed_before, fixed_after, prior, new, old_cost, new_cost):
    if not prior or not new:
        return None
    same_size = all(
        len(fixed_after["111"][str(n)]["phases"]) >= len(fixed_before["111"][str(n)]["phases"])
        for n in trial.eq.BUDGETS
    )
    natural = all(new[k] >= prior[k] for k in ("continuous", "focus", "score"))
    speed = new_cost["forward_s"] < old_cost["forward_s"]
    return dict(fixed=same_size, natural=natural, faster=speed, meets=same_size and natural and speed)


def probe(plan, baseline, marks, negative):
    after = {}
    for n in trial.depth.BUDGETS:
        ranked = plan["priority"][str(n)]
        original = baseline[str(n)]
        group = plan["order"][:n]
        record = dict(accepted=sorted(set().union(*(marks[i]["core"] for i in group))))
        for q in trial.eq.BUDGETS:
            tab = budgets.tally(ranked, q, marks, negative)
            old = set(original[str(q)]["phases"])
            new = set(tab["phases"])
            record[str(q)] = dict(**tab, gain=sorted(new - old), loss=sorted(old - new))
        after[str(n)] = record
    return after


def main():
    doc, obs, runs = plans.locked()
    old = read(plans.release.ROOT / "comparison.json")
    earlier = read(trial.depth.ROOT / "comparison.json")
    depth = read(trial.depth.ROOT / "plans.json")
    ref = read(open_test.audit.BASE / "reference/strict.json")
    if (
        doc["baseline"] != old["protocol"]
        or earlier["source"] != digest(depth)
        or earlier["reference"] != digest(ref)
        or old["reference"] != digest(ref)
    ):
        raise ValueError("Different reference or observations")
    marks = budgets.lookup(ref["events"], obs)
    diagnostics = {}
    checks = {}
    for name, p in doc["schedules"].items():
        baseline = earlier["grid"][name + "_rim"]
        previously = read(trial.eq.rev.ROOTS[name] / "scores.json")
        probabilities = [r["scores"]["rim"] for r in previously["rows"]]
        changeset = changes(probabilities, runs[name]["responses"])
        fixed = probe(p, baseline, marks, set(depth["nonpositive"]))
        old_pool = set(depth["order"][name + "_rim"][:111])
        overlap = len(old_pool & set(p["order"][:111]))
        if name in doc["empty"]:
            movie = summary = None
        else:
            row = dict(kept=p["open"]["kept"], extra=p["extra"], signature=digest(p["open"]["cuts"]))
            movie, summary = open_test.audit_one(name, row, obs, ref["events"], folder=ROOT.name)
        disk = old["stats"][name + "_rim"]
        before, after = previously["cost"], runs[name]["cost"]
        checks[name] = adequate(baseline, fixed, disk, summary, before, after)
        diagnostics[name] = dict(
            flips=changeset,
            overlap=overlap,
            fixed=fixed,
            movie=movie,
            summary=summary,
            prior=disk,
            old_cost=before,
            cost=after,
            natural_delta=open_test.comparison(disk, summary),
        )
        print(
            name,
            changeset,
            overlap,
            [(len(r["accepted"]), len(r["8"]["phases"]), len(r["17"]["phases"])) for r in fixed.values()],
        )
    save(
        ROOT / "comparison.json",
        dict(
            official=False,
            known=True,
            plan=digest(doc),
            old=digest(old),
            previous=digest(earlier),
            reference=digest(ref),
            diagnostics=diagnostics,
            checks=checks,
            passed=all(v and v["meets"] for v in checks.values()),
        ),
    )
    print(checks)


if __name__ == "__main__":
    main()
