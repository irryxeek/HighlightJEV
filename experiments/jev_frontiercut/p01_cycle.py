"""Rotate locked start/end instructions as a pair, holding duration and clip order fixed."""

import argparse
import math
from pathlib import Path
from statistics import mean, median

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_shift, pilot, recheck_p01
from .local_p01_arms import check_time
from .local_p01_summary import REFERENCES

ROOT = p01_shift.ROOT.parent / "cycle"
PROTOCOL = Path(__file__).with_name("p01_cycle_1220.md")
TAG = "manual_base"


def rotations(src, chosen):
    if not src or len(src) != len(chosen):
        raise ValueError("Missing parent clip")
    edits = [(x - a, b - y) for (a, b), (x, y) in zip(src, chosen, strict=True)]
    if any(left not in (0, 1.5) or right not in (0, 1.5) for left, right in edits):
        raise ValueError("Not a locked pair of edge decisions")
    for k in range(len(edits)):
        commands = edits[k:] + edits[:k]
        cuts = [[a + left, b - right] for (a, b), (left, right) in zip(src, commands, strict=True)]
        if any(x >= y for x, y in cuts) or not math.isclose(
            sum(y - x for x, y in cuts), sum(b - a for a, b in chosen)
        ):
            raise ValueError("Invalid rotation")
        yield cuts


def prepare():
    check_time()
    source = read(recheck_p01.DEST / "plans.json")["plans"][TAG]
    data = read(p01_shift.ROOT / "plans.json")
    if data["source"] != digest(p01_shift.load()):
        raise ValueError("Trial mismatch")
    plans = data["plans"]
    chosen = plans[TAG + "_jev"]
    src = source["cuts"]
    if len(src) != 15 or chosen["kept"] != source["kept"] or not math.isclose(chosen["seconds"], 113.5):
        raise ValueError("Cohort changed")
    outputs = {}
    aliases = {}
    # Reuse all identical deliveries, not only the two known rotations.
    prior = {}
    for d in ("move", "keep", "adaptive", "cut", "negative", "veto", "lead", "p01"):
        for name, row in read(ROOT.parent / d / "plans.json")["plans"].items():
            prior.setdefault(digest(row["cuts"]), [d, name])
    for i, cuts in enumerate(rotations(src, chosen["cuts"])):
        sig = digest(cuts)
        if i in (0, 7) and cuts != plans[TAG + ("_jev" if i == 0 else "_shift")]["cuts"]:
            raise ValueError("Wrong rotation direction")
        tag = f"left_{i:02d}"
        if sig in prior:
            aliases[tag] = prior[sig]
        else:
            outputs[tag] = dict(kept=source["kept"], cuts=cuts, seconds=chosen["seconds"])
            prior[sig] = [ROOT.name, tag]
    result = dict(protocol=file_digest(PROTOCOL), source=digest(data), plans=outputs, aliases=aliases)
    save(ROOT / "plans.json", result)
    print("new", len(outputs), "reused", aliases, flush=True)
    return result


def stats(x, others):
    return dict(
        original=x,
        rotation_mean=mean(others),
        median=median(others),
        minimum=min(others),
        maximum=max(others),
        tie=sum(v == x for v in others),
        higher=sum(v > x for v in others),
        lower=sum(v < x for v in others),
    )


def describe(plan):
    check_time()

    def score(folder, tag, variant):
        doc = read(ROOT.parent / folder / "summary.json")
        r = doc["results"][tag]
        if doc["official"] or abs(r["seconds"] - 113.5) > 0.06 or r["clips"] != 15:
            raise ValueError("Duration, count or grading mismatch")
        return r["scores"][variant]

    table = {}
    for var in REFERENCES:
        rows = [
            score(*plan["aliases"].get(f"left_{i:02d}", ["cycle", f"left_{i:02d}"]), var) for i in range(15)
        ]
        equal = score("move", TAG + "_uniform", var)
        values = {}
        for label, f in (
            ("score", lambda x: x["score"]),
            ("passed", lambda x: len(x["passed"])),
            ("useful", lambda x: x["metrics"]["useful_seconds"]),
        ):
            values[label] = dict(uniform=f(equal), **stats(f(rows[0]), [f(r) for r in rows[1:]]))
        ids = sorted({t for row in rows for t in row["passed"]})
        by_id = {
            t: dict(original=t in rows[0]["passed"], other=sum(t in r["passed"] for r in rows[1:]))
            for t in ids
        }
        print(var, values, flush=True)
        if var == "strict":
            print(by_id, flush=True)
        table[var] = dict(result=values, by_id=by_id, rows=rows)
    save(ROOT / "diagnosis.json", dict(official=False, inputs=digest(plan), table=table))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=("plan", "export", "describe"))
    arg = p.parse_args()
    plan = prepare()
    if arg.stage == "export":
        recheck_p01.export(pilot.inputs("P01")[0], plan["plans"], ROOT, workers=3)
    elif arg.stage == "describe":
        describe(plan)
