"""Verify replacements after the original recheck using cached answers only."""

import argparse
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_choice, story_position, story_recheck
from .local_p01_arms import check_time

PROTOCOL = Path(__file__).with_name("story_followup_1220.md")


def follow(rows, second, initial, select):
    reviewed = set()
    steps = []
    current = initial
    while current is not None:
        todo = story_recheck.chosen(current, rows) - reviewed
        if not todo:
            break
        reviewed.update(todo)
        current = select(story_recheck.recheck(rows, second, reviewed))
        steps.append(dict(added=sorted(todo), plan=current))
    return dict(steps=steps, rechecked=sorted(reviewed), plan=current)


def plan(code):
    folder = story_position.ROOT / code
    cfg = read(folder / "inputs.json")
    src = read(folder / "plans.json")
    mod = story_choice.TASKS[code]
    if (
        cfg["policy"] != file_digest(mod.__file__)
        or src["inputs"] != digest(cfg)
        or cfg["protocol"] != file_digest(story_position.PROTOCOL)
    ):
        raise ValueError("Input drift")
    data = {}
    for tag, orig in src["plans"].items():
        doc = read(folder / (tag + ".json"))
        if doc.pop("seal") != src["inputs"] or digest(doc) != orig["answers"]:
            raise ValueError("Source answers changed")
        data[tag] = doc["rows"]

    def select(rows):
        check_time()
        return story_recheck.decide(mod, rows)

    records = {}
    for kind in story_choice.ORIGINS:
        a = kind + "_old"
        for layout in ("reversed", "grouped"):
            b = kind + "_" + layout
            records[b] = {
                side: follow(data[k], data[j], src["plans"][k]["plan"], select)
                for side, k, j in (("original", a, b), ("other", b, a))
            }
    save(
        story_recheck.ROOT / code / "followup.json",
        dict(source=digest(src), protocol=file_digest(PROTOCOL), records=records),
    )


def audit(code):
    from . import story_evidence, story_order, story_trace

    root = story_recheck.ROOT / code
    original = read(root / "plans.json")
    doc = read(root / "followup.json")
    if (
        doc["protocol"] != file_digest(PROTOCOL)
        or original["protocol"] != file_digest(story_recheck.PROTOCOL)
        or doc["source"] != original["source"]
        or doc["source"] != digest(read(story_position.ROOT / code / "plans.json"))
    ):
        raise ValueError("Changed protocol or answers")
    examples = story_evidence.examples(code)
    results = {}
    for tag, pair in doc["records"].items():
        check_time()
        group = original["records"][tag]
        full = group["original"]["all"]["plan"]
        comp = story_recheck.compare(code, pair["original"]["plan"], pair["other"]["plan"])
        out = {"between": comp}
        for side, record in pair.items():
            first = group[side]["kept"]
            step = record["steps"][0]
            if (
                step["added"] != first["rechecked"]
                or step["plan"] != first["plan"]
                or len(record["rechecked"]) != sum(len(s["added"]) for s in record["steps"])
            ):
                raise ValueError("First step changed or duplicate requests")
            current = record["plan"]
            base = group[side]["none"]["plan"]
            out[side] = dict(
                budget=[len(s["added"]) for s in record["steps"]],
                vs_full=story_recheck.compare(code, current, full),
                vs_first=story_order.inspect_plan(code, base, current, examples),
                delta=story_trace.diff(current, full) if current and full else None,
            )
            print(
                code,
                tag,
                side,
                out[side]["budget"],
                "cross",
                round(comp.get("iou", -1) * 100, 2),
                "vs all",
                round(out[side]["vs_full"].get("iou", -1) * 100, 2),
                "whole",
                out[side]["vs_first"].get("whole"),
                flush=True,
            )
        results[tag] = out
    save(
        root / "followup_audit.json",
        dict(
            plans=digest(doc),
            baseline=digest(original),
            anchors=digest(examples),
            results=results,
            official=False,
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code", choices=["P05", "P08"])
    parser.add_argument("stage", choices=["plan", "audit"])
    args = parser.parse_args()
    (plan if args.stage == "plan" else audit)(args.code)
