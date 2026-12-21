"""Measure edit dependence on role answers before comparing with local anchors."""

import argparse
import random
from pathlib import Path
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_choice as choice
from .local_p01_arms import check_time

ROOT = choice.DEST.parent / "role_null"
PROTOCOL = Path(__file__).with_name("story_null_1220.md")
BASE_SEED = 20261220
ROLE_ORDER = {
    "P05": ("chemistry", "hall", "davis"),
    "P08": ("identity", "goal", "conflict", "choice", "consequence", "ending"),
}


def mapping(rows, seed, bins):
    if not rows or bins < 1 or rows[-1]["end"] <= 0:
        raise ValueError("Invalid timeline")
    result = list(range(len(rows)))
    blocks = [[] for _ in range(bins)]
    rng = random.Random(seed)
    for i, r in enumerate(rows):
        center = (r["start"] + r["end"]) / 2
        blocks[min(bins - 1, int(center * bins / rows[-1]["end"]))].append(i)
    for block in blocks:
        others = block.copy()
        rng.shuffle(others)
        for dst, src in zip(block, others, strict=True):
            result[dst] = src
    return result


def change(rows, roles, method, step):
    indices = list(range(len(rows)))
    alt = roles
    if method in ("local", "global"):
        indices = mapping(rows, BASE_SEED + step, 10 if method == "local" else 1)
    elif method == "rotate":
        if not 0 < step < len(roles):
            raise ValueError("Invalid offset")
        alt = roles[step:] + roles[:step]
    elif method != "mean":
        raise ValueError("Invalid experiment")
    avg = (
        {k: {y: mean(r["scores"][k][y] for r in rows) for y in ("yes", "no", "unclear")} for k in roles}
        if method == "mean"
        else {}
    )
    outputs = []
    for r, j in zip(rows, indices, strict=True):
        new = dict(r["scores"])
        for k, k2 in zip(roles, alt, strict=True):
            new[k] = avg[k] if avg else rows[j]["scores"][k2]
        outputs.append(dict(r, scores=new))
    return outputs


def fields(plan):
    return {"cuts": plan["cuts"], "chapters": [[r["id"], r["cuts"]] for r in plan.get("chapters", [])]}


def plan(code):
    folder = ROOT / code
    src = choice.ORIGINS["manual"] / code
    fixed = read(choice.DEST / code / "plans.json")["plans"]
    mod = choice.TASKS[code]
    raw = read(src / "scores.json")
    rows = raw["rows"]
    ref = read(src / "plan.json")
    if (
        digest(rows) != ref["decisions"]
        or file_digest(mod.__file__) != ref["policy"]
        or mod.pick(rows) != fixed["manual"]
    ):
        raise ValueError("Historical editor changed")
    roles = ROLE_ORDER[code]
    signature = {
        "protocol": file_digest(PROTOCOL),
        "baseline": digest(fixed),
        "roles": list(roles),
        "editor": ref["policy"],
        "answers": digest(rows),
        "analysis": file_digest(__file__),
    }
    save(folder / "manifest.json", signature)
    trials = {}
    for action, steps in [
        ("mean", [0]),
        ("rotate", range(1, len(roles))),
        ("global", range(100)),
        ("local", range(100)),
    ]:
        batch = []
        for i in steps:
            check_time()
            path = folder / "trials" / f"{action}_{i:03}.json"
            if not path.exists():
                changed = change(rows, roles, action, i)
                try:
                    selected = fields(mod.pick(changed))
                except ValueError as err:
                    if not str(err).startswith(("No feasible ", "No eligible ")):
                        raise
                    selected = None
                item = {"signature": digest(signature), "action": action, "step": i, "selection": selected}
                save(path, dict(item=item, seal=digest(item)))
            obj = read(path)
            x = obj["item"]
            if (
                x["signature"] != digest(signature)
                or x["step"] != i
                or x["action"] != action
                or digest(x) != obj["seal"]
            ):
                raise ValueError("Invalid replay")
            batch.append(x["selection"])
        trials[action] = batch
        print(code, action, len(batch), flush=True)
    save(
        folder / "plans.json",
        dict(inputs=digest(signature), trials=trials, prior={k: fields(p) for k, p in fixed.items()}),
    )


def measure(selection, base, labels):
    from . import local_p05 as interview
    from . import story_evidence as evidence

    selected, original = selection["cuts"], base["cuts"]
    metrics = interview.overlap(original, selected)
    full = evidence.trace(selected, labels)
    count = len(full["complete"])
    seconds = full["intersection_seconds"]
    if selection["chapters"]:
        if [ch[0] for ch in selection["chapters"]] != list(ROLE_ORDER["P05"]):
            raise ValueError("Invalid chapter order")
        parts = [
            evidence.trace(cuts, {k: v for k, v in labels.items() if k.startswith(letter)})
            for letter, (_, cuts) in zip("ABC", selection["chapters"], strict=True)
        ]
        count = sum(len(p["complete"]) for p in parts)
        seconds = sum(p["intersection_seconds"] for p in parts)
    return {
        "same": int(selection == base),
        "iou": metrics["iou"],
        "retained": metrics["reference_coverage"],
        "seconds": full["selected_seconds"],
        "number": len(selected),
        "whole": count,
        "fraction": round(seconds / full["selected_seconds"], 8),
    }


def evaluate(code):
    import numpy as np

    from . import story_evidence as evidence

    path = ROOT / code
    data = read(path / "plans.json")
    if data["inputs"] != digest(read(path / "manifest.json")):
        raise ValueError("Invalid signature")
    base = data["prior"]["manual"]
    labels = evidence.examples(code)
    summary = {}
    for name, batch in ({k: [x] for k, x in data["prior"].items()} | data["trials"]).items():
        stats = [measure(p, base, labels) for p in batch if p]
        if not stats:
            raise ValueError("All trials failed")
        row = {"attempted": len(batch), "feasible": len(stats), "same": sum(m["same"] for m in stats)}
        for k in ("iou", "retained", "seconds", "number", "whole", "fraction"):
            values = [m[k] for m in stats]
            row[k] = dict(
                avg=round(mean(values), 5), p10_p50_p90=np.quantile(values, [0.1, 0.5, 0.9]).round(5).tolist()
            )
        summary[name] = row
        print(
            code,
            name,
            len(stats),
            row["same"],
            [row[k]["avg"] for k in ("iou", "retained", "seconds", "number", "whole", "fraction")],
        )
    save(
        path / "report.json",
        dict(official=False, edl_only=True, labels=digest(labels), inputs=digest(data), groups=summary),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["plan", "evaluate"])
    p.add_argument("code", choices=ROLE_ORDER)
    args = p.parse_args()
    check_time()
    (plan if args.mode == "plan" else evaluate)(args.code)
