"""Mask crossover at six matched anchors per source. No labels."""

from collections import Counter
from itertools import permutations
from time import perf_counter

from highlightjev.campaign import atomic, read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.inference import request
from highlightjev.joint_edit.planner import explain

from .attribution import merged
from .balance import combine
from .base import FOLDER, payment_free_gpu
from .fresh import ROOT, cohort, folder
from .probes import check_answers, predict, processor, signature
from .replay import plan, save, versions
from .rotation import cycle, direction

ARMS = {
    "joint": ("bbox_blocks", 0),
    "separate": ("question_blocks", 0),
    "joint_shift": ("bbox_blocks", 2),
    "separate_shift": ("question_blocks", 2),
}
ORDERS = list(permutations(ARMS))


def compute(engine, g, e, idx, two_masks_only=False):
    d = folder(g, e)
    raw = read(d / "frames.json")
    frames = raw["frames"]
    assert raw["sha256"] == digest([g["media_sha256"], e, frames]) and len(frames) == 14
    if any(file_digest(f["path"]) != f["sha256"] for f in frames):
        raise ValueError("Media corruption")
    req = request(g, e, frames)
    compiler = None
    out = {}
    costs = {}
    order = (
        ORDERS[idx % 24]
        if not two_masks_only
        else (("joint", "separate") if idx % 2 == 0 else ("separate", "joint"))
    )
    for name in order:
        mask, n = ARMS[name]
        modified = cycle(req, n)
        path = d / (name + ".json")
        sig = digest([raw["sha256"], signature(modified, frames), mask])
        if not path.exists():
            if engine is None:
                raise FileNotFoundError(path)
            if compiler is None:
                compiler = processor(engine, req, frames)
            engine.model.full_attention_mask = mask
            item = predict(engine, modified, compiler)
            check_answers(modified, item["answers"])
            atomic(path, dict(item, signature=sig, mask=mask))
        row = read(path)
        if row["signature"] != sig or row["mask"] != mask:
            raise ValueError(path)
        check_answers(modified, row["answers"])
        out[name] = explain(
            dict(meta=dict(t=e["core_start"], event=e["id"]), answers=row["answers"]), g["duration"]
        )
        costs[name] = row["forward_s"]
    out["only_value"] = merged(out["joint"], out["separate"], True, False)
    out["only_cut"] = merged(out["joint"], out["separate"], False, True)
    if not two_masks_only:
        out["averaged"] = combine([out["joint"], out["joint_shift"]])
    return out, costs


def control(game):
    clips = [
        dict(start=e["core_start"] - 4, end=e["core_start"] + 6, event=e["id"], name="center")
        for e in sorted(game["events"][:3], key=lambda x: x["core_start"])
    ]
    return dict(seconds=30, clips=clips)


def compare_orders(gameset):
    result = {}
    for name in ["joint", "separate"]:
        counts = Counter()
        for methods in gameset.values():
            a, b = methods[name], methods[name + "_shift"]
            counts["playlist_changes"] += versions(a["plan"]) != versions(b["plan"])
            for x, y in zip(a["events"], b["events"], strict=True):
                counts["direction_changes"] += direction(x["cuts"]) != direction(y["cuts"])
                counts["retention_changes"] += (x["retain"] > 0.5) != (y["retain"] > 0.5)
                for k, c in x["cuts"].items():
                    counts["versions"] += 1
                    counts["gate_changes"] += (c["complete"] >= 0.5) != (y["cuts"][k]["complete"] >= 0.5)
        result[name] = counts
    return result


def run(engine):
    start = perf_counter()
    out = {}
    totals = Counter()
    for i, g in enumerate(cohort()):
        methods = {}
        for j, e in enumerate(g["events"]):
            scores, costs = compute(engine, g, e, i * 6 + j)
            totals.update(costs)
            for arm, row in scores.items():
                methods.setdefault(arm, {"events": []})["events"].append(row)
        for a in methods.values():
            a["plan"] = plan(a["events"])
        methods["fixed"] = {"plan": control(g)}
        out[g["vid"]] = methods
        print(i + 1, g["vid"], round(perf_counter() - start, 2), flush=True)
    assert len(out) == 64
    save(ROOT / "decisions.json", out)
    result = dict(
        sha256=digest(out),
        source_manifest=read(FOLDER / "replication_set.json")["sha256"],
        measured_forward_s=totals,
        sensitivity=compare_orders(out),
        human_preference=None,
    )
    save(FOLDER / "replication_seal.json", result)
    print(result)


if __name__ == "__main__":
    import sys

    run(None if "--read-only" in sys.argv else payment_free_gpu())
