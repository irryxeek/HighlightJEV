"""Run public briefs locally. No task files other than the source media and the public instruction."""

import os
import argparse
import importlib
import math
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.direct import question
from highlightjev.valen_flow_backend import decoded_frames

from . import local, render
from .access import CATALOG, REVISION, check_file

DATA = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/FrontierCutBench")
ROOT = DATA.parent / "jev_frontiercut_official_pilot_v1"
HERE = Path(__file__).resolve().parent
CODES = ["P01", "P05", "P08"]


def inputs(code):
    key = code + "-0001"
    item = read(CATALOG)["tasks"][key]
    directory = DATA / "tasks/en" / key
    for meta in [item["media"], item["instructions"]["en"]]:
        if check_file(DATA, directory, meta) != "ok":
            raise ValueError("Invalid files")
    source = directory / item["media"]["path"]
    duration = min(float(x["duration"]) for x in render._probe(source))
    asr = read(ROOT / "words" / (code + ".json"))
    return (
        source,
        duration,
        asr["words"],
        dict(revision=REVISION, id=key, source=item["media"]["sha256"], asr=digest(asr)),
    )


def tasks(spec):
    out = {}
    for i in range(3):
        for k, (prompt, options) in spec.items():
            order = list(options.items())
            if set(options) != {"yes", "no", "unclear"} or not k.isidentifier():
                raise ValueError("Need three named answers")
            out[k + str(i)] = question(prompt, dict(order[i:] + order[:i]))
    return out


def capture(args):
    source, folder, frames, interval = args
    a, b = interval
    return decoded_frames(str(source), [(a, b)], frames, folder, "candidate")


def prepare(code, mod, source, duration, words, meta, folder):
    windows = [list(map(float, x)) for x in mod.candidates(words, duration)]
    if not windows or any(not 0 <= a < b <= duration for a, b in windows):
        raise ValueError("Bad candidate time range")
    n = 10 if code == "P01" else 8
    stamp = dict(meta=meta, windows=digest(windows), frames=n)
    index = folder / "frames.json"
    if not index.exists():
        target = folder / "frames"
        target.mkdir(exist_ok=True, parents=True)
        with ProcessPoolExecutor(max_workers=4) as pool:
            sets = list(pool.map(capture, [(source, target, n, w) for w in windows], chunksize=3))
        save(index, dict(stamp=stamp, sets=sets, digest=digest(sets)))
    obj = read(index)
    if stamp != obj["stamp"] or digest(obj["sets"]) != obj["digest"]:
        raise ValueError("Candidate or frame drift")
    rows = []
    for (a, b), imgs in zip(windows, obj["sets"], strict=True):
        if (
            not imgs
            or len(imgs) > n
            or any(not a <= f["pts"] < b or file_digest(f["path"]) != f["sha256"] for f in imgs)
        ):
            raise ValueError("Frame hash or PTS mismatch")
        rows.append(dict(start=a, end=b, asr=local.extract(words, a, b), frames=imgs))
    return rows


def combine(ans, spec):
    out = {}
    for k, (_, choices) in spec.items():
        probs = [ans[k + str(i)]["probabilities"] for i in range(3)]
        out[k] = {z: sum(x[z] for x in probs) / 3.0 for z in choices}
        if not all(0 <= p <= 1 for p in out[k].values()) or not math.isclose(
            sum(out[k].values()), 1, abs_tol=1e-4
        ):
            raise ValueError("Invalid model scores")
    return out


def main(args):
    code = args.code
    mod = importlib.import_module(f"jev_frontiercut.{code.lower()}_edit")
    source, dur, words, meta = inputs(code)
    folder = ROOT / code
    observations = prepare(code, mod, source, dur, words, meta, folder)
    spec = mod.questions()
    qs = tasks(spec)
    cache = Cache(args.measure)
    print(code, len(observations), len(qs), flush=True)
    seal = dict(
        meta=meta,
        goal=mod.GOAL,
        questions=qs,
        order=list(qs),
        options=[list(q["criteria"]) for q in qs.values()],
        observations=digest(observations),
        model=cache.model,
        protocol=file_digest(HERE / "pilot.md"),
    )
    save(folder / "inputs.json", seal)
    if args.prepare:
        return
    decisions = []
    traces = []
    for i, rec in enumerate(observations):
        state = local.state({"goal": mod.GOAL}, rec["asr"], rec["frames"])
        ans, tr = api.call(cache, state, rec["frames"], qs)
        decisions.append(
            dict(start=rec["start"], end=rec["end"], asr=rec["asr"], scores=combine(ans, spec), key=tr["key"])
        )
        traces.append(tr)
        if i % 20 == 0:
            print(code, i + 1, cache.added, flush=True)
    save(folder / "scores.json", dict(seal=digest(seal), rows=decisions, cost=trace_summary(traces)))
    if not args.export:
        print(code, "ready", len(decisions), flush=True)
        return
    plan = mod.pick(decisions)
    cuts = plan["cuts"]
    if not cuts or any(not 0 <= a < b <= dur for a, b in cuts):
        raise ValueError("Out of range plan")
    destination = folder / "submission/result.mp4"
    save(
        folder / "plan.json",
        dict(seal=digest(seal), decisions=digest(decisions), policy=file_digest(mod.__file__), plan=plan),
    )
    result = getattr(mod, "export", render.render)(
        source, plan if hasattr(mod, "export") else cuts, destination
    )
    save(folder / "delivery.json", dict(trace=result, official_score=None))
    print(code, len(cuts), destination)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("code", choices=CODES)
    opt = p.add_mutually_exclusive_group()
    for key in ("prepare", "measure", "export"):
        opt.add_argument("--" + key, action="store_true")
    main(p.parse_args())
