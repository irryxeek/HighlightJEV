"""Hold task evidence and original timeline fixed while gating eligibility. No additional inference."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import p01_edit, p05_edit, p08_edit, pilot
from .brief_compare import _selected
from .brief_parse import OUT
from .brief_salience import GOAL, QUERY

MODULES = dict(P01=p01_edit, P05=p05_edit, P08=p08_edit)
# The original pickers have no mask argument. Use each picker's explicit rejection path so
# timestamps, adjacency, chapter lengths and film-position constraints remain unchanged.
EXCLUDE = dict(P01="edit", P05="guest", P08="story")


def select(code, rows, keep):
    masked = [
        row
        if i in keep
        else dict(row, scores={**row["scores"], EXCLUDE[code]: dict(yes=0.0, no=1.0, unclear=0.0)})
        for i, row in enumerate(rows)
    ]
    try:
        plan = MODULES[code].pick(masked)
    except ValueError as exc:
        if not str(exc).startswith(("No eligible three-chapter plan", "No feasible 180-300 second story")):
            raise
        return {"feasible": False, "reason": str(exc)}
    chosen = _selected(code, plan, rows)
    if not set(chosen) <= set(keep):
        raise ValueError("ineligible candidate in edit")
    duration = sum(b - a for a, b in plan["cuts"]) + len(plan.get("chapters", [])) * plan.get(
        "card_seconds", 0
    )
    return dict(feasible=bool(chosen), chosen=chosen, cuts=plan["cuts"], seconds=round(duration, 3))


def nominations(scores):
    n = len(scores)
    k = (n + 1) // 2
    ranked = sorted(range(n), key=lambda i: (-scores[i], i))
    return {
        "all": list(range(n)),
        "generic": sorted(ranked[:k]),
        "uniform": [((2 * i + 1) * n) // (2 * k) for i in range(k)],
    }


def compare(code):
    scores = read(OUT / "salience" / code / "scores.json")
    if scores["goal"] != GOAL or scores["query"] != QUERY:
        raise ValueError("Wrong salience version")
    values = [r["score"] for r in scores["rows"]]
    tests = nominations(values)
    out = dict(n=len(values), k=len(tests["generic"]), masks=tests, results={})
    for name, folder in [("manual", pilot.ROOT / code), ("auto", OUT / code)]:
        src = read(folder / "inputs.json")
        evidence = read(folder / "scores.json")
        rows = evidence["rows"]
        record = read(folder / "plan.json")
        if (
            any(src[field] != scores[field] for field in ("model", "observations"))
            or digest(src) != evidence["seal"]
            or record["decisions"] != digest(rows)
            or list(range(len(rows))) != [r["index"] for r in scores["rows"]]
            or digest(MODULES[code].pick(rows)) != digest(record["plan"])
        ):
            raise ValueError("Original inputs or choices do not match")
        base = set(_selected(code, record["plan"], rows))
        out["results"][name] = {}
        for label, ids in tests.items():
            result = select(code, rows, set(ids))
            result.update(retained=sorted(base.intersection(ids)), missing=sorted(base.difference(ids)))
            if label == "all" and set(result.get("chosen", [])) != base:
                raise ValueError("Unfiltered replay mismatch")
            out["results"][name][label] = result
            print(
                code,
                name,
                label,
                len(result["retained"]),
                "/",
                len(base),
                "available, new plan",
                len(result.get("chosen", [])),
                result.get("seconds"),
                result["missing"],
            )
    return out


if __name__ == "__main__":
    for name in pilot.CODES:
        save(OUT / "salience" / name / "filter.json", compare(name))
