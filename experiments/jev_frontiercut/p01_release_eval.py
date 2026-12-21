"""Inspect locally rendered open-length made-shot selections with fixed offline verifiers."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import p01_release as trial
from . import p01_shortlist_eval as closed

ROOT = trial.ROOT
audit = closed.audit


def improvement(prior, new):
    if prior is None or new is None:
        return False
    deltas = [new[k] - prior[k] for k in ("score", "focus", "continuous")]
    return min(deltas) >= 0 and max(deltas) > 0


def comparison(old, new):
    if new is None or old is None:
        return None
    result = {}
    for field in ("passed", "phases", "whole"):
        a, b = (set(m[field]) for m in (old, new))
        result[field] = dict(gain=sorted(b - a), loss=sorted(a - b))
    return result


def audit_one(label, row, obs, events, folder=ROOT.name):
    positions = {e["id"]: {} for e in events}
    plan = trial.eq.arms.plan(obs, row["kept"])
    if digest(plan["cuts"]) != row["signature"]:
        raise ValueError("Cut signature mismatch")
    rec = audit.inspect(label, dict(plan=plan, positions=positions), folder_name=folder)
    strict = rec["scores"]["strict"]
    passed = sorted(strict["passed"])
    geom = {
        k: sorted(e["id"] for e in events if any(closed.geom.cover(e, s, t, flag) for s, t in plan["cuts"]))
        for k, flag in [("whole", True), ("phases", False)]
    }
    ids = set(row["extra"])
    selected = sorted(
        e["id"] for e in events if any(obs[i]["start"] <= e["action_s"] < obs[i]["end"] for i in row["kept"])
    )
    asked = sorted(
        e["id"] for e in events if any(obs[i]["start"] <= e["action_s"] < obs[i]["end"] for i in ids)
    )
    if ids and not set(selected) <= set(asked):
        raise ValueError("Prior to trigger")
    summary = dict(
        **geom,
        continuous=len(geom["phases"]),
        passed=passed,
        score=strict["score"],
        focus=strict["metrics"]["focus_fraction"],
        seconds=plan["seconds"],
        clips=len(plan["cuts"]),
        accepted=len(plan["kept"]),
        followups=len(ids),
        in_review=asked,
        in_positives=selected,
        match_only=sorted(set(passed) - set(geom["phases"])),
        geometry_only=sorted(set(geom["phases"]) - set(passed)),
        secondary={k: v["score"] for k, v in rec["scores"].items() if k != "strict"},
    )
    print(
        label,
        len(ids),
        len(asked),
        summary["accepted"],
        summary["clips"],
        summary["seconds"],
        len(selected),
        summary["continuous"],
        len(passed),
        summary["score"],
        summary["focus"],
        summary["match_only"],
        summary["geometry_only"],
        flush=True,
    )
    return rec, summary


def main():
    trial.job.old.check_resource()
    config, obs = trial.locked()
    ref = read(audit.BASE / "reference/strict.json")
    if config["seal"]["source"] != ref["input_sha256"] or len(ref["events"]) != 20:
        raise ValueError("Wrong local reference or different input video")
    systems, stats, criteria, diffs = {}, {}, {}, {}
    for key, row in config["details"].items():
        trial.job.old.check_resource()
        if key in config["empty"]:
            if row["kept"]:
                raise ValueError("Not empty")
            stats[key] = None
            continue
        systems[key], stats[key] = audit_one(key, row, obs, ref["events"])
    for seed in trial.job.prior.SEEDS:
        after = stats[seed + "_confirm"]
        criteria[seed] = {k: improvement(stats[seed + "_" + k], after) for k in ("three", "four")}
        diffs[seed] = {k: comparison(stats[seed + "_" + k], after) for k in trial.ARMS if k != "confirm"}
    passed = all(all(d.values()) for d in criteria.values())
    save(
        ROOT / "comparison.json",
        dict(
            known=True,
            official=False,
            protocol=digest(config),
            reference=digest(ref),
            systems=systems,
            stats=stats,
            criteria=criteria,
            passed=passed,
            compared=diffs,
        ),
    )
    print("passed", passed, criteria)


if __name__ == "__main__":
    main()
