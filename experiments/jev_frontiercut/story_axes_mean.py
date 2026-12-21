"""Post-hoc order averaging replay on the same 53 positions. No new footage or scores."""

from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_axes as trial
from . import story_axes_decide as make
from . import story_restore_probe as probe


def averaged(pair):
    aligned = probe.marginal(pair)
    a, b = [r["scores"] for r in pair]
    yes = (a["second"] + b["first"]) / 2
    if aligned["decision"] == "alternate":
        margin = yes - max((a["first"] + b["second"]) / 2, (a["abstain"] + b["abstain"]) / 2)
        if margin <= 0:
            raise ValueError("Invalid mean winner")
    else:
        margin = 0
    return dict(decision=aligned["decision"], margin=margin)


def choose(rows, baseline):
    output = {}
    for tag, current in baseline["decisions"].items():
        kind = tag.rsplit("_", 1)[1]
        candidates = {k: dict(index=v["index"], **averaged(rows[k][kind])) for k, v in current.items()}
        if any(
            v["decision"] != "disputed" and candidates[k]["decision"] != v["decision"]
            for k, v in current.items()
        ):
            raise ValueError("Strict choice cannot reverse under a mean")
        unchanged = {k: v for k, v in candidates.items() if current[k]["decision"] != "disputed"}
        fill_empty = baseline["changed"][tag] or make.old.strongest(candidates)
        output[tag] = dict(
            all=candidates,
            mean=make.old.strongest(candidates),
            rank_only=make.old.strongest(unchanged),
            fill_empty=fill_empty,
        )
    return output


def describe(grid, decisions, prior, kind, mode):
    applied = {}
    gained = Counter()
    rejected = Counter()
    swaps = 0
    for tag, item in decisions.items():
        if not tag.endswith("_" + kind):
            continue
        base = tag.rsplit("_", 1)[0]
        old = grid["changed"][tag]
        chosen = item[mode]
        if chosen != old:
            swaps += 1
        new = prior["available"][chosen]["summary"] if chosen else prior["results"][base]
        applied[tag] = dict(
            selected=chosen,
            strict_selected=old,
            whole=new["whole"],
            delta_vs_strict=new["whole"] - prior["results"][tag]["whole"],
            delta_vs_start=new["whole"] - prior["results"][base]["whole"],
            hits=new["hits"],
            seconds=new["seconds"],
        )
        for k, d in item["all"].items():
            if grid["decisions"][tag][k]["decision"] == "disputed":
                (gained if d["decision"] == "alternate" else rejected)[
                    prior["available"][k]["difference"]["change"]
                ] += 1
    return dict(
        applied=applied,
        changed=swaps,
        disputed_now_alternate=dict(gained),
        disputed_not_alternate=dict(rejected),
    )


def main():
    locked = {}
    for code in trial.task.prev.CODES:
        grid = read(trial.ROOT / code / "plans.json")
        if grid["record"] != digest(trial.unseal(trial.ROOT / code / "record.json")):
            raise ValueError("Missing prediction archive")
        locked[code] = (grid, choose(grid["votes"], grid))
    for code, (grid, decisions) in locked.items():
        audit = read(trial.ROOT / code / "impact.json")
        if audit["seal"] != digest(grid):
            raise ValueError("Verdicts are not from this trial")
        reports = {}
        for kind in make.METHODS:
            reports[kind] = {
                mode: describe(grid, decisions, audit, kind, mode)
                for mode in ("rank_only", "fill_empty", "mean")
            }
            print(
                code,
                kind,
                reports[kind]["mean"]["disputed_now_alternate"],
                *[
                    ([v["whole"] for v in row["applied"].values()], row["changed"])
                    for row in reports[kind].values()
                ],
            )
        save(
            trial.ROOT / code / "mean_after.json",
            dict(
                official=False,
                posthoc=True,
                rendered=False,
                implementation=file_digest(__file__),
                helper=file_digest(probe.__file__),
                audit=digest(audit),
                decisions=decisions,
                reports=reports,
            ),
        )


if __name__ == "__main__":
    main()
