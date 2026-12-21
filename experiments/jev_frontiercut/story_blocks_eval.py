"""Check complete cached requests and selection rules before using development examples."""

from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import local_p05, story_evidence, story_factors_eval, story_packet, story_packet_eval, story_position
from . import story_blocks as run
from . import story_channels as channels
from .local_p01_arms import check_time


def check_pair(current, other, cross, mask):
    if mask not in story_packet.SUBSETS.values():
        raise ValueError("Invalid pair of groups")
    swap = mask == channels.MAIN
    for base, alt, mixed in zip(current, other, cross, strict=True):
        for x in (base, alt, mixed):
            if (
                not isinstance(x["key"], list)
                or len(x["key"]) != 2
                or tuple(x["scores"]) != channels.ROLES
                or any(x[q] != base[q] for q in ("start", "end", "asr"))
            ):
                raise ValueError("Unmatched split evidence")
        expected = [alt["key"][0], base["key"][1]] if swap else [base["key"][0], alt["key"][1]]
        if mixed["key"] != expected:
            raise ValueError("Split reran a different question")
    if [x["scores"] for x in cross] != [x["scores"] for x in channels.mixed(current, other, mask)]:
        raise ValueError("Split changed an untouched prediction")


def compare(src, dst):
    source = src["cuts"] if src else []
    target = dst["cuts"] if dst else []
    return dict(
        same=bool(target) and source == target,
        iou=local_p05.overlap(source, target)["iou"],
        feasible=[bool(src), bool(dst)],
    )


def verified():
    records = {}
    for code, arms in run.ARM_SETS.items():
        records[code] = {}
        for style in run.STYLES:
            check_time()
            # Replay enforces the complete input hash and equality of all saved files.
            run.run(code, style, arms, "replay")
            records[code][style] = {k: read(run.ROOT / code / style / k / "record.json") for k in arms}
    return records


def assess_reuse(sets, style):
    variants = {}
    for key in story_packet.KEYS:
        tag, group = key.split("_")
        mask = story_packet.SUBSETS[group]
        rows = sets[key]["response"]["rows"]
        start = sets[tag]["response"]["rows"]
        if style == "split":
            check_pair(start, sets[channels.PAIRS[tag]]["response"]["rows"], rows, mask)
        details = story_position.changes(start, rows)
        group_stats = story_packet_eval.aggregate(details, mask)
        replay = channels.mixed(start, rows, mask)
        plan = channels.story_recheck.decide(channels.p08_edit, replay)
        whole = sets[key]["plans"]["original"]
        variants[key] = dict(**compare(plan, whole), details=details, **group_stats)
    total = {}
    for suffix in ("roles", "other", ""):
        subset = [v for k, v in variants.items() if k.endswith(suffix)]
        data = [v["untouched"] for v in subset]
        ious = [v["iou"] for v in subset if v["iou"] is not None]
        n = sum(v["n"] for v in data)
        total[suffix or "all"] = dict(
            n=n,
            flips=sum(v["flips"] for v in data),
            mean_abs=sum(v["mean_abs"] * v["n"] for v in data) / n,
            same=sum(v["same"] for v in subset),
            count=len(subset),
            mean_iou=mean(ious) if ious else None,
            valid_iou=len(ious),
        )
    return dict(groups=total, comparisons=variants)


def summarize(sets, code, marks):
    result = {}
    for arm in run.ENDS:
        baseline = sets["joint"][arm]
        result[arm] = {}
        for style in run.STYLES:
            datum = sets[style][arm]
            metrics = {}
            for mode, plan in datum["plans"].items():
                base = baseline["plans"][mode]
                metrics[mode] = dict(
                    **story_factors_eval.metrics(code, plan, marks), vs_joint=compare(base, plan)
                )
            changes = story_position.changes(baseline["response"]["rows"], datum["response"]["rows"])
            result[arm][style] = dict(plans=metrics, cost=datum["response"]["cost"], changes=changes)
    return result


def evaluate():
    data = verified()
    metrics = {style: assess_reuse(data["P08"][style], style) for style in run.STYLES}
    prior = read(story_packet.ROOT.parent / "story_coupling" / "diagnosis.json")["results"]
    for k, row in metrics["joint"]["comparisons"].items():
        if row["same"] != prior[k]["new_only"]["exact"] or row["iou"] != prior[k]["new_only"]["iou"]:
            raise ValueError("Baseline changed")
    save(run.ROOT / "visibility.json", dict(data=digest(data), reuse=metrics))
    for style, rows in metrics.items():
        print(style, rows["groups"]["all"], flush=True)
    checks = {}
    labels = {}
    for code in data:
        marks = story_evidence.examples(code)
        labels[code] = digest(marks)
        checks[code] = summarize(data[code], code, marks)
        for arm, group in checks[code].items():
            for style, r in group.items():
                print(
                    code,
                    arm,
                    style,
                    {k: v["whole"] for k, v in r["plans"].items()},
                    r["cost"]["calls"],
                    round(r["cost"]["forward_s"], 2),
                    flush=True,
                )
    save(
        run.ROOT / "diagnosis.json",
        dict(
            official=False,
            scope="P05-0001 P08-0001 local diagnostics",
            data=digest(data),
            marks=labels,
            checks=checks,
            reuse=metrics,
        ),
    )


if __name__ == "__main__":
    evaluate()
