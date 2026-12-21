"""Two interchangeable chapter jobs in one joint JEV decision, without a lexicon."""

import argparse
from pathlib import Path
from types import FunctionType

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local, pilot
from . import story_choice as choice
from . import story_cues as cues
from .local_p01_arms import allow, check_time

ROOT = choice.DEST.parent / "beats" / "P05"
PROTOCOL = Path(__file__).with_name("story_beats_1220.md")
NAMES = ("setting", "outcome")
TEMPLATES = (
    "Would you use this excerpt at the start of the chapter to establish the guest's starting point, specific problem or motivation for a first-time viewer?",
    "Would you use this excerpt to answer the chapter question by showing the guest's method, change or result, including a concrete example or necessary qualification?",
)
OPTIONS = dict(
    yes="Keep for this job. The guest's own words inside the excerpt supply specific information for it.",
    no="Skip for this job. It concerns something else, merely repeats the topic or only poses the question.",
    unclear="The material inside this cut is insufficient to tell.",
)


def specification(raw):
    topics = [line[3:].strip() for line in raw.splitlines() if line[:3] in ("1. ", "2. ", "3. ")]
    if len(topics) != len(cues.ROLES) or not all(q.endswith("?") for q in topics):
        raise ValueError("Expected three explicit questions")
    return {
        role + "_" + name: (f"Chapter: {topic} {instruction}", dict(OPTIONS))
        for role, topic in zip(cues.ROLES, topics, strict=True)
        for name, instruction in zip(NAMES, TEMPLATES, strict=True)
    }


def combine(pair, beat, method):
    if method not in ("jobs", "average", "reversed") or beat not in (0, 1) or len(pair) != 2:
        raise ValueError("Invalid edit")
    for a in pair:
        allow(a)
    if method == "average":
        return {k: (pair[0][k] + pair[1][k]) / 2 for k in OPTIONS}
    return pair[beat if method == "jobs" else 1 - beat]


def assemble(old, answers, method):
    def options(rows, topic, beat):
        data = []
        for r, s in zip(rows, answers, strict=True):
            answer = combine([s[topic + "_" + name] for name in NAMES], beat, method)
            data.append(dict(r, scores={**r["scores"], topic: answer}))
        return cues.spans(data, topic, beat, "none")

    orig = cues.original.pick
    return FunctionType(orig.__code__, {**orig.__globals__, "_spans": options})(old)


def decide(measure):
    code = "P05"
    cache = Cache(measure)
    _, src, obs, seal = choice.load(code, cache)
    raw = (src.parent.parent.parent / "instruction.md").read_text().strip()
    spec = specification(raw)
    tasks = pilot.tasks(spec)
    old = read(pilot.ROOT / code / "scores.json")["rows"]
    note = dict(
        observations=digest(obs),
        old=digest(old),
        model=cache.model,
        meta=seal["meta"],
        brief=raw,
        tasks=tasks,
        order=list(tasks),
        options=[list(q["criteria"]) for q in tasks.values()],
        protocol=file_digest(PROTOCOL),
        editor=file_digest(cues.__file__),
    )
    save(ROOT / "inputs.json", note)
    answers = []
    traces = []
    for o in obs:
        check_time()
        state = local.state({"goal": raw}, o["asr"], o["frames"])
        raw_ans, tr = api.call(cache, state, o["frames"], tasks)
        answers.append(pilot.combine(raw_ans, spec))
        traces.append(tr)
    cost = trace_summary(traces)
    print(cost, cache.added, flush=True)
    data = dict(inputs=digest(note), answers=answers, requests=[t["key"] for t in traces], cost=cost)
    save(ROOT / "answers.json", data)
    plans = {m: assemble(old, answers, m) for m in ("jobs", "average", "reversed")}
    save(ROOT / "plans.json", dict(seal=digest(data), plans=plans))
    for k, plan in plans.items():
        print(k, plan["seconds"], plan["cuts"], flush=True)


def sealed():
    frozen = read(ROOT / "plans.json")
    data = read(ROOT / "answers.json")
    note = read(ROOT / "inputs.json")
    if (
        frozen["seal"] != digest(data)
        or data["inputs"] != digest(note)
        or file_digest(PROTOCOL) != note["protocol"]
        or file_digest(cues.__file__) != note["editor"]
    ):
        raise ValueError("Plan or prompts changed")
    old = read(pilot.ROOT / "P05" / "scores.json")["rows"]
    if digest(old) != note["old"] or any(
        assemble(old, data["answers"], k) != p for k, p in frozen["plans"].items()
    ):
        raise ValueError("Changed decisions")
    return frozen["plans"]


def evaluate():
    from .story_evidence import examples

    plans = sealed()
    labels = examples("P05")
    stats = {k: cues.measure(p, labels) for k, p in plans.items()}
    save(
        ROOT / "report.json", dict(official=False, inputs=digest(plans), labels=digest(labels), results=stats)
    )
    for k, r in stats.items():
        print(
            k,
            r["seconds"],
            round(r["fraction"] * 100, 2),
            r["whole"],
            r["paired"],
            [len(ch["complete"]) for ch in r["chapters"]],
            flush=True,
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["measure", "replay", "evaluate", "export"])
    arg = p.parse_args()
    check_time()
    if arg.mode in ("measure", "replay"):
        decide(arg.mode == "measure")
    elif arg.mode == "evaluate":
        evaluate()
    else:
        plans = sealed()
        src = pilot.DATA / "tasks/en/P05-0001/environment/Input/interview.mp4"
        choice.export("P05", src, plans, ROOT, reuse=[choice.DEST / "P05", cues.ROOT])
