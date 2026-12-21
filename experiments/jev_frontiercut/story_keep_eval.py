"""Review protected endings after the timeline lock. The guard on actual duration is explicit."""
import argparse
import math
from pathlib import Path

from sv_joint_visible.replay import save
from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from . import story_keep as keep
from .story_ending_eval import assess, media

job = keep.ending
CODE = keep.CODE
FOLDER = keep.ROOT / CODE
DELIVERY = FOLDER / "delivery"


def supports(row, original, fixed):
    """Check the stated content condition. Do not add the clauses into a tunable score."""
    return (row["ending"] and row["final_clip"] and set(original["plot"]) <= set(row["plot"])
            and row["overlap"]["seconds"] > fixed["overlap"]["seconds"] + 0.01
            and row["count"] >= fixed["count"])


def review():
    edits = keep.frozen()
    prior = job.frozen()
    anchors = assess.story_evidence.examples(CODE)
    pairs = assess.pairs.pairs(CODE)
    old = read(job.ROOT / CODE / "comparison.json")
    if old["proof"] != dict(protocol=digest(prior), references=digest(anchors), witnesses=digest(pairs)):
        raise ValueError("Different witnesses or ending choices")
    timeline, results = {}, {}
    for mode, grid in edits.items():
        timeline[mode] = {}
        for n, choices in grid.items():
            table = {}
            original = prior[mode][n]["plans"]["joint"]
            for policy, versions in choices.items():
                exact = old["timeline"][mode][n][policy]
                for arm, x in versions.items():
                    plan = x["edit"]
                    score = assess.assess(CODE, plan, anchors, pairs)
                    info = assess.story_evidence.trace([plan["cuts"][-1]], anchors)
                    hit = list(anchors)[-1] in info["complete"]
                    r = dict(
                        **score, which=x["path"][-1], final_clip=hit,
                        overlap=assess.overlap(original, plan), delta=x["utility"] - versions["exact"]["utility"],
                        prior_kept=sorted(set(score["plot"]) & set(old["timeline"][mode][n]["joint"]["plot"])),
                    )
                    if r["which"] != exact["which"] or abs(r["overlap"]["seconds"] - x["retained"]/100) > .06:
                        raise ValueError("Changed ending or inconsistent playback duration")
                    if arm == "exact" and any(r[k] != exact[k] for k in ("count", "plot", "overlap", "final_clip")):
                        raise ValueError("Changed control")
                    r["support"] = supports(r, old["timeline"][mode][n]["joint"], exact)
                    table[policy+"_"+arm] = r
                    if n == "240":
                        name = "_".join([mode, policy, arm])
                        results[name] = r
                        print(name, round(r["seconds"], 3), round(r["overlap"]["seconds"],2), r["support"], r["plot"])
            timeline[mode][n] = table
    outcome = {k: all(results[m + "_jev_" + k]["support"] for m in ("short", "brief")) for k in keep.LABELS}
    report = dict(official=False, development=True, proof=dict(protocol=digest(edits), prior=digest(old)),
                  results=results, timeline=timeline, main=outcome)
    save(FOLDER/"comparison.json", report)
    print("main", outcome)


def verify_duration(elapsed, planned, exact):
    return (abs(elapsed - planned) <= .08 and abs(elapsed - 240) <= (.08 if exact else .5))


def audit(plans, reel, report):
    if set(reel) != set(plans) or report["proof"]["protocol"] != read(DELIVERY/"plans.json")["seal"]:
        raise ValueError("Plan mismatch")
    chosen, unique = {}, {}
    for name, edit in plans.items():
        owner = unique.setdefault(media.plan.physical(edit), name)
        if reel[name]["owner"] != owner or reel[name] != reel[owner]:
            raise ValueError("Inconsistent physical edit")
        chosen[owner] = plans[owner]
    target = DELIVERY / "unique"
    save(target / "plans.json", dict(plans=chosen))
    save(target / "movies.json", {k: reel[k] for k in chosen})
    assess.story_evidence.audit(target, CODE)
    evidence = read(target / "evidence.json")
    if evidence["plan"] != digest(chosen) or set(evidence["results"]) != set(chosen):
        raise ValueError("Inconsistent set of outputs")
    for key, selected in plans.items():
        data = evidence["results"][reel[key]["owner"]]
        physical = data["physical"]
        video = physical["video"]
        if (not math.isclose(video["width"]/video["height"], 16/9, abs_tol=1e-4)
                or physical["sha256"] != reel[key]["sha256"] or physical["clips"] != 5
                or not verify_duration(physical["duration"], selected["duration"], key.endswith(("_exact","_protected")))
                or set(data["evidence"]["complete"]) != set(report["results"][key]["plot"])):
            raise ValueError(f"Playback mismatch in {key}")
    items = [v["physical"] for v in evidence["results"].values()]
    if len({r["sha256"] for r in items}) != len(items):
        raise ValueError("Duplicate output")
    patches = [x for i in items for x in i["patches"]]
    valid = [x for x in patches if x["ncc"] is not None]
    stats = dict(settings=len(plans), different=len(items),
                 generated=sum(DELIVERY in Path(reel[k]["path"]).parents for k in chosen),
                 durations=sorted(set(f["duration"] for f in items)),
                 words=sum(len(f["word_intersections"]) for f in items),
                 checked=len(patches), valid=len(valid),
                 min_ncc=min(f["ncc"] for f in valid), max_lag_ms=max(abs(f["lag_ms"]) for f in valid))
    save(DELIVERY/"summary.json", dict(summary=stats, report=digest(report), evidence=digest(evidence), delivery=digest(reel)))
    print(CODE,stats)


def playback(export):
    grid = keep.frozen()
    plans = {"_".join((m,k,a)): v["edit"] for m, d in grid.items()
             for k, policies in d["240"].items() for a, v in policies.items()}
    save(DELIVERY / "plans.json", dict(plans=plans, seal=digest(grid)))
    if not export:
        return audit(plans, read(DELIVERY/"movies.json"), read(FOLDER/"comparison.json"))
    src = job.ctx.pilot.inputs(CODE)[0]
    if file_digest(src) != job.base.frozen(CODE)["inputs"]["source"]:
        raise ValueError("Different source")
    index, prior = media.archive(CODE, DELIVERY, plans, skip=keep.ROOT)
    physical = media.plan.physical
    if any(physical(v) not in prior for k, v in plans.items() if k.endswith("_exact")):
        raise ValueError("Expected older output")
    actual = {k: prior.get(physical(v), v) for k, v in plans.items()}
    print("new",len(set(map(physical, plans.values())) - prior.keys()),flush=True)
    job.base.choice.export(CODE,src,actual,DELIVERY,reuse=[index])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("review", "export", "audit"))
    step = parser.parse_args().step
    if step == "review":
        review()
    else:
        playback(step == "export")
