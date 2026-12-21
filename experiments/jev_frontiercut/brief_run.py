"""Deliver locked policy A/B cuts. No new source sampling or ASR and no prompt hand edits."""

import argparse
import importlib
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local, pilot, render
from .brief_parse import OPTIONS, OUT, REVISION, STEM, SYSTEM, parse

PROTOCOL = Path(__file__).with_name("brief_protocol.md")


def compile_spec(brief, fields):
    checks = brief["checks"]
    if len(checks) != len(fields):
        raise ValueError("Incompatible number of evidence slots")
    goal = brief["goal"].strip()
    if brief["exclude"].strip():
        goal += " Exclude: " + brief["exclude"].strip()
    return goal, {k: (STEM + c["claim"].strip(), dict(OPTIONS)) for k, c in zip(fields, checks, strict=True)}


def prepare(code, cache):
    base = pilot.ROOT / code
    root = OUT / code
    mod = importlib.import_module(f"jev_frontiercut.{code.lower()}_edit")
    source, dur, words, meta = pilot.inputs(code)
    old = read(base / "inputs.json")
    plan = read(base / "plan.json")
    archive = read(base / "scores.json")
    old_rows = archive["rows"]
    check = read(base / "frames.json")
    if (
        old["meta"] != meta
        or old["model"] != cache.model
        or digest(old) != archive["seal"]
        or plan["seal"] != archive["seal"]
        or plan["decisions"] != digest(old_rows)
        or plan["policy"] != file_digest(mod.__file__)
        or check["stamp"]["meta"] != meta
        or check["digest"] != digest(check["sets"])
        or digest(mod.pick(old_rows)) != digest(plan["plan"])
    ):
        raise ValueError("Different sources, model or selection policy")
    obs = []
    for row, frames in zip(old_rows, check["sets"], strict=True):
        a, b = row["start"], row["end"]
        if (
            not frames
            or any(not a <= f["pts"] < b or file_digest(f["path"]) != f["sha256"] for f in frames)
            or local.extract(words, a, b) != row["asr"]
        ):
            raise ValueError("Candidate frames or ASR drift")
        obs.append(dict(start=a, end=b, asr=row["asr"], frames=frames))
    if digest(obs) != old["observations"]:
        raise ValueError("Candidate drift")
    raw = read(root / "generation.json")
    spec = raw["spec"]
    if (
        spec["system"] != SYSTEM
        or spec["model"] != REVISION
        or spec["stem"] != STEM
        or spec["options"] != OPTIONS
        or file_digest(source.parent.parent.parent / "instruction.md") != spec["instruction_sha256"]
    ):
        raise ValueError("Changed brief")
    brief = parse(raw["answer"], (source.parent.parent.parent / "instruction.md").read_text())
    if read(root / "brief.json") != {"generation": digest(raw), "brief": brief}:
        raise ValueError("Automatic output changed")
    controls = {"P01": "events", "P05": "topics", "P08": "narrative"}
    if controls[code] != brief["mode"]:
        raise ValueError("Incompatible task router")
    fields = [x[:-1] for x in old["order"] if x.endswith("0")]
    goal, qs0 = compile_spec(brief, fields)
    qs = pilot.tasks(qs0)
    if list(qs) != old["order"] or [list(q["criteria"]) for q in qs.values()] != old["options"]:
        raise ValueError("Changed question budget or option order")
    seal = dict(
        meta=meta,
        goal=goal,
        questions=qs,
        order=list(qs),
        options=old["options"],
        observations=digest(obs),
        model=cache.model,
        protocol=file_digest(PROTOCOL),
        generation=digest(raw),
        original=archive["seal"],
    )
    save(root / "inputs.json", seal)
    return mod, source, dur, obs, seal, qs0


def run(code, cache, mode):
    root = OUT / code
    mod, source, dur, obs, seal, qs0 = prepare(code, cache)
    print(code, len(obs), "candidates", len(qs0), "predicates", flush=True)
    if mode == "prepare":
        return
    rows, traces = [], []
    for i, o in enumerate(obs):
        frames = o["frames"]
        state = local.state({"goal": seal["goal"]}, o["asr"], frames)
        ans, tr = api.call(cache, state, frames, seal["questions"])
        traces.append(tr)
        rows.append(
            dict(start=o["start"], end=o["end"], asr=o["asr"], scores=pilot.combine(ans, qs0), key=tr["key"])
        )
        if i % 40 == 0:
            print(code, i + 1, cache.added, flush=True)
    save(root / "scores.json", dict(seal=digest(seal), rows=rows, cost=trace_summary(traces)))
    try:
        plan = mod.pick(rows)
    except ValueError as exc:
        if not str(exc).startswith(("No eligible three-chapter plan", "No feasible 180-300 second story")):
            raise
        plan = {"cuts": [], "status": "no_feasible_plan"}
    if not plan["cuts"]:
        plan = {"cuts": [], "status": "no_feasible_plan"}
    if any(not 0 <= a < b <= dur for a, b in plan["cuts"]):
        raise ValueError("Cut outside source")
    save(
        root / "plan.json",
        dict(seal=digest(seal), decisions=digest(rows), policy=file_digest(mod.__file__), plan=plan),
    )
    print(code, "complete", len(plan["cuts"]), trace_summary(traces), flush=True)
    if mode == "export" and plan["cuts"]:
        result = getattr(mod, "export", render.render)(
            source, plan if hasattr(mod, "export") else plan["cuts"], root / "submission/result.mp4"
        )
        save(root / "delivery.json", dict(trace=result, official_score=None))
        print(code, "rendered", result["duration"], flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("prepare", "measure", "export", "replay"))
    p.add_argument("codes", nargs="+", choices=pilot.CODES)
    opt = p.parse_args()
    engine = Cache(opt.mode == "measure")
    for code in opt.codes:
        run(code, engine, opt.mode)
