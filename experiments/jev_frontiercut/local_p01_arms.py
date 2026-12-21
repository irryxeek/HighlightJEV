"""Locked no-reference P01 controls. Reuse existing decisions or ask the same final question alone."""

import argparse
import math
import os
import time
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import brief_parse, brief_run, local, p01_edit, pilot, render

BASE = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/jev_frontiercut_local_eval_20261220")
ARMS = ("manual_single", "auto_single", "manual_plain")
CONTRACT = Path(__file__).with_name("local_protocol_1220.md")


def check_time():
    if time.time() >= int(os.environ.get("DEADLINE", "1797724800")) - 60:
        raise TimeoutError("Stop before the local research deadline")


def allow(answer):
    if (
        set(answer) != {"yes", "no", "unclear"}
        or not all(math.isfinite(x) and 0 <= x <= 1 for x in answer.values())
        or not math.isclose(sum(answer.values()), 1, abs_tol=1e-4)
    ):
        raise ValueError("Invalid probability vector")
    return answer["yes"] > max(answer["no"], answer["unclear"])


def rank_indices(values, k):
    if not 0 <= k <= len(values) or any(not 0 <= x <= 1 for x in values):
        raise ValueError("Invalid scores or number of candidates")
    return sorted(sorted(range(len(values)), key=lambda i: (-values[i], i))[:k])


def plan(rows, indices):
    if not rows or sorted(set(indices)) != indices or not all(0 <= i < len(rows) for i in indices):
        raise ValueError("Invalid selected indices")
    if rows[0]["start"] != 0 or any(
        r["start"] >= r["end"] or i and r["start"] != rows[i - 1]["end"] for i, r in enumerate(rows)
    ):
        raise ValueError("Incomplete source timeline")
    cuts = []
    for i in indices:
        lo = max(0.0, rows[i]["start"] - 3)
        hi = min(rows[-1]["end"], rows[i]["end"] + 1.5)
        if cuts and lo <= cuts[-1][1]:
            cuts[-1][1] = max(hi, cuts[-1][1])
        else:
            cuts.append([lo, hi])
    return dict(kept=indices, cuts=cuts, seconds=sum(b - a for a, b in cuts))


def arm_spec(name, auto_goal, auto_spec):
    if name not in ARMS:
        raise ValueError(name)
    if name == "auto_single":
        return auto_goal, {"edit": auto_spec["edit"]}
    manual = p01_edit.questions()
    if name == "manual_single":
        return p01_edit.GOAL, {"edit": manual["edit"]}
    return p01_edit.GOAL, {f: (q, dict(brief_parse.OPTIONS)) for f, (q, _) in manual.items()}


def prepare(cache):
    # Do not call brief_run.prepare: this replay must never write into the baseline directories.
    source, _, words, meta = pilot.inputs("P01")
    root = pilot.ROOT / "P01"
    index = read(root / "frames.json")
    if index["stamp"]["meta"] != meta or index["digest"] != digest(index["sets"]):
        raise ValueError("Frame manifest drift")
    inputs = read(root / "inputs.json")
    archive = read(root / "scores.json")
    if inputs["model"] != cache.model or digest(inputs) != archive["seal"] or meta != inputs["meta"]:
        raise ValueError("Manual baseline drift")
    obs = []
    for r, frames in zip(archive["rows"], index["sets"], strict=True):
        a, b = r["start"], r["end"]
        if len(frames) != 10 or any(
            not a <= v["pts"] < b or file_digest(v["path"]) != v["sha256"] for v in frames
        ):
            raise ValueError("Frame mismatch")
        if local.extract(words, a, b) != r["asr"]:
            raise ValueError("Transcript mismatch")
        obs.append(dict(start=a, end=b, asr=r["asr"], frames=frames))
    if len(obs) != 726 or digest(obs) != inputs["observations"]:
        raise ValueError("Wrong observation sequence")
    base = brief_parse.OUT / "P01"
    gen = read(base / "generation.json")
    brief = read(base / "brief.json")
    if brief["generation"] != digest(gen) or brief["brief"] != brief_parse.parse(
        gen["answer"], (source.parent.parent.parent / "instruction.md").read_text()
    ):
        raise ValueError("Brief changed")
    goal, checks = brief_run.compile_spec(brief["brief"], list(p01_edit.questions()))
    for folder, g, spec in [(root, p01_edit.GOAL, p01_edit.questions()), (base, goal, checks)]:
        seal = read(folder / "inputs.json")
        scores = read(folder / "scores.json")
        old_plan = read(folder / "plan.json")
        qs = pilot.tasks(spec)
        if (
            seal["meta"] != meta
            or seal["model"] != cache.model
            or seal["observations"] != inputs["observations"]
            or seal["questions"] != qs
            or seal["order"] != list(qs)
            or seal["goal"] != g
            or digest(seal) != scores["seal"]
            or old_plan["decisions"] != digest(scores["rows"])
            or old_plan["plan"] != p01_edit.pick(scores["rows"])
        ):
            raise ValueError("Frozen question/inputs/plan changed")
    return source, obs, inputs["observations"], goal, checks


def infer(name, cache, loaded, limit):
    source, obs, obs_key, auto_goal, auto_spec = loaded
    goal, spec = arm_spec(name, auto_goal, auto_spec)
    questions = pilot.tasks(spec)
    seal = dict(
        goal=goal,
        questions=questions,
        order=list(questions),
        observations=obs_key,
        options=[list(q["criteria"]) for q in questions.values()],
        model=cache.model,
        protocol=file_digest(CONTRACT),
        source=file_digest(source),
    )
    dest = BASE / "arms" / name
    save(dest / "inputs.json", seal)
    traces, rows = [], []
    for i, o in enumerate(obs[:limit]):
        check_time()
        state = local.state({"goal": goal}, o["asr"], o["frames"])
        ans, tr = api.call(cache, state, o["frames"], questions)
        traces.append(tr)
        rows.append(
            dict(index=i, start=o["start"], end=o["end"], key=tr["key"], scores=pilot.combine(ans, spec))
        )
        if i % 100 == 0:
            print(name, i + 1, cache.added, flush=True)
    if len(rows) == len(obs):
        save(dest / "scores.json", dict(seal=digest(seal), rows=rows, cost=trace_summary(traces)))
    print(name, len(rows), "complete", trace_summary(traces), flush=True)


def selected(rows, edit_only=False):
    return [
        i
        for i, r in enumerate(rows)
        if allow(r["scores"]["edit"]) and (edit_only or all(allow(p) for p in r["scores"].values()))
    ]


def controls(loaded, arms):
    _, obs, obs_key, _, _ = loaded
    sal = read(brief_parse.OUT / "salience/P01/scores.json")
    if sal["observations"] != obs_key or [x["index"] for x in sal["rows"]] != list(range(len(obs))):
        raise ValueError("Incompatible salience baseline")
    todo = {}
    for kind, folder in [("manual", pilot.ROOT), ("auto", brief_parse.OUT)]:
        rows = read(folder / "P01/scores.json")["rows"]
        retained = selected(rows)
        if plan(obs, retained)["cuts"] != read(folder / "P01/plan.json")["plan"]["cuts"]:
            raise ValueError("Expansion mismatch")
        todo[kind + "_joint_last"] = selected(rows, True)
        todo[kind + "_generic_k"] = rank_indices([r["score"] for r in sal["rows"]], len(retained))
        name = kind + "_single"
        if name in arms:
            single = arms[name]
            todo[name] = selected(single)
            todo[name + "_k"] = rank_indices([r["scores"]["edit"]["yes"] for r in single], len(retained))
    if "manual_plain" in arms:
        todo["manual_plain"] = selected(arms["manual_plain"])
    return {k: plan(obs, v) for k, v in todo.items()}


def export(loaded, names, do_render):
    source, obs, obs_key, _, _ = loaded
    arms = {}
    for name in names:
        folder = BASE / "arms" / name
        data = read(folder / "scores.json")
        inp = read(folder / "inputs.json")
        if (
            data["seal"] != digest(inp)
            or inp["observations"] != obs_key
            or any(
                (r["index"], r["start"], r["end"]) != (i, o["start"], o["end"])
                for i, (r, o) in enumerate(zip(data["rows"], obs, strict=True))
            )
        ):
            raise ValueError("Incompatible scores")
        arms[name] = data["rows"]
    records = controls(loaded, arms)
    for name, recipe in records.items():
        folder = BASE / "arms" / name
        save(folder / "plan.json", dict(observations=obs_key, protocol=file_digest(CONTRACT), plan=recipe))
        print(name, len(recipe["kept"]), len(recipe["cuts"]), recipe["seconds"], flush=True)
    if do_render:
        for name, recipe in records.items():
            check_time()
            if recipe["cuts"]:
                video = BASE / "arms" / name / "submission/result.mp4"
                out = render.render(source, recipe["cuts"], video)
                print("rendered", name, out["duration"], flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["check", "measure", "replay", "plan", "render"])
    p.add_argument("--arms", nargs="+", choices=ARMS, default=[])
    p.add_argument("--limit", type=int)
    args = p.parse_args()
    check_time()
    cache = Cache(args.mode == "measure")
    loaded = prepare(cache)
    print("verified", len(loaded[1]), loaded[2], flush=True)
    if args.mode in ("measure", "replay"):
        if not args.arms or (args.limit is not None and not 1 <= args.limit <= len(loaded[1])):
            p.error("Expected arms and valid limit")
        for name in args.arms:
            infer(name, cache, loaded, args.limit)
    if args.mode in ("plan", "render"):
        export(loaded, args.arms, args.mode == "render")


if __name__ == "__main__":
    main()
