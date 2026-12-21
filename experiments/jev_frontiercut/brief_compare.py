"""比较相同输入的两次初剪。只统计选段与时间结构，不能据此判定内容优劣。"""

import argparse
import math
from collections import Counter
from itertools import pairwise
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import pilot
from .briefs import union
from .render import TOLERANCE

ROOT = pilot.ROOT.parent / "jev_frontiercut_brief_v1"
LIMITS = {"P05": (300, 360), "P08": (180, 300)}


def _selected(code, plan, rows):
    """IDs are zero-based positions in the original candidate array, before merging."""
    if not plan["cuts"]:
        return []
    ids = []
    if code == "P05":
        for chapter in plan["chapters"]:
            for first, last in chapter["rows"]:
                if not 0 <= first <= last < len(rows):
                    raise ValueError("Invalid chapter rows")
                ids.extend(range(first, last + 1))
    else:
        ids = [entry["index"] for entry in plan["kept" if code == "P01" else "beats"]]
    if not ids or any(not 0 <= i < len(rows) for i in ids):
        raise ValueError("Invalid candidate index")
    if any(not any(a <= rows[i]["start"] < rows[i]["end"] <= b for a, b in plan["cuts"]) for i in ids):
        raise ValueError("Selected candidate outside cuts")
    return ids


def _seconds(cuts):
    return math.fsum(b - a for a, b in cuts)


def _coverage(old, new):
    """Partition the union at every endpoint. Never double count replayed time."""
    a, b = union(old), union(new)
    lost, gained, shared = [], [], []
    for left, right in pairwise(sorted({t for cut in a + b for t in cut})):
        before = any(start <= left < end for start, end in a)
        after = any(start <= left < end for start, end in b)
        if before and after:
            shared.append([left, right])
        elif before:
            lost.append([left, right])
        elif after:
            gained.append([left, right])
    total = _seconds(union(a + b))
    return dict(
        source_iou=round(_seconds(shared) / total, 8) if total else None,
        union_seconds=round(total, 8),
        shared_seconds=round(_seconds(shared), 8),
        lost_seconds=round(_seconds(lost), 8),
        gained_seconds=round(_seconds(gained), 8),
        shared_intervals=union(shared),
        lost_intervals=union(lost),
        gained_intervals=union(gained),
    )


def _structure(cuts, words, end):
    """Count internal source endpoints strictly inside an ASR word, once per timestamp."""
    if any(not 0 <= a < b <= end for a, b in cuts):
        raise ValueError("Cut outside candidate timeline")
    merged = union(cuts)
    boundaries = {t for c in cuts for t in c if 0 < t < end}
    split = sorted(t for t in boundaries if any(a < t < b for a, b, _ in words))
    gaps = [right[0] - left[1] for left, right in pairwise(merged)]
    return dict(
        source_seconds=round(_seconds(merged), 8),
        repeated_seconds=round(_seconds(cuts) - _seconds(merged), 8),
        out_of_order=sum(right[0] < left[0] for left, right in pairwise(cuts)),
        longest_gap_seconds=round(max(gaps, default=0), 8),
        internal_boundaries=len(boundaries),
        word_splits=len(split),
        split_times=split,
    )


def _load(folder, code, asr):
    inputs = read(folder / "inputs.json")
    meta = inputs["meta"]
    scores = read(folder / "scores.json")
    record = read(folder / "plan.json")
    rows, plan = scores["rows"], record["plan"]
    if (
        meta["id"] != code + "-0001"
        or meta["asr"] != digest(asr)
        or not digest(inputs) == scores["seal"] == record["seal"]
        or record["decisions"] != digest(rows)
        or not rows
    ):
        raise ValueError(f"Inconsistent input or plan in {folder}")
    observed = [(r["start"], r["end"], r["asr"]) for r in rows]
    match = (
        meta,
        inputs["model"],
        inputs["observations"],
        inputs["order"],
        inputs["options"],
        record["policy"],
        digest(observed),
    )
    cuts = plan["cuts"]
    path = folder / "submission/result.mp4"
    sidecar = path.with_suffix(".mp4.json")
    duration = None
    if cuts:
        info = read(sidecar)
        cards = len(plan.get("chapters", [])) * plan.get("card_seconds", 0)
        duration = info["duration"]
        if (
            info["source_sha256"] != meta["source"]
            or (info["plan"] != plan if code == "P05" else info["cuts"] != cuts)
            or not abs(duration - _seconds(cuts) - cards) <= TOLERANCE
            or info["output_sha256"] != file_digest(path)
        ):
            raise ValueError(f"Export does not match plan in {folder}")
    elif path.exists() or sidecar.exists():
        raise ValueError(f"Unexpected export for empty plan in {folder}")
    bounds = LIMITS.get(code)
    return match, dict(
        status=plan.get("status", "exported" if cuts else "no_feasible_plan"),
        selected_ids=_selected(code, plan, rows),
        cuts=cuts,
        duration=duration,
        duration_ok=None if not bounds or duration is None else bounds[0] <= duration <= bounds[1],
        **_structure(cuts, asr["words"], rows[-1]["end"]),
    )


def _changed(old, new):
    removed = Counter(map(tuple, old)) - Counter(map(tuple, new))
    return [list(cut) for cut in removed.elements()]


def compare(old: Path, new: Path):
    report = {}
    for code in pilot.CODES:
        asr = read(old / "words" / f"{code}.json")
        left, a = _load(old / code, code, asr)
        right, b = _load(new / code, code, asr)
        if left != right:
            raise ValueError(f"Unmatched inputs for {code}")
        before, after = set(a["selected_ids"]), set(b["selected_ids"])
        report[code] = dict(
            old=a,
            new=b,
            shared_ids=sorted(before & after),
            lost_ids=sorted(before - after),
            gained_ids=sorted(after - before),
            removed_cuts=_changed(a["cuts"], b["cuts"]),
            added_cuts=_changed(b["cuts"], a["cuts"]),
            **_coverage(a["cuts"], b["cuts"]),
        )
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", type=Path, default=pilot.ROOT)
    parser.add_argument("--new", type=Path, default=ROOT)
    args = parser.parse_args()
    results = compare(args.old, args.new)
    save(args.new / "comparison.json", results)
    for name, item in results.items():
        print(
            name,
            item["new"]["status"],
            "原片时间交并比",
            item["source_iou"],
            "删去",
            item["lost_seconds"],
            "秒，新增",
            item["gained_seconds"],
            "秒",
        )
