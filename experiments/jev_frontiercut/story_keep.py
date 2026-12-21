"""Keep earlier footage when changing an ending. Freeze edits before using any review data."""
import math
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from sv_joint_visible.replay import save
from . import story_ending as ending

ctx = ending.ctx
ROOT = ending.ROOT.parent / "story_keep"
CODE = ending.CODE
PROTOCOL = Path(__file__).with_name("story_keep_1221.md")
LABELS = ("exact", "protected", "slack", "stable")
POLICIES = ("jev", "latest")


def protect(values, keep):
    """One centisecond outranks all variation across normalized roles, without learning a weight."""
    n = len(values)
    if not n or any(type(q) is not int or q < 0 for q in keep):
        raise ValueError("Malformed duration vector")
    out = []
    for row in values:
        if len(row) != len(keep) or any(x != -math.inf and not -1 <= x <= 1 for x in row):
            raise ValueError("Use normalized utilities")
        out.append([x + (2 * n + 1) * t for x, t in zip(row, keep, strict=True)])
    return out


def best(table, utilities, keep, last, nominal, slack, protected):
    """Compare the conditional optimum at each admissible duration, using the original score."""
    paths = []
    for t, choices in table.items():
        if last not in choices or abs(t - nominal) > slack:
            continue
        ids = choices[last]["path"]
        if ids[-1] != last or ids != sorted(set(ids)) or len(ids) != len(utilities):
            raise ValueError("Unexpected edit")
        seconds = sum(keep[i] for i in ids)
        score = math.fsum(row[i] for row, i in zip(utilities, ids, strict=True))
        paths.append(dict(path=ids, retained=seconds, utility=score, ticks=t))
    if not paths:
        raise ValueError("Infeasible locked ending")
    return max(paths, key=lambda p: (p["retained"] if protected else 0, p["utility"],
                                     -abs(p["ticks"] - nominal), -p["ticks"]))


def calculate(mode, times, scores, originals):
    values, _ = ending.prepare(times, scores)
    ticks = [ending.dp.ticks(a, b) for a, b in times]
    centers = [n * 100 for n in ending.LENGTHS]
    requested = [x for mid in centers for x in range(mid - 40, mid + 41)]
    normal = ending.dp.frontiers(times, values, requested, 5)
    out = {}
    for n in ending.LENGTHS:
        ctx.check_resource()
        ref = originals[str(n)]
        ids = [e["index"] for e in ref["plans"]["joint"]["beats"]]
        keep = [d if j in ids else 0 for j, d in enumerate(ticks)]
        mid = n * 100
        varied = ending.dp.frontiers(times, protect(values, keep), list(range(mid - 40, mid + 41)), 5)
        assert_old = best(varied, values, keep, ids[-1], mid, 40, True)
        if assert_old["path"] != ids or sum(keep) != mid:
            raise ValueError("Failed identity control")
        result = {}
        for key in POLICIES:
            last = ref["choices"][key]
            paths = {}
            for label in LABELS:
                preserve = label in ("protected", "stable")
                tol = 40 if label in ("stable", "slack") else 0
                row = best(varied if preserve else normal, values, keep, last, mid, tol, preserve)
                edit = ending.assemble(times, values, row["path"])
                if label == "exact" and edit != ref["plans"][key]:
                    raise ValueError("Failed exact replay")
                if abs(edit["duration"] - n) > 0.5:
                    raise ValueError("Outside agreed tolerance")
                paths[label] = dict(**row, edit=edit)
            for a, b in (("exact", "protected"), ("slack", "stable"), ("protected", "stable")):
                if paths[b]["retained"] < paths[a]["retained"]:
                    raise ValueError("Inconsistent preservation")
            result[key] = paths
        out[str(n)] = result
        print(mode, n, "complete", flush=True)
    return out


def signatures():
    return dict(protocol=file_digest(PROTOCOL), logic=file_digest(__file__),
                previous=file_digest(ending.ROOT / "lock.json"))


def frozen():
    inputs = read(ROOT / "lock.json")
    if inputs["signature"] != signatures():
        raise ValueError("Protocol or implementation changed")
    data = {m: read(ROOT / (m + ".json")) for m in ending.MODES}
    if digest(data) != inputs["sealed"]:
        raise ValueError("Changed selected edits")
    return data


def freeze():
    prior = ending.frozen()
    matrices = ending.matrices()
    _, obs, _, _ = ctx.prepare(CODE)
    times = [(r["start"], r["end"]) for r in obs]
    data = {}
    for m in ending.MODES:
        ctx.check_resource()
        data[m] = calculate(m, times, matrices[m]["scores"], prior[m])
        save(ROOT / (m + ".json"), data[m])
    save(ROOT / "lock.json", dict(signature=signatures(), sealed=digest(data)))


if __name__ == "__main__":
    freeze()
    frozen()
