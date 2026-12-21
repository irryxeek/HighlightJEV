"""Open previously registered source witnesses only after both questions' edits are sealed."""

import argparse
import math
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import local_p05 as interview
from . import story_bridge_pairs as pairs
from . import story_evidence, story_link_plan
from . import story_matched as job
from . import story_matched_render as media
from . import story_sense_facts as facts


def overlap(a, b):
    counts = interview.overlap(a["cuts"], b["cuts"])
    common = counts["intersection_seconds"]
    if "chapters" in a:
        common = math.fsum(
            interview.overlap(x["cuts"], y["cuts"])["intersection_seconds"]
            for x, y in zip(a["chapters"], b["chapters"], strict=True)
        )
        if common > counts["intersection_seconds"] + 1e-5:
            raise ValueError("Reused source time in chapters")
    return dict(
        iou=counts["iou"], seconds=counts["intersection_seconds"], matching_slot_seconds=round(common, 5)
    )


def guest_flags(indices, sources):
    """Secondary warning, never used to select or interpreted as speaker truth."""
    selected = [k for lo, hi in indices for k in range(lo, hi + 1)]
    return {
        name: [
            j
            for j in selected
            if rows[j]["scores"]["guest"]["no"]
            > max(rows[j]["scores"]["guest"][v] for v in ("yes", "unclear"))
        ]
        for name, rows in sources.items()
    }


def assess(code, plan, ref, witness):
    score = facts.record(code, plan, ref)
    sides = pairs.presence(plan, witness)
    record = dict(**score, linked=sorted(k for k, sides_ in sides.items() if all(sides_)), sides=sides)
    if code == "P05":
        ids = [story_evidence.trace(c["cuts"], ref)["complete"] for c in plan["chapters"]]
        record["placement"] = dict(zip("ABC", ids, strict=True))
        record["misplaced"] = sorted(set(score["anywhere"]["examples"]) - set(score["chapter"]["examples"]))
    else:
        record["ending"] = list(ref)[-1] in score["plot"]
    return record


def review(code):
    job.check_time()
    both = {c: job.frozen(c) for c in job.CODES}
    grid = both[code]
    plans = grid["plans"]
    ref = story_evidence.examples(code)
    witnesses = pairs.pairs(code)
    sources = {name: read(root / code / "scores.json")["rows"] for name, root in job.choice.ORIGINS.items()}
    results = {}
    for name, p in plans.items():
        key = name.removeprefix("take_")
        record = assess(code, p, ref, witnesses)
        record["vs_direct"] = overlap(plans["take_direct"], p)
        if code == "P05":
            record["speaker_flags"] = guest_flags(grid["diagnostics"][key]["indices"], sources)
        results[name] = record
        print(
            code,
            key,
            record["chapter"]["counts"] if code == "P05" else record["count"],
            record.get("misplaced", record.get("ending")),
            record.get("speaker_flags", ""),
            record["linked"],
            record["vs_direct"]["iou"],
        )
    proof = dict(
        protocol=digest(both), references=digest(ref), witnesses=digest(witnesses), speakers=digest(sources)
    )
    value = dict(code=code, proof=proof, results=results, official=False)
    save(job.ROOT / code / "comparison.json", value)
    return value


def audit(code):
    folder, plans = media.delivery(code)
    rec = read(folder / "movies.json")
    result = read(job.ROOT / code / "comparison.json")
    return audit_playback(code, folder, plans, rec, result)


def audit_playback(code, folder, plans, rec, result):
    if set(rec) != set(plans) or result["proof"]["protocol"] != read(folder / "plans.json")["seal"]:
        raise ValueError("Plan mismatch")
    unique = {}
    for name, p in plans.items():
        owner = unique.setdefault(story_link_plan.physical(p), name)
        if rec[name]["owner"] != owner or rec[name] != rec[owner]:
            raise ValueError("Inconsistent physical edit")
    target = folder / "unique"
    chosen = {n: plans[n] for n in unique.values()}
    save(target / "plans.json", dict(plans=chosen))
    save(target / "movies.json", {k: rec[k] for k in chosen})
    story_evidence.audit(target, code)
    evidence = read(target / "evidence.json")
    if evidence["plan"] != digest(chosen) or set(evidence["results"]) != set(chosen):
        raise ValueError("Invalid media audit")
    files = []
    for name, m in evidence["results"].items():
        item = m["physical"]
        video = item["video"]
        if (
            not math.isclose(video["width"] / video["height"], 16 / 9, abs_tol=1e-4)
            or item["sha256"] != rec[name]["sha256"]
            or item["clips"] != {"P05": 6, "P08": 5}[code]
            or abs(item["duration"] - job.BUDGET[code]) > 0.08
            or (code == "P05" and item["card_max"] > 1e-2)
        ):
            raise ValueError("Playback outside agreed limits")
        score = result["results"][name]
        ids = score["plot"] if code == "P08" else score["anywhere"]["examples"]
        if set(m["evidence"]["complete"]) != set(ids):
            raise ValueError("Evidence mismatch")
        files.append(item)
    if len({r["sha256"] for r in files}) != len(files):
        raise ValueError("Duplicate output")
    checks = [s for f in files for s in f["patches"]]
    valid = [s for s in checks if s["ncc"] is not None]
    stats = dict(
        settings=len(plans),
        different=len(files),
        generated=sum(folder in Path(rec[n]["path"]).parents for n in chosen),
        durations=sorted(set(f["duration"] for f in files)),
        words=sum(len(f["word_intersections"]) for f in files),
        checked=len(checks),
        valid=len(valid),
        min_ncc=min((s["ncc"] for s in valid), default=None),
        max_lag_ms=max((abs(s["lag_ms"]) for s in valid), default=None),
    )
    out = dict(
        code=code, summary=stats, report=digest(result), delivery=digest(rec), evidence=digest(evidence)
    )
    save(folder / "summary.json", out)
    print(code, stats)
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["review", "audit"])
    p.add_argument("code", choices=job.CODES, nargs="?")
    args = p.parse_args()
    for code in (args.code,) if args.code else job.CODES:
        (review if args.action == "review" else audit)(code)
