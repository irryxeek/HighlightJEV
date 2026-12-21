"""Score matched playback edits and identify which answers removed a continuous scoring play."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import p01_playback_plan as plan
from . import p01_release_eval as audit

ROOT = plan.ROOT
job = plan.job


def covers(cuts, refs):
    return sorted(e["id"] for e in refs if any(audit.closed.geom.cover(e, a, b, False) for a, b in cuts))


def decision_summary(meta, answers, seed, refs, mode):
    table = {key: dict(clips=[], events=[]) for key in ("yes", "no", "unclear")}
    for k in meta["piles"][seed]:
        p = answers["both"][mode]["rows"][k]["p"]
        choice = plan.old.decision(p)
        a = meta["table"][k]
        table[choice]["clips"].append(k)
        table[choice]["events"].extend(covers([(a["start"], a["end"])], refs))
    return table


def assess(before, after, controlled):
    if not after or not controlled:
        return None
    if after["seconds"] != controlled["seconds"] or after["clips"] != controlled["clips"]:
        raise ValueError("Different budgets")
    return dict(
        shorter=before["seconds"] > after["seconds"],
        retains=set(before["phases"]) <= set(after["phases"]),
        better=before["score"] < after["score"],
        keeps=after["continuous"] >= controlled["continuous"],
        matches=after["score"] >= controlled["score"],
        improves=after["continuous"] > controlled["continuous"] or after["score"] > controlled["score"],
    )


def main():
    doc, meta, answers = plan.locked()
    _, obs = plan.old.locked()
    earlier = read(plan.old.ROOT / "comparison.json")
    refs = read(audit.audit.BASE / "reference/strict.json")
    if (
        meta["parent"] != earlier["protocol"]
        or digest(refs) != earlier["reference"]
        or refs["input_sha256"] != meta["source"]
    ):
        raise ValueError("Mismatched upstream study")
    recipes = {}
    systems = {}
    stats = {}
    choices = {}
    checks = {}
    for seed in job.prior.SEEDS:
        name = seed + "_complete"
        draft = earlier["stats"][name]
        for k, row in doc["details"].items():
            if not k.startswith(seed + "_"):
                continue
            mode = row["mode"]
            cuts = row["plan"]["cuts"]
            full = covers(cuts, refs["events"])
            if mode == "before":
                if full != draft["phases"] or cuts != earlier["systems"][name]["plan"]["cuts"]:
                    raise ValueError("Original material changed")
            elif not set(row["keys"]) <= set(doc["details"][seed + "_before"]["keys"]):
                raise ValueError("Novel material")
            removed = sorted(set(draft["phases"]) - set(full))
            recipes[k] = dict(n=len(cuts), duration=row["plan"]["seconds"], phases=full, removed=removed)
            print(k, len(cuts), row["plan"]["seconds"], len(full), flush=True)
            if mode not in plan.MOVIE:
                continue
            if not cuts:
                stats[k] = None
                continue
            systems[k], stats[k] = audit.audit_one(k, row, obs, refs["events"], folder=ROOT.name)
            if stats[k]["phases"] != full:
                raise ValueError("Clip and offline receipt disagree")
        for kind in plan.study.SPECS:
            key = seed + "_" + kind
            choices[key] = decision_summary(meta, answers, seed, refs["events"], kind)
            if (
                sorted(choices[key]["yes"]["events"]) != recipes[key]["phases"]
                or sorted(i for group in choices[key].values() for i in group["events"]) != draft["phases"]
                or len({recipes[k]["duration"] for k in (key, key + "_score", key + "_early")}) != 1
            ):
                raise ValueError("Reconciliation failed")
            print(key, {k: [len(v["clips"]), len(v["events"])] for k, v in choices[key].items()})
        checks[seed] = assess(draft, stats[seed + "_ready"], stats[seed + "_ready_score"])
    passed = all(x and all(v for k, v in x.items() if k != "improves") for x in checks.values()) and any(
        x["improves"] for x in checks.values()
    )
    save(
        ROOT / "comparison.json",
        dict(
            known=True,
            official=False,
            reference=digest(refs),
            prior=digest(earlier),
            plan=digest(doc),
            recipes=recipes,
            systems=systems,
            stats=stats,
            choices=choices,
            checks=checks,
            passed=passed,
        ),
    )
    print("criteria", checks, passed)


if __name__ == "__main__":
    main()
