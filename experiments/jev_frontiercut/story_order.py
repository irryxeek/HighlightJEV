"""Reconstruct existing P05/P08 answer orders. Never render or infer."""

import argparse
from pathlib import Path

from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_order
from . import story_choice as choice
from .local_p01_arms import check_time

ROOT = choice.DEST.parent / "story_order"
PROTOCOL = Path(__file__).with_name("story_order_1220.md")


def recover(row, questions, direct=False):
    key = row["key"]
    bank = read(api.ROOT / "raw" / (key + ".json"))
    record = bank["output"]
    before = record["questions"]
    if (
        digest(record) != bank["sha256"]
        or record["key"] != key
        or before != questions
        or list(before) != list(questions)
        or any(list(v["criteria"]) != list(questions[k]["criteria"]) for k, v in before.items())
    ):
        raise ValueError("Question sequence mismatch")
    old = {"keep": row["probabilities"]} if direct else row["scores"]
    split = {
        role: p01_order.variants([record["answers"][role + str(i)]["probabilities"] for i in range(3)])
        for role in old
    }
    data = {policy: {role: d[policy] for role, d in split.items()} for policy in p01_order.GROUPS}
    if data["all"] != old:
        raise ValueError("Mean did not match the frozen scores")
    return data


def generate(code):
    p = choice.DEST / code
    check_time()
    mod = choice.TASKS[code]
    original = read(p / "plans.json")
    proof = read(p / "inputs.json")
    if original["inputs"] != digest(proof):
        raise ValueError("Old plans changed")
    cache = {}
    for mode, folder in choice.ORIGINS.items():
        inputs = read(folder / code / "inputs.json")
        raw = read(folder / code / "scores.json")
        if (
            raw["seal"] != digest(inputs)
            or proof["prior"][mode] != file_digest(folder / code / "scores.json")
            or read(folder / code / "plan.json")["policy"] != file_digest(mod.__file__)
        ):
            raise ValueError("Source or editing code changed")
        rows = raw["rows"]
        cache[mode] = (rows, [recover(x, inputs["questions"]) for x in rows])
    direct = read(p / "direct.json")
    if direct["inputs"] != digest(proof) or original["direct"] != digest(direct["rows"]):
        raise ValueError("Single question drift")
    cache["single"] = (cache["manual"][0], [recover(x, proof["question"], True) for x in direct["rows"]])
    records = {}
    for mode, (rows, responses) in cache.items():
        output = {}
        for policy in p01_order.GROUPS:
            check_time()
            if mode == "single":
                rank = [choice.value(code, z[policy]["keep"]) for z in responses]
                selected, _ = choice.transplant(code, rows, rank)
            else:
                selected = [dict(x, scores=p[policy]) for x, p in zip(rows, responses, strict=True)]
            try:
                plan = mod.pick(selected)
            except ValueError as exc:
                if str(exc) not in (
                    "No eligible three-chapter plan in the requested duration",
                    "No feasible 180-300 second story. Inspect coverage and source quality.",
                ):
                    raise
                plan = None
            if policy == "all" and plan != original["plans"][mode]:
                raise ValueError("Cannot reproduce the editorial choices")
            output[policy] = plan
        records[mode] = output
    save(
        ROOT / code / "plans.json",
        dict(source=digest(original), protocol=file_digest(PROTOCOL), plans=records),
    )


def inspect_plan(code, base, trial, examples):
    from . import local_p05, story_cues, story_evidence

    if trial is None:
        return {"feasible": False}
    compare = local_p05.overlap(base["cuts"], trial["cuts"])
    row = dict(
        feasible=True,
        iou=compare["iou"],
        same=base["cuts"] == trial["cuts"],
        seconds=compare["selected_seconds"] + trial.get("card_seconds", 0) * len(trial.get("chapters", [])),
    )
    if code == "P05":
        inter, union = 0, 0
        for a, b in zip(base["chapters"], trial["chapters"], strict=True):
            if a["id"] != b["id"]:
                raise ValueError("Chapter order changed")
            z = local_p05.overlap(a["cuts"], b["cuts"])
            inter += z["intersection_seconds"]
            union += z["union_seconds"]
            row["same"] &= a["cuts"] == b["cuts"]
        row.update(chapter_iou=inter / union, whole=story_cues.measure(trial, examples)["whole"])
    else:
        row.update(whole=len(story_evidence.trace(trial["cuts"], examples)["complete"]))
    return row


def audit(code):
    from . import story_evidence

    data = read(ROOT / code / "plans.json")
    if data["source"] != digest(read(choice.DEST / code / "plans.json")) or data["protocol"] != file_digest(
        PROTOCOL
    ):
        raise ValueError("Unmatched plan archive")
    examples = story_evidence.examples(code)
    result = {}
    for mode, plans in data["plans"].items():
        rows = {k: inspect_plan(code, plans["all"], plan, examples) for k, plan in plans.items()}
        result[mode] = rows
        print(
            code,
            mode,
            [(round(r["iou"], 3), r["whole"], r["same"]) if r["feasible"] else None for r in rows.values()],
        )
    save(
        ROOT / code / "summary.json",
        dict(
            official=False, scope="plan only", plans=digest(data), examples=digest(examples), results=result
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("plan", "audit"))
    mode = parser.parse_args().action
    for task in ("P05", "P08"):
        (generate if mode == "plan" else audit)(task)
