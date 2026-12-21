"""Score only frozen playback lists. Never return labels to the editing scripts."""

import csv
from statistics import mean

from svh_montage32_evaluate import DOC, TRUTH, compare, runs, score

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.e1 import games

from .base import FOLDER, MANIFEST, RUN
from .replay import save
from .reviews import frozen_inputs


def centered(pool, lengths, end):
    spans = []
    for e, n in zip(sorted(pool, key=lambda r: r["core_start"]), lengths, strict=True):
        a = max(0, min(e["core_start"] - (n - 2) // 2, int(end // 2) * 2 - n))
        if not a <= e["core_start"] < e["core_end"] <= a + n:
            raise ValueError("Invalid center")
        spans.append(dict(start=a, end=a + n))
    return spans


def measurements(g, clips, gt, end):
    lengths = [c["end"] - c["start"] for c in clips]
    picked = {c["event"] for c in clips}
    opts = g["events"]
    assert len(picked) == len(clips) and sum(lengths) <= 30
    scored = {}
    for name, items in [
        ("played", clips),
        ("top", centered(opts[: len(picked)], lengths, end)),
        ("same", centered([e for e in opts if e["id"] in picked], lengths, end)),
    ]:
        if any(not 0 <= c["start"] < c["end"] <= end for c in items) or any(
            x["end"] > y["start"] for x, y in zip(items, items[1:], strict=False)
        ):
            raise ValueError("Invalid schedule")
        scored[name] = score(items, gt)
    assert len({(r["seconds"], r["segments"], r["selected"]) for r in scored.values()}) == 1
    result = scored["played"]
    for key in ("same", "top"):
        result[key + "_s"] = scored[key]["hit_seconds"]
        result[key + "_hit"] = scored[key]["hit"]
    return result


def expected(rows):
    return {
        k: mean([r[k] for r in rows if r[k] is not None]) if any(r[k] is not None for r in rows) else None
        for k in rows[0]
    }


def stats(allrows, names):
    summaries = {}
    for name in names:
        rows = [r for r in allrows if r["arm"] == name]
        assert len(rows) == 24
        counts = {
            k: sum(r[k] for r in rows)
            for k in (
                "seconds",
                "nonempty",
                "hit_seconds",
                "hit",
                "selected",
                "complete",
                "touched",
                "same_s",
                "top_s",
                "same_hit",
                "top_hit",
            )
        }
        counts["precision_pp"] = (
            100 * counts["hit_seconds"] / counts["seconds"] if counts["seconds"] else None
        )
        counts["mean_coverage_pp"] = mean(r["coverage_pp"] for r in rows)
        # The matching control uses each video's own exact number of cuts and chronological lengths.
        for key in ("same", "top"):
            controls = [dict(r, arm="matched", hit_seconds=r[key + "_s"], hit=r[key + "_hit"]) for r in rows]
            counts[key + "_paired_s"] = compare(rows + controls, "matched", name)["hit_seconds"]
        summaries[name] = counts
        print(
            name,
            *[
                round(counts[k], 2)
                for k in ("nonempty", "seconds", "hit_seconds", "hit", "precision_pp", "top_s", "same_s")
            ],
        )
    return summaries


def truth_inputs():
    assert file_digest(TRUTH) == "dea5697c5a736a9c7c2a926528ade204d6c75a56f1b9f8862808a76d763992f3"
    with (DOC / "stage_decisions.csv").open() as f:
        ends = {r["vid"]: float(r["eval_end"]) for r in csv.DictReader(f)}
    return ends, {r["vid"]: r["saliency_scores"] for r in read(TRUTH)}


def evaluate():
    groups = frozen_inputs()
    reviews = read(RUN / "review_plans.json")
    assert digest(reviews) == read(FOLDER / "review_stats.json")["sha256"]
    sample = games(MANIFEST)
    assert len({g["source_video_id"] for g in sample}) == len(groups) == len(reviews) == 24
    ends, labels = truth_inputs()
    rows = []
    arms = list(next(iter(groups.values())))
    stages = list(next(iter(reviews.values()))["arms"])
    schedules = ["review_" + k for k in stages] + ["uniform"]
    for g in sample:
        vid = g["vid"]
        end = ends[vid]
        gt = runs(labels[vid], end)
        assert gt and 2 * (len(labels[vid]) - 1) < end <= 2 * len(labels[vid])

        def evaluate_plan(s, g=g, gt=gt, end=end):
            return measurements(g, s["plan"]["clips"], gt, end)

        schedules_here = reviews[vid]
        cases = {**groups[vid], **{"review_" + k: v for k, v in schedules_here["arms"].items()}}
        for key, arm in cases.items():
            rows.append(dict(vid=vid, arm=key, **evaluate_plan(arm)))
        rows.append(
            dict(vid=vid, arm="uniform", **expected([evaluate_plan(r) for r in schedules_here["uniform"]]))
        )
    summary = stats(rows, arms + schedules)
    if summary["cpu"]["hit_seconds"] != 136 or summary["original"] != summary["review_none"]:
        raise ValueError("Anchor mismatch")
    comparisons = {
        f"{a}_to_{b}": compare(rows, a, b)
        for a, b in [("original", t) for t in arms[1:]]
        + [(s, "review_adaptive") for s in schedules if s != "review_adaptive"]
        + [("original_all", "original_cut"), ("split_all", "split_cut")]
    }
    save(FOLDER / "measured.json", dict(summary=summary, paired=comparisons, per_game=rows))
    for k, v in comparisons.items():
        metric = v["hit_seconds"]
        print(k, *(round(x, 2) for x in [metric["mean"], *metric["ci95"]]), metric["up"], metric["down"])


if __name__ == "__main__":
    evaluate()
