"""Post hoc: distinguish choosing a gap from choosing the insertion. Cached answers only."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_bridge as job
from . import story_bridge_decide as edit
from .story_bridge_rank import best


def closest(header, base):
    """Return the last legal excerpt at each spoken gap, independent of labels and decisions."""
    out = {}
    for name, gap in header["gaps"].items():
        if gap["base"] != base or not gap["short"]:
            continue
        if not gap["spoken"]:
            raise ValueError("Missing speech")
        winner = max(gap["pool"], key=lambda k: (header["legal"][k]["interval"][1], -int(k)))
        if winner not in gap["short"]:
            raise ValueError("Closest candidate was not scored")
        out[name] = name + "@" + winner
    if not out:
        raise ValueError("No valid gaps")
    return out


def choices(g, latest, lift):
    local = {key: g["decisions"][key] for key in latest.values()}
    positive = {k: v for k, v in local.items() if v["after"] > 0}
    return {
        "original": lift,
        "original_gap_latest": latest[g["decisions"][lift]["gap"]] if lift else None,
        "nearest_lift": edit.choose(local, "lift"),
        "nearest_after": best(positive, lambda v: v["after"]),
        "nearest_add": edit.choose(local, "add"),
        "nearest_highlight": edit.choose(local, "highlight"),
        "nearest_shared": edit.choose(local, "shared"),
        "nearest_distance": best(local, lambda v: -v["distance"]),
    }


def run(code):
    folder = job.ROOT / code
    header, grid = edit.frozen(code)
    traces = read(folder / "outputs.json")["traces"]
    costs = {k: v["cost"]["forward_s"] for k, v in traces.items()}
    needed = {"all": set(), "after": set(), "nearest_lift": set(), "nearest_after": set()}
    runs = {}
    for base in header["starts"]:
        latest = closest(header, base)
        local = {}
        for name, key in latest.items():
            gap = header["gaps"][name]
            keys = gap["keys"]
            needed["all"].update(keys.values())
            needed["after"].update(v for k, v in keys.items() if k != "none")
            k = grid["decisions"][key]["option"]
            needed["nearest_lift"].update([keys["none"], keys[k]])
            needed["nearest_after"].add(keys[k])
            local[key] = dict(
                grid["decisions"][key], distance=gap["right"][0] - header["legal"][k]["interval"][1]
            )
        choice = choices(
            dict(decisions={**grid["decisions"], **local}), latest, grid["choices"][base + "_lift"]
        )
        runs[base] = dict(closest=latest, choices=choice)
    if needed["all"] != set(costs):
        raise ValueError("Wrong trace set")
    # Keep selection and measurements separate.
    ref = read(folder / "review.json")
    by_gap = read(folder / "progression.json")
    if ref["selection"] != digest(grid) or by_gap["reference"] != digest(ref) or ref["official"]:
        raise ValueError("Unpaired inputs")
    effects = {}
    data = ref["options"]
    for base, row in runs.items():
        prev = by_gap["records"][base]["picks"]
        if (
            prev.get("gap_next") != row["choices"]["original_gap_latest"]
            or prev["next"] != row["choices"]["nearest_distance"]
        ):
            raise ValueError("Distance rule changed")
        effects[base] = {}
        for method, key in row["choices"].items():
            if not key:
                effects[base][method] = None
                continue
            opt = data[key]
            plan = edit.insert(
                code, header["starts"][base], header["gaps"][opt["gap"]], opt["option"], header["legal"]
            )
            if job.story_replace.base.physical(plan) != opt["identity"]:
                raise ValueError("Wrong interval")
            effects[base][method] = opt["diff"]
    fields = ("whole", "parts", "points", "restored")
    totals = {}
    for method in next(iter(runs.values()))["choices"]:
        diffs = [v[method] for v in effects.values() if v[method] is not None]
        totals[method] = dict(
            changed=len(diffs),
            seconds=round(sum(d["seconds"] for d in diffs), 6),
            **{f: [len(v[method][f]) if v[method] else 0 for v in effects.values()] for f in fields},
        )
    for r in runs.values():
        r["uniform"] = {f: [len(data[k]["diff"][f]) for k in r["closest"].values()] for f in fields}
    cost = {
        m: dict(n=len(keys), forward_s=round(sum(costs[k] for k in sorted(keys)), 5))
        for m, keys in needed.items()
    }
    out = dict(
        code=code,
        post_hoc=True,
        official=False,
        program=file_digest(__file__),
        input_digest=digest(grid),
        audit=digest(ref),
        runs=runs,
        cost=cost,
        effects=effects,
        totals=totals,
    )
    save(folder / "nearby.json", out)
    print(code, cost)
    for m, v in totals.items():
        print(
            m,
            v["changed"],
            v["seconds"],
            v["whole"],
            v["restored"],
            [r["choices"][m].split("/")[-1] if r["choices"][m] else "-" for r in runs.values()],
        )
    return out


if __name__ == "__main__":
    for code in job.CODES:
        run(code)
