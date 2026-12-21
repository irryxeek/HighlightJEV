"""Check all shortlist policies at fixed cost and distinguish cut continuity from track alignment."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import edit_limits as geom
from . import p01_handoff_eval as previous
from . import p01_shortlist_plan as frozen

job = frozen.job
audit = previous.audit
ROOT = job.ROOT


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


def stages(row, events, eligible):
    clips = row["plan"]["cuts"]
    if len(row["plan"]["kept"]) != len(clips) or not set(row["plan"]["kept"]) <= set(eligible):
        raise ValueError("Wrong eligible set")
    identities = {e["id"] for e in events}
    if set(row["events"]) != identities or set(row["positions"]) != identities:
        raise ValueError("Missing event")
    incoming = [e["id"] for e in events if row["positions"][e["id"]]["core"] in eligible]
    selected = [k for k, d in row["positions"].items() if d["status"] == "core"]
    full = [e["id"] for e in events if any(geom.cover(e, s, t, True) for s, t in clips)]
    parts = [e["id"] for e in events if any(geom.cover(e, s, t, False) for s, t in clips)]
    official_program = previous.previous.by_target(row)
    passed = official_program["passed"]
    added = sorted(set(passed) - set(parts))
    lost = sorted(set(parts) - set(passed))
    if not set(full) <= set(parts) or not set(selected) <= set(incoming):
        raise ValueError("Coverage definition drift")
    return dict(
        **official_program,
        accepted=incoming,
        main_target=selected,
        whole=full,
        phases=parts,
        only_matching=added,
        only_continuous=lost,
        forced=len(row["forced"]),
    )


def delta(a, b, first, second):
    result = audit.summarize_pair(a, b)

    def diff(key):
        left, right = set(first[key]), set(second[key])
        return dict(gain=sorted(right - left), loss=sorted(left - right))

    changes = {k: diff(k) for k in ("accepted", "main_target", "whole", "phases", "passed")}
    movement = changes["passed"]
    same = [
        i
        for i in movement["gain"] + movement["loss"]
        if a["positions"][i]["owner"] == b["positions"][i]["owner"]
    ]
    return dict(reel=result, events=changes, same_cut=same)


def better(old, new):
    required = {"8", "17"}
    if set(old) != required or set(new) != required:
        raise ValueError("Need both loads")
    flags = [
        (len(new[k]["passed"]) - len(old[k]["passed"]), new[k]["score"] - old[k]["score"])
        for k in ("8", "17")
    ]
    return all(min(pair) >= 0 for pair in flags) and max(flags[1]) > 0


def compare(data, systems, events, eligible):
    stats = {}
    for label, record in systems.items():
        pool = label.rsplit("_", 2)[0]
        v = stages(record, events, eligible[pool])
        stats[label] = v
        print(
            label,
            *[len(v[k]) for k in ("accepted", "main_target", "whole", "phases", "passed")],
            v["score"],
            v["forced"],
            v["only_matching"],
            v["only_continuous"],
            flush=True,
        )
    checks = {}
    for question in job.SPECS:
        changes = {}
        for pool in job.prior.SEEDS:
            right = pool + "_" + question
            alt = {}
            for compare_to in ("all", "generic", pool + "_single"):
                left = compare_to + "_" + question
                earlier, revised = (
                    {str(n): stats[f"{arm}_{n}"] for n in job.eq.BUDGETS} for arm in (left, right)
                )
                q = better(earlier, revised)
                speed = data["costs"][right]["elapsed_s"] < data["costs"][left]["elapsed_s"]
                pairs = {
                    str(n): delta(
                        systems[f"{left}_{n}"], systems[f"{right}_{n}"], earlier[str(n)], revised[str(n)]
                    )
                    for n in job.eq.BUDGETS
                }
                alt[compare_to] = dict(metrics=q, faster=speed, joint=q and speed, pairs=pairs)
            changes[pool] = alt
        checks[question] = changes
    return stats, checks


def main():
    job.old.check_resource()
    seal, _ = job.locked()
    data = frozen.frozen()
    ref = read(audit.BASE / "reference/strict.json")
    prev = read(job.prior.ROOT / "comparison.json")
    if (
        ref["input_sha256"] != seal["source"]
        or len(ref["events"]) != 20
        or prev["official"]
        or prev["reference"] != digest(ref)
        or prev["protocol"] != seal["base"]
    ):
        raise ValueError("Different reference or comparison")
    obs = read(job.eq.rev.ROOTS["manual"] / "scores.json")["rows"]
    systems = {k: reel(data, k, obs, ref["events"]) for k in data["details"]}
    for name, row in systems.items():
        if name in prev["systems"] and prev["systems"][name] != row:
            raise ValueError("Old control differs")
    stats, checks = compare(data, systems, ref["events"], seal["selected"])
    save(
        ROOT / "comparison.json",
        dict(
            official=False,
            known_source=True,
            reference=digest(ref),
            prior=digest(prev),
            protocol=digest(data),
            stats=stats,
            checks=checks,
            systems=systems,
            costs=data["costs"],
        ),
    )


if __name__ == "__main__":
    main()
