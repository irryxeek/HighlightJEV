"""Probe timing sensitivity on the same source without changing the frozen comparison."""

from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_matched as job

PROTOCOL = Path(__file__).with_name("story_matched_clock_1221.md")
OFFSETS = (-2, -1, 0, 1, 2)


def total_ticks(code, log):
    cards = 3 * job.p05_edit.CARD_SECONDS if code == "P05" else 0
    return log["ticks"] + 100 * cards


def generate(code, offset):
    if offset not in OFFSETS:
        raise ValueError("Unregistered offset")
    frozen = job.frozen(code)
    obs, table, proof = job.inputs(code)
    if proof != frozen["inputs"] or table != frozen["channels"]:
        raise ValueError("Different model answers")
    plans = {}
    diagnostics = {}
    # This is a sequential CLI. Restore the original module default even if DP fails.
    original = job.BUDGET[code]
    target = original + offset
    try:
        job.BUDGET[code] = target
        for key in job.ARMS:
            plan, log = job.choose(code, obs, table[key])
            plans["take_" + key] = plan
            diagnostics[key] = log
    finally:
        job.BUDGET[code] = original
    widths = {total_ticks(code, s) for s in diagnostics.values()}
    if widths != {target * 100}:
        raise ValueError("Not jointly matched")
    if not offset and (plans != frozen["plans"] or diagnostics != frozen["diagnostics"]):
        raise ValueError("Original center point changed")
    result = dict(
        target=target,
        plans=plans,
        diagnostics=diagnostics,
        source=digest(frozen),
        protocol=file_digest(PROTOCOL),
    )
    save(job.ROOT / code / "clock" / f"{target}.json", result)
    print(code, target, min(widths), "sealed", flush=True)
    return result


def measure(code, group):
    from . import story_matched_eval as ev

    center = job.frozen(code)
    ref = ev.story_evidence.examples(code)
    words = ev.pairs.pairs(code)
    old = read(job.ROOT / code / "comparison.json")
    results = {}
    for name, p in center["plans"].items():
        values = []
        for delta, grid in zip(OFFSETS, group, strict=True):
            plan = grid["plans"][name]
            r = ev.assess(code, plan, ref, words)
            if delta == 0 and any(v != old["results"][name][k] for k, v in r.items()):
                raise ValueError("Center reference changed")
            values.append(dict(delta=delta, **r, shared=ev.overlap(p, plan)))
        results[name] = values
        print(
            code,
            name,
            [x["chapter"]["counts"][1:] if code == "P05" else x["count"] for x in values],
            [round(x["shared"]["iou"], 2) for x in values],
        )
    save(
        job.ROOT / code / "clock" / "review.json", dict(grids=digest(group), old=digest(old), results=results)
    )


if __name__ == "__main__":
    all_grids = {c: [generate(c, d) for d in OFFSETS] for c in job.CODES}
    for code, grids in all_grids.items():
        measure(code, grids)
