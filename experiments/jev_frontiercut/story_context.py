"""Use only original media and saved dialogue. No plot examples or review files enter this module."""

import argparse
import os
import subprocess
import time
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local, pilot
from . import story_matched as base
from .local_p01_arms import check_time

ROOT = base.ROOT.parent / "story_context"
PROTOCOL = Path(__file__).with_name("story_context_1221.md")
MODES = ("short", "long", "distant")
FAMILIES = ("direct", "loss", "manual")
LOSS = {
    "keep": (
        "If this excerpt is cut and the surrounding material remains available, will the viewer lose a concrete action, reason, choice or outcome that the brief requires and the surrounding material does not supply? Count only evidence inside this excerpt.",
        dict(
            yes="Keep it. Removing this excerpt loses specific information required for the edit.",
            no="Cut it. The needed information remains available or is not established here.",
            unclear="I cannot tell what the audience would lose.",
        ),
    )
}


def check_resource():
    # A local stop condition can be provided by the caller. No credential access.
    check_time()
    guard = os.getenv("JEV_WEEKLY_GUARD")
    if guard:
        subprocess.run([os.environ["JEV_CPU_PYTHON"], guard], check=True, timeout=6)


def verify_device():
    uuid = os.environ.get("CUDA_VISIBLE_DEVICES", "")
    query = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=uuid,name,memory.used,utilization.gpu", "--format=csv,noheader,nounits"],
        text=True,
    )
    occupied = subprocess.check_output(
        ["nvidia-smi", "--query-compute-apps=gpu_uuid", "--format=csv,noheader"], text=True
    ).split()
    idle = []
    for line in query.splitlines():
        u, name, mem, busy = [x.strip() for x in line.split(",")]
        if "4090" in name and int(mem) < 512 and int(busy) < 5 and u not in occupied:
            idle.append(u)
    if uuid not in idle or len(idle) < 3:
        raise RuntimeError("One verified free 4090 and two spare cards required")
    print("free", len(idle), "selected", uuid, flush=True)


def contexts(words, start, end, duration):
    if not 0 <= start < end <= duration + 1e-6:
        raise ValueError("Bad window")
    t = [(x + y) / 2 for x, y, _ in words]

    def between(a, b):
        return [i for i, z in enumerate(t) if a <= z < b]

    def quote(ids):
        return "".join(words[i][2] for i in ids).strip()

    near_l = between(start - 5, start)
    near_r = between(end, end + 5)
    inside = between(start, end)
    left = between(start - 60, start - 5)
    right = between(end + 5, end + 60)
    n = len(left) + len(right)
    before = between(-1, start - 60)
    after = between(end + 60, duration + 1)
    remote = None
    for prior in [True, False] if start > duration - end else [False, True]:
        pool = before if prior else after
        if len(pool) >= n:
            remote = pool[:n] if prior else pool[len(pool) - n :]
            break
    if remote is None or len(set(remote)) != n or set(remote) & set(left + near_l + inside + near_r + right):
        raise ValueError("Insufficient non-overlapping remote words")
    addition = {
        "short": ([], []),
        "long": (left, right),
        "distant": (remote[: len(left)], remote[len(left) :]),
    }
    out = {
        k: dict(before=quote(x + near_l), inside=quote(inside), after=quote(near_r + y))
        for k, (x, y) in addition.items()
    }
    if out["short"] != local.extract(words, start, end):
        raise ValueError("Near context changed")
    return dict(quoted=out, extra={k: [a, b] for k, (a, b) in addition.items()})


def prepare(code):
    check_resource()
    cache = Cache(False)
    _, src, obs, _ = base.choice.load(code, cache)
    _, duration, words, meta = pilot.inputs(code)
    manual = read(base.choice.ORIGINS["manual"] / code / "inputs.json")
    old = read(base.choice.ORIGINS["manual"] / code / "scores.json")["rows"]
    direct = read(base.choice.DEST / code / "direct.json")["rows"]
    base.story_position.check_original(cache, obs, manual, old)
    grid = base.frozen(code)
    raw = (src.parent.parent.parent / "instruction.md").read_text().strip()
    if (
        digest(raw) != grid["inputs"]["raw_brief"]
        or digest(obs) != grid["inputs"]["observations"]
        or meta["source"] != grid["inputs"]["source"]
    ):
        raise ValueError("Different media or brief")
    rows = [contexts(words, o["start"], o["end"], duration) for o in obs]
    for row, item in zip(rows, obs, strict=True):
        if item["asr"] != row["quoted"]["short"]:
            raise ValueError("Inside or local speech changed")
    specs = dict(
        direct=base.choice.SINGLE, loss=LOSS, manual={k: (None, v) for k, v in old[0]["scores"].items()}
    )
    questions = dict(direct=pilot.tasks(specs["direct"]), loss=pilot.tasks(LOSS), manual=manual["questions"])
    goals = dict(direct=raw, loss=raw, manual=manual["goal"])
    previous = {
        "manual": [[r["key"], r["scores"]] for r in old],
        "direct": [[r["key"], {"keep": r["probabilities"]}] for r in direct],
    }
    keys = {}
    for family in FAMILIES:
        for mode in MODES:
            ids = []
            for i, (item, row) in enumerate(zip(obs, rows, strict=True)):
                sig = api.request_key(
                    cache.tag,
                    local.state({"goal": goals[family]}, row["quoted"][mode], item["frames"]),
                    item["frames"],
                    questions[family],
                )
                if mode == "short" and family in previous and previous[family][i][0] != sig:
                    raise ValueError("Old request drift")
                ids.append(sig)
            keys[family + "_" + mode] = ids
    seal = dict(
        code=code,
        protocol=file_digest(PROTOCOL),
        implementation=file_digest(__file__),
        grid=digest(grid),
        subjects=meta,
        model=cache.model,
        previous=digest(previous),
        questions=questions,
        goals=goals,
        rows=rows,
        requests=keys,
    )
    save(ROOT / code / "inputs.json", seal)
    print(
        code,
        "prepared",
        len(rows),
        "distinct",
        len({v for values in keys.values() for v in values}),
        "max extra",
        max(sum(map(len, o["extra"]["long"])) for o in rows),
        flush=True,
    )
    return seal, obs, previous, specs


def collect(cache, code, job):
    seal, obs, previous, specs = job
    check_resource()
    runs = {}
    last = time.monotonic()
    for family in FAMILIES:
        for mode in MODES:
            name = family + "_" + mode
            rows = []
            costs = []
            for i, (item, row) in enumerate(zip(obs, seal["rows"], strict=True)):
                check_time()
                if time.monotonic() - last > 6:
                    check_resource()
                    last = time.monotonic()
                frames = item["frames"]
                state = local.state({"goal": seal["goals"][family]}, row["quoted"][mode], frames)
                qs = seal["questions"][family]
                ans, cost = api.call(cache, state, frames, qs)
                if cost["key"] != seal["requests"][name][i] or list(ans) != list(qs):
                    raise ValueError("Wrong response")
                scores = pilot.combine(ans, specs[family])
                if mode == "short" and family in previous and [cost["key"], scores] != previous[family][i]:
                    raise ValueError("Failed to recover original scores")
                rows.append(dict(index=i, scores=scores, key=cost["key"]))
                costs.append(cost)
                if i % 50 == 0:
                    print(code, name, i + 1, len(obs), cache.added, flush=True)
            report = dict(inputs=digest(seal), rows=rows, cost=trace_summary(costs))
            save(ROOT / code / (name + ".json"), report)
            runs[name] = digest(report)
    return runs


def main(mode):
    jobs = {code: prepare(code) for code in base.CODES}
    if mode == "prepare":
        return
    if mode == "measure":
        check_resource()
        verify_device()
    cache = Cache(mode == "measure")
    data = {code: collect(cache, code, jobs[code]) for code in jobs}
    if cache.added > 1967 or mode == "replay" and cache.added:
        raise ValueError("Unexpected cost")
    save(ROOT / "answers.json", data)
    print("new forwards", cache.added, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["prepare", "measure", "replay"])
    main(p.parse_args().mode)
