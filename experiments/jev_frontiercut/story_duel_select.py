"""Select an intact interview edit by ordered pairs of playable chapters, without references."""

from collections import Counter
from itertools import combinations
from math import isclose, isfinite
from statistics import fmean

from sv_jev_direct.measure import trace_summary
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_duel as trial

ROOT = trial.ROOT
MODES = ("both", *trial.VIEWS, "agreement")


def support(p):
    """Read declared display positions. A tie or a leading abstention casts no hard vote."""
    if (
        set(p) != {"first", "second", "abstain"}
        or not all(isfinite(x) and 0 <= x <= 1 for x in p.values())
        or not isclose(sum(p.values()), 1.0, abs_tol=2e-5)
    ):
        raise ValueError("Invalid probability vector")
    x, y, z = p["first"], p["second"], p["abstain"]
    vote = int(x > max(y, z)) - int(y > max(x, z))
    return x - y, vote


def compare(record):
    if set(record) != set(trial.VIEWS):
        raise ValueError("Missing or duplicated view")
    f, u = support(record["first"]["p"])
    s, v = support(record["swapped"]["p"])
    if not u * v:
        status = "abstain"
    elif u == v:
        status = "position_first" if u == 1 else "position_second"
    else:
        status = "prefer_A" if u == 1 else "prefer_B"
    return dict(
        status=status, scores=dict(first=f, swapped=-s, both=(f - s) / 2, agreement=u if u == -v else 0)
    )


def tournament(menu, decisions):
    """One ballot per other version per chapter. Identical chapters get a zero ballot."""
    if len(menu) < 2 or len({tuple(r["ids"]) for r in menu.values()}) != len(menu):
        raise ValueError("Invalid version set")
    table = {k: {mode: [[], [], []] for mode in MODES} for k in menu}
    used = set()
    for (x, a), (y, b) in combinations(menu.items(), 2):
        for j in range(3):
            key, pair = trial.proposal(a["ids"], b["ids"], j)
            if key:
                used.add(key)
                direction = 1 if pair["A"] == a["ids"][2 * j : 2 * j + 2] else -1
            for mode in MODES:
                margin = direction * decisions[key]["scores"][mode] if key else 0.0
                table[x][mode][j].append(margin)
                table[y][mode][j].append(-margin)
    results, winners = {}, {}
    for mode in MODES:
        stats = {}
        for name, row in menu.items():
            raw = table[name][mode]
            if any(len(v) != len(menu) - 1 for v in raw):
                raise ValueError("Not all matchups represented")
            means = [fmean(scores) for scores in raw]
            stats[name] = dict(ids=row["ids"], lines=means, mean=fmean(means))
        if not isclose(sum(v["mean"] for v in stats.values()), 0, abs_tol=1e-8):
            raise ValueError("Asymmetric accounting")
        winners[mode] = trial.policy.best(stats)
        results[mode] = stats
    return dict(choices=winners, scores=results, used=sorted(used))


def freeze():
    trial.ctx.check_resource()
    meta, records = trial.locked()
    base, _, prior = trial.policy.frozen()
    if digest(prior) != meta["prior"]:
        raise ValueError("Preview selection changed")
    decisions = {k: compare(v) for k, v in records.items()}
    phases = {}
    seen = set()
    for t, menu in base["menus"].items():
        trial.ctx.check_resource()
        phase = tournament(menu, decisions)
        seen.update(phase["used"])
        phase["cost"] = trace_summary([records[k][v]["stamp"] for k in phase["used"] for v in trial.VIEWS])
        phases[t] = phase
        print(t, phase["choices"], phase["cost"]["calls"], flush=True)
    if seen != set(records):
        raise ValueError("Inconsistent pool")
    tags = dict(Counter(v["status"] for v in decisions.values()))
    cost = trace_summary([records[k][v]["stamp"] for k in sorted(records) for v in trial.VIEWS])
    out = dict(
        inputs=digest(meta),
        answers=digest(records),
        policy=file_digest(__file__),
        phases=phases,
        decisions=decisions,
        tags=tags,
        cost=cost,
    )
    save(ROOT / "plans.json", out)
    save(ROOT / "lock.json", dict(plans=digest(out)))
    print(tags, cost)


def frozen():
    meta, records = trial.locked()
    out = read(ROOT / "plans.json")
    if (
        digest(meta) != out["inputs"]
        or digest(records) != out["answers"]
        or out["policy"] != file_digest(__file__)
        or read(ROOT / "lock.json") != dict(plans=digest(out))
    ):
        raise ValueError("Duel changed after selection")
    return meta, records, out


if __name__ == "__main__":
    freeze()
