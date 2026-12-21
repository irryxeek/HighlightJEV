"""Compare all sealed ending policies against the same local film witnesses."""

import argparse
import math

from sv_joint_visible.replay import save
from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_ending as job
from . import story_matched_eval as assess
from . import story_matched_render as media

CODE = job.CODE
ROOT = job.ROOT / CODE


def review():
    all_edits = job.frozen()
    anchors = assess.story_evidence.examples(CODE)
    pairs = assess.pairs.pairs(CODE)
    controls = read(job.ctx.ROOT / CODE / "comparison.json")
    if controls["proof"]["references"] != digest(anchors) or controls["proof"]["witnesses"] != digest(pairs):
        raise ValueError("Changed checks")
    timeline = {}
    results = {}
    for mode, grids in all_edits.items():
        table = {}
        for length, grid in grids.items():
            row = {}
            lead = grid["options"][str(grid["choices"]["joint"])]
            for rule, index in grid["choices"].items():
                plan = grid["plans"][rule]
                score = assess.assess(CODE, plan, anchors, pairs)
                frontier = grid["options"][str(index)]
                prior = lead["earlier"] - frontier["earlier"]
                last = lead["closing"] - frontier["closing"]
                gap = lead["objective"] - frontier["objective"]
                if not math.isclose(prior + last, gap, abs_tol=1e-10) or gap < -1e-10:
                    raise ValueError("Incorrect accounting of lost utility")
                direct = assess.story_evidence.trace([plan["cuts"][-1]], anchors)
                played_end = list(anchors)[-1] in direct["complete"]
                row[rule] = dict(
                    **score,
                    which=index,
                    legal=len(grid["options"]),
                    final_clip=played_end,
                    other_count=score["count"] - int(score["ending"]),
                    overlap=assess.overlap(grid["plans"]["joint"], plan),
                    objective_loss=gap,
                    earlier_loss=prior,
                    closing_loss=last,
                )
                if length == "240":
                    results[mode + "_" + rule] = row[rule]
            table[length] = row
        timeline[mode] = table
        print(mode, "legal", table["240"]["joint"]["legal"])
        for rule in job.POLICIES:
            a = table["240"][rule]
            print(
                rule,
                a["which"],
                a["count"],
                a["final_clip"],
                a["linked"],
                round(a["earlier_loss"], 4),
                round(a["closing_loss"], 4),
                round(a["overlap"]["seconds"], 1),
                sum(r[rule]["final_clip"] for r in table.values()),
            )
    report = dict(
        official=False,
        development=True,
        proof=dict(protocol=digest(all_edits), references=digest(anchors), witnesses=digest(pairs)),
        timeline=timeline,
        results=results,
    )
    save(ROOT / "comparison.json", report)
    return report


def playback(export):
    grid = job.frozen()
    plans = {m + "_" + k: x for m, options in grid.items() for k, x in options["240"]["plans"].items()}
    folder = ROOT / "delivery"
    save(folder / "plans.json", dict(plans=plans, seal=digest(grid)))
    if export:
        src = job.ctx.pilot.inputs(CODE)[0]
        if file_digest(src) != job.base.frozen(CODE)["inputs"]["source"]:
            raise ValueError("Different movie source")
        index, prior = media.archive(CODE, folder, plans, skip=job.ROOT)
        physical = media.plan.physical
        if any(physical(plans[m + "_joint"]) not in prior for m in grid):
            raise ValueError("Expected a cached baseline")
        actual = {k: prior.get(physical(v), v) for k, v in plans.items()}
        print("new", len(set(map(physical, plans.values())) - prior.keys()), flush=True)
        job.base.choice.export(CODE, src, actual, folder, reuse=[index])
    else:
        return assess.audit_playback(
            CODE, folder, plans, read(folder / "movies.json"), read(ROOT / "comparison.json")
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("review", "export", "audit"))
    opt = parser.parse_args()
    if opt.action == "review":
        review()
    else:
        playback(opt.action == "export")
