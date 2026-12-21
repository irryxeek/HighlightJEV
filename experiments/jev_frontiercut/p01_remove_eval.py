"""Local retention and within-duration pair ordering after the decisions were locked."""

from collections import Counter
from itertools import combinations

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import p01_playback_eval as before
from . import p01_remove_plan as plan

ROOT = plan.ROOT


def pairs(scored, hit, durations):
    modes = sorted(next(iter(scored.values())))
    tally = {k: Counter() for k in modes}
    for a, b in combinations(scored, 2):
        if durations[a] != durations[b] or bool(hit[a]) == bool(hit[b]):
            continue
        x, y = (a, b) if hit[a] else (b, a)
        for k in modes:
            lead = scored[x][k] - scored[y][k]
            key = "right" if lead > 0 else "wrong" if lead < 0 else "tied"
            tally[k][key] += 1
    return {
        k: dict(right=v["right"], wrong=v["wrong"], tied=v["tied"], n=sum(v.values()))
        for k, v in tally.items()
    }


def main():
    meta, doc = plan.locked()
    _, obs = plan.prior.old.locked()
    old = read(plan.prior.ROOT / "comparison.json")
    ref = read(before.audit.audit.BASE / "reference/strict.json")
    if old["reference"] != digest(ref) or digest(read(plan.prior.ROOT / "plans.json")) != old["plan"]:
        raise ValueError("Different local evaluation inputs")
    events = ref["events"]
    matches = {k: before.covers([(r["start"], r["end"])], events) for k, r in meta["table"].items()}
    durations = {k: plan.prior.length(r) for k, r in meta["table"].items()}
    by_seed = {}
    criteria = {}
    for seed, info in doc["schedules"].items():
        grade = pairs(info["orders"], matches, durations)
        print(seed, {k: (v["right"], v["tied"], v["n"]) for k, v in grade.items()})
        quick = {}
        for mode, case in info["choices"].items():
            reached = before.covers(case["plan"]["cuts"], events)
            if sorted(e for k in case["keys"] for e in matches[k]) != reached:
                raise ValueError("Timeline mismatch")
            quick[mode] = dict(count=len(case["keys"]), seconds=case["plan"]["seconds"], phases=reached)
            print(seed, mode, len(case["keys"]), case["plan"]["seconds"], len(reached))
        ready = old["stats"][seed + "_ready"]
        if quick["ready"]["phases"] != ready["phases"]:
            raise ValueError("Ready anchor drift")
        if quick["mean"]["count"]:
            rec, row = before.audit.audit_one(
                seed + "_combined", info["choices"]["mean"], obs, events, folder=ROOT.name
            )
            if row["phases"] != quick["mean"]["phases"]:
                raise ValueError("Missing evidence")
        else:
            rec = row = None
        criteria[seed] = dict(
            live=bool(row and row["continuous"] >= ready["continuous"] and row["score"] >= ready["score"]),
            ranked=grade["mean"]["right"] > max(grade[x]["right"] for x in ("ready", "prior")),
        )
        by_seed[seed] = dict(pairs=grade, timeline=quick, movie=rec, summary=row)
    passed = all(all(v.values()) for v in criteria.values())
    save(
        ROOT / "comparison.json",
        dict(
            known=True,
            official=False,
            reference=digest(ref),
            control=digest(old),
            plan=digest(doc),
            matched=matches,
            by_seed=by_seed,
            criteria=criteria,
            passed=passed,
        ),
    )
    print("passes", passed, criteria)


if __name__ == "__main__":
    main()
