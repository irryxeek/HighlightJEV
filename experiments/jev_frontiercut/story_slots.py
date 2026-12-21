"""Check the dependency of actual chapter edits on the number of allowed soundbites."""

import argparse
import math
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import interview_grid_eval as evaluation

grid = evaluation.grid
ctx, job, CODE = grid.ctx, grid.source, grid.CODE
ROOT = ctx.ROOT.parent / "story_slots"
PROTOCOL = Path(__file__).with_name("story_slots_1221.md")
ARMS = ("auto", "auto_reverse", "manual", "manual_reverse", "small", "direct", "word", "char")
RULES = {"old": (2, 53), "count": (3, 53), "both": (3, 318 / 9)}


def matrix(scores, rows, number, ideal):
    if number not in (2, 3) or len(scores) != 6 or not math.isfinite(ideal) or ideal <= 0:
        raise ValueError("Bad chapter structure")
    if any(scores[i] != scores[i + 1] or len(scores[i]) != len(rows) for i in (0, 2, 4)):
        raise ValueError("Different weights within a chapter")
    adjust = [-0.25 * r["initial"].islower() - 0.005 * abs(r["end"] - r["start"] - ideal) for r in rows]
    return [[p + b for p, b in zip(row, adjust, strict=True)] for row in scores[::2] for _ in range(number)]


def choose(target, rows, scores, rule):
    if rule not in RULES:
        raise ValueError("Unknown arm")
    n, ideal = RULES[rule]
    curve = matrix(scores, rows, n, ideal)
    spans = [[r["start"], r["end"]] for r in rows]
    ticks = 100 * (target - job.CARDS)
    outcome = job.base.dp.select(spans, curve, ticks, min_gap=0.30, tolerance=40)
    ids = outcome["path"]
    cuts = [spans[i] for i in ids]
    if len(cuts) != 3 * n or outcome["ticks"] != ticks:
        raise RuntimeError("Infeasible controlled duration")
    chapters = []
    for j, x in enumerate(job.TOPICS):
        span = slice(j * n, j * n + n)
        indices = [[rows[i]["first"], rows[i]["last"]] for i in ids[span]]
        chapters.append(dict(id=x, title=job.base.p05_edit.TOPICS[x][0], cuts=cuts[span], rows=indices))
    duration = round(math.fsum(e - s for s, e in cuts) + job.CARDS, 5)
    if abs(duration - target) > 0.08:
        raise RuntimeError("Seconds mismatch")
    plan = dict(chapters=chapters, cuts=cuts, seconds=duration, card_seconds=job.base.p05_edit.CARD_SECONDS)
    return dict(plan=plan, trace=outcome)


def provenance():
    return dict(
        parent=file_digest(grid.task.ROOT / "lock.json"),
        solver=file_digest(job.base.dp.__file__),
        scoring=file_digest(job.__file__),
        protocol=file_digest(PROTOCOL),
        program=file_digest(__file__),
    )


def locked():
    if read(ROOT / "answers.json") != provenance():
        raise ValueError("Changed source")
    return grid.task.frozen()["scores"]


def seal(module):
    old, rows = grid.inputs()
    save(ROOT / "answers.json", provenance())
    controls = {k: k for k in ARMS}
    timeline = {}
    for n in job.BUDGETS:
        each = {}
        for rule in RULES:
            ctx.check_resource()
            for k in ARMS:
                name = k if rule == "old" else rule + "_" + k
                each[name] = choose(n, rows, old["scores"][k], rule)
                if rule == "old" and each[name] != old["timelines"][str(n)][k]:
                    raise ValueError("Existing edit changed")
            print(n, rule, len(each), flush=True)
        timeline[str(n)] = each
    data = dict(timelines=timeline, controls=controls, rules=RULES)
    save(ROOT / "plans.json", data)
    save(ROOT / "lock.json", dict(digest=digest(data), proof=grid.stamp(module)))
    grid.frozen(module)


def qualifies(after, before):
    if len(before) != 5 or len(after) != 5:
        raise ValueError("Expected all durations")
    wins = sum(a[0] > b[0] for a, b in zip(after, before, strict=True))
    return after[2][0] > before[2][0] and after[2][1] >= before[2][1] and wins >= 3


def compare(table, summary):
    results = {}
    for kind in ("count", "both"):
        rows = {}
        for name in ARMS:
            k = kind + "_" + name
            first = table["timelines"]["330"]
            rows[name] = dict(
                passes=qualifies(summary[k], summary[name]),
                overlap=evaluation.assess.overlap(first[k]["plan"], first[name]["plan"]),
                by_duration=[a[0] - b[0] for a, b in zip(summary[k], summary[name], strict=True)],
            )
        results[kind] = dict(rows=rows, passes=all(rows[n]["passes"] for n in ARMS[:5]))
        print(kind, "passes", results[kind]["passes"], flush=True)
    return results


def audit(module):
    data = grid.frozen(module)
    folder = ROOT / CODE / "delivery"
    records = read(folder / "movies.json")
    metric = read(folder.parent / "comparison.json")
    stored = read(folder / "plans.json")
    plans = {k: v["plan"] for k, v in data["timelines"]["330"].items()}
    if (
        metric["proof"]["protocol"] != digest(data)
        or stored != dict(plans=plans, seal=digest(data))
        or set(plans) != set(records)
    ):
        raise RuntimeError("Mismatched cuts")
    owners, unique = {}, {}
    for name, candidate in plans.items():
        key = evaluation.assess.story_link_plan.physical(candidate)
        origin = owners.setdefault(key, name)
        if records[name] != records[origin] or records[name]["owner"] != origin:
            raise ValueError("Invalid reuse")
        unique[origin] = plans[origin]
    dst = folder / "unique"
    save(dst / "plans.json", dict(plans=unique))
    save(dst / "movies.json", {name: records[name] for name in unique})
    evaluation.assess.story_evidence.audit(dst, CODE)
    evidence = read(dst / "evidence.json")
    if set(evidence["results"]) != set(unique) or evidence["plan"] != digest(unique):
        raise ValueError("Invalid audit")
    summary = {}
    for name in plans:
        ref = evidence["results"][records[name]["owner"]]
        p = ref["physical"]
        n = 6 if name in ARMS else 9
        if (
            p["sha256"] != records[name]["sha256"]
            or not math.isclose(p["video"]["width"] / p["video"]["height"], 16 / 9, abs_tol=1e-4)
            or p["clips"] != n
            or len(p["patches"]) != n * 3
            or abs(p["duration"] - 330) > 0.08
            or p["card_max"] > 0.01
            or sorted(ref["evidence"]["complete"]) != sorted(metric["results"][name]["anywhere"]["examples"])
        ):
            raise ValueError(f"Mismatch for {name}")
    for n in (6, 9):
        files = [z["physical"] for z in evidence["results"].values() if z["physical"]["clips"] == n]
        if len({m["sha256"] for m in files}) != len(files):
            raise ValueError("Duplicate film")
        checks = [p for m in files for p in m["patches"]]
        valid = [p for p in checks if p["ncc"] is not None]
        summary[str(n)] = dict(
            settings=sum(len(p["cuts"]) == n for p in plans.values()),
            unique=len(files),
            durations=sorted({r["duration"] for r in files}),
            words=sum(len(r["word_intersections"]) for r in files),
            count=len(checks),
            valid=len(valid),
            min_ncc=min((p["ncc"] for p in valid), default=None),
            max_lag_ms=max((abs(p["lag_ms"]) for p in valid), default=None),
        )
        print(n, summary[str(n)], flush=True)
    save(folder / "stats.json", summary)


if __name__ == "__main__":
    from . import story_slots as this

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("plan", "review", "export", "audit"))
    stage = parser.parse_args().step
    if stage == "plan":
        seal(this)
    elif stage == "audit":
        audit(this)
    else:
        evaluation.run(this, stage)
