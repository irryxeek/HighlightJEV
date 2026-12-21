"""Local P05 A/B inspector with actual edit decisions, raw inputs and ordered dialogue evidence."""

import math
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import interview_grid as grid
from . import story_alone_plan as separate
from . import story_cut_audit as audit
from . import story_evidence as evidence
from . import story_isolation_plan as isolated
from . import story_slots as slots
from . import story_topic_plan as topic
from .p01_restart_view import emit
from .story_watch import thumbnail

DEST = slots.ROOT.parent / "viewer" / "story_chapters.html"
TEMPLATE = Path(__file__).with_suffix(".html")
TOPICS = isolated.TOPICS
VIEWS = ("auto", "manual")


def modes():
    old = isolated.old_runs()
    middle = isolated.locked()
    single = separate.locked()
    out = {}
    for family in VIEWS:
        for order in ("", "_reverse"):
            key = family + order
            label = "逆序" if order else "原序"
            out[key] = (topic, key, "五题合问 · " + label, old[key])
            out["blocks_" + key] = (isolated, "blocks_" + key, "分题注意力 · " + label, middle[key])
            out["three_" + key] = (separate, "three_" + key, "只问三章 · " + label, single[key])
        seq = separate.single(single, family)
        out["single_" + family] = (separate, "single_" + family, "逐章独立问", seq)
        for rule, name in [("count", "每章三段 · 仍偏好 53 秒"), ("both", "每章三段 · 偏好约 35 秒")]:
            k = rule + "_" + family
            out[k] = (slots, k, name, old[family])
    return out


def verify_archive(module):
    grid.ctx.check_resource()
    data = topic.frozen() if module is topic else grid.frozen(module)
    path = module.ROOT / "P05"
    report = read(path / "comparison.json")
    records = path / "delivery"
    reels = read(records / "movies.json")
    payload = read(records / "plans.json")
    physical = read(records / "unique/evidence.json")
    unique = read(records / "unique/plans.json")["plans"]
    if (
        report["official"]
        or report["proof"]["protocol"] != digest(data)
        or payload["seal"] != digest(data)
        or physical["plan"] != digest(unique)
        or set(physical["results"]) != set(unique)
    ):
        raise ValueError("Unverified chapter comparison")
    if module is slots:
        stats = read(records / "stats.json")
        if sum(r["unique"] for r in stats.values()) != len(unique):
            raise ValueError("Incomplete assembly")
    else:
        summary = read(records / "summary.json")
        if summary["delivery"] != digest(reels) or digest(report) != summary["report"]:
            raise ValueError("Mismatched audit")
    return data["timelines"]["330"], report["results"], reels, physical["results"]


def clip_map(plan, ids, items):
    clock = 0
    out = []
    all_ids = iter(ids)
    if len(ids) != len(plan["cuts"]):
        raise ValueError("Wrong number of cuts")
    for j, chapter in enumerate(plan["chapters"]):
        clock += plan["card_seconds"]
        for a, b in chapter["cuts"]:
            i = next(all_ids)
            if [a, b] != [items[i]["start"], items[i]["end"]] or chapter["id"] != TOPICS[j]:
                raise ValueError("Selected a different clip")
            out.append(dict(i=i, role=j, play=round(clock, 4)))
            clock += b - a
    if len(out) != len(ids) or abs(clock - 330) > 0.08:
        raise ValueError("Unequal length")
    return out


def verify_key(row, k, plan, score, clip, receipt):
    physical = receipt[clip["owner"]]["physical"]
    if (
        row["trace"]["path"] != score["indices"]
        or physical["sha256"] != clip["sha256"]
        or len(plan["cuts"]) != physical["clips"]
        or abs(clip["duration"] - 330) > 0.08
    ):
        raise ValueError(f"Invalid plan {k}")


def assemble():
    _, items = grid.inputs()
    scopes = {k: verify_archive(k) for k in (topic, isolated, separate, slots)}
    entries = modes()
    union = sorted({x for module, tag, _, _ in entries.values() for x in scopes[module][1][tag]["indices"]})
    marks = evidence.examples("P05")
    examples = audit.witnesses()
    ref = read(evidence.BASE / "p05/reference.json")
    points = [
        dict(key=v["id"], name=v["name"], parts=[z["meaning"] for z in v["parts"]]) for v in ref["points"]
    ]
    lines = {}
    pics = {}
    for i in union:
        grid.ctx.check_resource()
        info = items[i]
        frames = []
        for frame in info["frames"]:
            key = frame["sha256"]
            if file_digest(Path(frame["path"])) != key:
                raise RuntimeError("Frame changed")
            if key not in pics:
                pics[key] = thumbnail(frame)
            frames.append([key, frame["pts"]])
        if len(frames) != 8:
            raise ValueError("Expected eight frames")
        hits = sorted(
            {k.rsplit("-", 1)[0] for k, (a, b) in marks.items() if info["start"] <= a < b <= info["end"]}
        )
        words = {k: info["words"][k] for k in ("before", "inside", "after")}
        partials = [r for r in audit.fragments(info["start"], info["end"], examples) if not r["full"]]
        lines[i] = dict(
            start=info["start"], end=info["end"], words=words, frames=frames, hits=hits, partials=partials
        )
    result = {}
    seen = {}
    for key, (module, tag, label, run) in entries.items():
        raw, metrics, clips, physical = scopes[module]
        item = raw[tag]
        plan = item["plan"]
        row = metrics[tag]
        clip = clips[tag]
        verify_key(item, tag, plan, row, clip, physical)
        path = Path(clip["path"])
        if path not in seen:
            seen[path] = file_digest(path)
        if clip["sha256"] != seen[path]:
            raise ValueError("Modified delivered movie")
        choices = clip_map(plan, row["indices"], items)
        numbers = row["chapter"]
        found = sorted({p for c in choices for p in lines[c["i"]]["hits"] if p.startswith("ABC"[c["role"]])})
        if found != sorted(numbers["parts"]):
            raise ValueError("Mismatch in role-specific coverage")
        output = {}
        for i in union:
            r = run["rows"][i]
            if r["index"] != i:
                raise ValueError("Changed candidate order")
            tri = [r["scores"][t] for t in TOPICS]
            if any(not math.isclose(sum(x.values()), 1, abs_tol=1e-4) for x in tri):
                raise ValueError("Decision mass mismatch")
            output[i] = [[round(x[f], 6) for f in ("yes", "no", "unclear")] for x in tri]
        family = "auto" if "auto" in key else "manual"
        result[key] = dict(
            name=("自动题" if family == "auto" else "手写题") + " · " + label,
            family=family,
            selected=choices,
            parts=found,
            pairs=numbers["counts"][2],
            movie=path.as_uri(),
            answers=output,
            forward=round(run["cost"]["forward_s"], 2),
        )
    source = grid.ctx.pilot.inputs("P05")[0]
    if file_digest(source) != grid.ctx.base.frozen("P05")["inputs"]["source"]:
        raise ValueError("Changed interview input")
    prompts = read(isolated.ROOT / "inputs.json")["prompts"]
    questions = {k: [prompts[k]["questions"][t + "0"] for t in TOPICS] for k in VIEWS}
    return dict(
        clips=lines,
        views=result,
        reference=points,
        images=pics,
        questions=questions,
        titles=read(topic.ROOT / "inputs.json")["chapters"],
        source=source.as_uri(),
    )


if __name__ == "__main__":
    data = assemble()
    print(len(data["clips"]), len(data["images"]), len(data["views"]))
    emit(TEMPLATE, DEST, data)
