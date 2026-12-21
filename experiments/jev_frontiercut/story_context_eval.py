"""Compare sealed context edits with source witnesses, preserving all null and adverse changes."""

import argparse
from statistics import fmean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_context as job
from . import story_context_plan as plan
from . import story_link_plan as link
from . import story_matched_eval as old
from . import story_matched_render as media

base = job.base


def condition(table, key):
    primary = table["chapter"]["counts"][1] if key == "P05" else table["count"]
    secondary = table["chapter"]["counts"][2] if key == "P05" else int(table["ending"])
    return [primary, secondary]


def advance(score, baseline, main=2):
    if len(score) != 5 or len(baseline) != 5:
        raise ValueError("Need all five durations")
    # Include all five predeclared durations. Assess the secondary condition at
    # the rendered duration; also show any losses elsewhere.
    gains = [a[0] - b[0] for a, b in zip(score, baseline, strict=True)]
    secondary = [a[1] - b[1] for a, b in zip(score, baseline, strict=True)]
    return dict(
        delta=gains,
        secondary=secondary,
        wins=sum(z > 0 for z in gains),
        qualifies=gains[main] > 0 and sum(z > 0 for z in gains) >= 3 and secondary[main] >= 0,
        secondary_any_loss=any(z < 0 for z in secondary),
    )


def movements(old, new):
    if not old or len(old) != len(new):
        raise ValueError("Unpaired responses")

    def top(p):
        return max(p, key=p.get)

    return dict(
        total=len(old),
        first_old=sum(top(p) == "yes" for p in old),
        first_new=sum(top(p) == "yes" for p in new),
        changed=sum(top(p) != top(q) for p, q in zip(old, new, strict=True)),
        mad=fmean(abs(p["yes"] - q["yes"]) for p, q in zip(old, new, strict=True)),
    )


def response(code):
    runs = plan.sealed_answers(code)
    shifts = {}
    for family in job.FAMILIES:
        rows = {k: runs[family + "_" + k]["rows"] for k in job.MODES}
        for name in rows["short"][0]["scores"]:
            for before, after in (("short", "long"), ("distant", "long"), ("short", "distant")):
                p, q = ([z["scores"][name] for z in rows[x]] for x in (before, after))
                shifts["/".join([family, name, before, after])] = movements(p, q)
    return dict(shifts=shifts, costs={k: v["cost"] for k, v in runs.items()})


def review(code):
    job.check_resource()
    all_jobs = {c: plan.frozen(c) for c in base.CODES}
    grids = all_jobs[code]
    center = grids[str(base.BUDGET[code])]
    prior = read(base.ROOT / code / "comparison.json")
    marks = old.story_evidence.examples(code)
    witness = old.pairs.pairs(code)
    if prior["proof"]["references"] != digest(marks) or prior["proof"]["witnesses"] != digest(witness):
        raise ValueError("References differ")
    results = {}
    timeline = {}
    for tag in center["plans"]:
        _, use, mode = tag.split("_")
        series = [old.assess(code, g["plans"][tag], marks, witness) for g in grids.values()]
        r = series[2]
        if mode == "short" and use != "loss":
            if any(prior["results"]["take_" + use][k] != v for k, v in r.items()):
                raise ValueError("Baseline score mismatch")
        record = dict(assessments=series, score=[condition(v, code) for v in series])
        timeline[tag] = record
        results[tag] = dict(
            **r, vs_short=old.overlap(center["plans"]["ctx_" + use + "_short"], center["plans"][tag])
        )
    tests = {}
    for use in plan.USES:
        keys = {k: "ctx_" + use + "_" + k for k in job.MODES}
        comparisons = {
            k: advance(timeline[keys["long"]]["score"], timeline[keys[k]]["score"])
            for k in ("short", "distant")
        }
        qualifies = all(x["qualifies"] for x in comparisons.values())
        tests[use] = dict(
            comparisons=comparisons,
            qualifies=qualifies,
            strict=qualifies and not any(x["secondary_any_loss"] for x in comparisons.values()),
        )
        print(code, use, [timeline[keys[k]]["score"] for k in job.MODES], qualifies, flush=True)
    proof = dict(protocol=digest(all_jobs), references=digest(marks), witnesses=digest(witness))
    out = dict(
        code=code,
        results=results,
        timeline=timeline,
        tests=tests,
        proof=proof,
        official=False,
        **response(code),
    )
    save(job.ROOT / code / "comparison.json", out)
    return out


def delivery(code):
    locked = {c: plan.frozen(c) for c in base.CODES}
    folder = job.ROOT / code / "delivery"
    plans = locked[code][str(base.BUDGET[code])]["plans"]
    save(folder / "plans.json", dict(plans=plans, seal=digest(locked)))
    return folder, plans


def export(code):
    job.check_resource()
    folder, plans = delivery(code)
    src = base.pilot.inputs(code)[0]
    if file_digest(src) != base.frozen(code)["inputs"]["source"]:
        raise ValueError("Source changed")
    index, prior = media.archive(code, folder, plans, skip=job.ROOT)
    actual = {name: prior.get(link.physical(p), p) for name, p in plans.items()}
    if not all(
        link.physical(plans["ctx_" + tag + "_short"]) in prior for tag in ("manual", "direct", "flat")
    ):
        raise ValueError("Required baseline was not found")
    print(code, len(set(map(link.physical, plans.values())) - prior.keys()), "new", flush=True)
    base.choice.export(code, src, actual, folder, reuse=[index])


def audit(code):
    job.check_resource()
    folder, plans = delivery(code)
    rec = read(folder / "movies.json")
    out = read(job.ROOT / code / "comparison.json")
    return old.audit_playback(code, folder, plans, rec, out)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["review", "export", "audit"])
    p.add_argument("code", choices=base.CODES, nargs="?")
    arg = p.parse_args()
    for code in (arg.code,) if arg.code else base.CODES:
        {"review": review, "export": export, "audit": audit}[arg.mode](code)
