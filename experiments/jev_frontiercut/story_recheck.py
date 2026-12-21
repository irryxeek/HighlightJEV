"""Replay second opinions on kept or omitted clips. Only audit() can see examples."""

import argparse
from math import isclose
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_choice, story_null, story_position
from .local_p01_arms import check_time

ROOT = story_position.ROOT.parent / "story_recheck"
PROTOCOL = Path(__file__).with_name("story_recheck_1220.md")
SCOPES = ("none", "kept", "omitted", "all")


def chosen(plan, rows):
    """A joined shot may contain more than one decision in the source timeline."""
    if "chapters" in plan:
        indices = [n for ch in plan["chapters"] for i, j in ch["rows"] for n in range(i, j + 1)]
    else:
        indices = [beat["index"] for beat in plan["beats"]]
    visible = [
        n for n, row in enumerate(rows) if any(a <= row["start"] < row["end"] <= b for a, b in plan["cuts"])
    ]
    if not indices or indices != visible:
        raise ValueError("Selected rows and edit times disagree")
    return set(indices)


def average(a, b):
    if set(a) != set(b) or not a:
        raise ValueError("Different question identifiers")
    out = {}
    for role, p in a.items():
        q = b[role]
        for v in (p, q):
            if (
                set(v) != {"yes", "no", "unclear"}
                or not all(0 <= x <= 1 for x in v.values())
                or not isclose(sum(v.values()), 1.0, abs_tol=1e-5)
            ):
                raise ValueError("Invalid answer probabilities")
        out[role] = {k: (p[k] + q[k]) / 2 for k in p}
    return out


def recheck(rows, second, ids):
    if not set(ids).issubset(range(len(rows))):
        raise ValueError("Invalid review subset")
    result = []
    for i, (x, y) in enumerate(zip(rows, second, strict=True)):
        if any(x[k] != y[k] for k in ("start", "end", "asr")):
            raise ValueError("Candidate evidence changed")
        if i in ids:
            result.append(dict(x, key=None, scores=average(x["scores"], y["scores"])))
        else:
            result.append(x)
    return result


def decide(mod, rows):
    try:
        return mod.pick(rows)
    except ValueError as exc:
        if str(exc) not in (
            "No eligible three-chapter plan in the requested duration",
            "No feasible 180-300 second story. Inspect coverage and source quality.",
        ):
            raise
        return None


def sessions(mod, rows, other, initial):
    selected = chosen(initial, rows)
    ids = set(range(len(rows)))
    out = {}
    for name, scope in zip(SCOPES, (set(), selected, ids - selected, ids), strict=True):
        check_time()
        result = initial if not scope else decide(mod, recheck(rows, other, scope))
        out[name] = dict(rechecked=sorted(scope), plan=result)
    return out


def plan(code):
    folder = story_position.ROOT / code
    src = read(folder / "plans.json")
    cfg = read(folder / "inputs.json")
    mod = story_choice.TASKS[code]
    if (
        src["inputs"] != digest(cfg)
        or cfg["policy"] != file_digest(mod.__file__)
        or cfg["protocol"] != file_digest(story_position.PROTOCOL)
    ):
        raise ValueError("Source protocol or selection program changed")
    data = {}
    for tag, item in src["plans"].items():
        check_time()
        doc = read(folder / (tag + ".json"))
        if (
            doc.pop("seal") != src["inputs"]
            or digest(doc) != item["answers"]
            or mod.pick(doc["rows"]) != item["plan"]
        ):
            raise ValueError("Source decisions do not reproduce")
        data[tag] = doc["rows"]
    records = {}
    for kind in story_choice.ORIGINS:
        key = kind + "_old"
        for layout in ("reversed", "grouped"):
            name = kind + "_" + layout
            a = sessions(mod, data[key], data[name], src["plans"][key]["plan"])
            b = sessions(mod, data[name], data[key], src["plans"][name]["plan"])
            if a["all"] != b["all"]:
                raise ValueError("The full mean is not symmetric")
            records[name] = dict(original=a, other=b)
    save(
        ROOT / code / "plans.json", dict(source=digest(src), protocol=file_digest(PROTOCOL), records=records)
    )


def compare(code, a, b):
    from .local_p05 import overlap

    if a is None or b is None:
        return dict(feasible=False)
    if code == "P05":
        pairs = list(zip(a["chapters"], b["chapters"], strict=True))
        if any(x["id"] != y["id"] for x, y in pairs):
            raise ValueError("Chapter mismatch")
        scores = [overlap(x["cuts"], y["cuts"]) for x, y in pairs]
    else:
        scores = [overlap(a["cuts"], b["cuts"])]
    common = sum(q["intersection_seconds"] for q in scores)
    union = sum(q["union_seconds"] for q in scores)
    return dict(
        feasible=True,
        iou=common / union,
        same=story_null.fields(a) == story_null.fields(b),
        only_first=sum(q["reference_seconds"] for q in scores) - common,
        only_second=sum(q["selected_seconds"] for q in scores) - common,
    )


def audit(code):
    from . import story_evidence, story_order, story_trace

    root = ROOT / code
    doc = read(root / "plans.json")
    if doc["protocol"] != file_digest(PROTOCOL) or doc["source"] != digest(
        read(story_position.ROOT / code / "plans.json")
    ):
        raise ValueError("Inputs changed")
    examples = story_evidence.examples(code)
    summary = {}
    for tag, pair in doc["records"].items():
        check_time()
        full = pair["original"]["all"]["plan"]
        out = {}
        for scope in SCOPES:
            x, y = (arm[scope]["plan"] for arm in pair.values())
            row = dict(between=compare(code, x, y))
            for start, arms in pair.items():
                trial = arms[scope]["plan"]
                base = arms["none"]["plan"]
                row[start] = dict(
                    calls=len(arms[scope]["rechecked"]),
                    vs_full=compare(code, trial, full),
                    vs_first=story_order.inspect_plan(code, base, trial, examples),
                    delta=story_trace.diff(trial, full) if trial and full else None,
                )
            out[scope] = row
            print(
                code,
                tag,
                scope,
                round(row["between"].get("iou", -1) * 100, 2),
                [
                    (
                        row[k]["calls"],
                        round(row[k]["vs_full"].get("iou", -1) * 100, 2),
                        row[k]["vs_first"].get("whole"),
                    )
                    for k in pair
                ],
                flush=True,
            )
        summary[tag] = out
    save(
        root / "audit.json",
        dict(
            plans=digest(doc),
            anchors=digest(examples),
            results=summary,
            scope="EDL replay, not newly rendered",
            official=False,
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code", choices=["P05", "P08"])
    parser.add_argument("stage", choices=["plan", "audit"])
    args = parser.parse_args()
    (plan if args.stage == "plan" else audit)(args.code)
