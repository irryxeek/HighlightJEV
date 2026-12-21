"""Separate the replacement value and the cost of losing the old content on sealed decisions."""

from itertools import combinations
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest

from . import story_delta as job
from . import story_delta_decide as select
from . import story_priority as earlier

PROTOCOL = Path(__file__).with_name("story_tradeoff_1221.md")
ROOT = job.ROOT.parent / "story_tradeoff"
FACETS = ("add", "drop", "both", "gap")
METHODS = ("early", "late", *(k + "_" + r for k in job.STEMS for r in FACETS))


def scores(pair):
    signals = select.verdict(pair, False)
    add, drop = [], []
    for row, order in zip(pair, job.ask.ORDERS, strict=True):
        m = dict(zip(order, (row["scores"][c] for c in job.SIDES), strict=True))
        add.append(m["alternate"]["yes"])
        drop.append(m["original"]["no"])
    return dict(
        add=min(add), drop=min(drop), both=min(*add, *drop), gap=min(d["gain"] for d in signals["details"])
    )


def best(pool, values, prev):
    if len(pool) != len(set(pool)) or prev not in pool:
        raise ValueError("Invalid fallback")
    maximum = max(values[k] for k in pool)
    top = [k for k in pool if values[k] == maximum]
    return dict(chosen=top[0] if len(top) == 1 else prev, tied=len(top) > 1, previous=prev)


def sequence(slots, keys):
    groups = {}
    for key in keys:
        groups.setdefault(slots[key]["base"], []).append(key)
    return [list(pair) for keys in groups.values() for pair in combinations(sorted(keys), 2)]


def prepare(code):
    job.check_time()
    before, grid, valid, duels = earlier.locked(code)
    doc, raw = select.prepared(code)
    if doc != before:
        raise ValueError("Eligibility drift")
    values = {m: {} for m in METHODS}
    for key, record in raw["records"].items():
        j = doc["slots"][key]["index"]
        values["early"][key] = -j
        values["late"][key] = j
        for kind in job.STEMS:
            for facet, v in scores(record["real"][kind]).items():
                values[kind + "_" + facet][key] = v
    universe = sequence(doc["slots"], raw["records"])
    if not set(map(tuple, duels)) <= set(map(tuple, universe)):
        raise ValueError("Unsupported matchup")
    active = {tag: pool for tag, pool in valid.items() if len(pool) > 1}
    if len(active) != dict(P05=5, P08=14)[code]:
        raise ValueError("Changed number of contests")
    rows = job.task.base.sources(code)[0]
    results = {}
    for method, data in values.items():
        decisions = {}
        for tag, pool in active.items():
            base = tag.rsplit("_", 1)[0]
            item = best(pool, data, grid["changed"][tag])
            slot = doc["slots"][item["chosen"]]
            if slot["base"] != base:
                raise ValueError("Mixed starting films")
            plan = job.task.replace(rows[slot["arm"]], doc["starts"][base], slot["index"], slot["alternate"])
            decisions[tag] = dict(**item, plan=plan, options=pool)
        results[method] = decisions
    out = dict(
        code=code,
        old=digest(grid),
        record=digest(raw),
        protocol=file_digest(PROTOCOL),
        implementation=file_digest(__file__),
        duels=duels,
        universe=universe,
        values=values,
        decisions=results,
    )
    save(ROOT / code / "plans.json", out)
    print(code, len(active), len(duels), len(universe))
    return out


if __name__ == "__main__":
    for c in job.task.prev.CODES:
        prepare(c)
