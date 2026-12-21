"""Ask JEV where a cut belongs. No answer key or reference data."""

import argparse
import math
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest

from . import local, pilot
from . import story_choice as choice
from . import story_null as controls
from .local_p01_arms import check_time

ROOT = choice.DEST.parent / "allocation"
PROTOCOL = Path(__file__).with_name("story_allocation_1220.md")
PROMPT = "If you had to place this excerpt in the requested edit, what is its single best use? Choose the slot whose job is most directly fulfilled by material inside this cut. External dialogue helps interpret it but cannot fill missing content. If no slot fits, say so."
SKIP = {
    "skip": "This excerpt is off topic or has no suitable job in this edit.",
    "unclear": "There is too little evidence to assign a job.",
}


def questions(code, brief):
    roles = controls.ROLE_ORDER[code]
    if code == "P05":
        labels = [s[3:].strip() for s in brief.splitlines() if s[:3] in ("1. ", "2. ", "3. ")]
        if len(labels) != 3 or not all(t.endswith("?") for t in labels):
            raise ValueError("Expected three explicit questions in the brief")
    else:
        spec = choice.TASKS[code].questions()
        labels = [spec[k][1]["yes"] for k in roles]
    options = list((dict(zip(roles, labels, strict=True)) | SKIP).items())
    return {f"job_{j}": pilot.question(PROMPT, dict(options[j:] + options[:j])) for j in range(len(options))}


def joint(answer, qs):
    keys = list(next(iter(qs.values()))["criteria"])
    if set(qs) != set(answer) or len(keys) != len(qs):
        raise ValueError("Incomplete rotations")
    for col in range(len(qs)):
        if {tuple(q["criteria"])[col] for q in qs.values()} != set(keys):
            raise ValueError("Biased option positions")
    values = [answer[k]["probabilities"] for k in qs]
    for v in values:
        if (
            set(v) != set(keys)
            or not all(0 <= p <= 1 for p in v.values())
            or not math.isclose(sum(v.values()), 1, abs_tol=1e-4)
        ):
            raise ValueError("Invalid role answer")
    avg = {k: math.fsum(v[k] for v in values) / len(qs) for k in keys}
    picks = [max(v, key=v.get) for v in values]
    return dict(
        rounds=values,
        mean=avg,
        picks=picks,
        slot=[list(q["criteria"]).index(z) for q, z in zip(qs.values(), picks, strict=True)],
    )


def run(code, cache):
    check_time()
    _, src, obs, seal = choice.load(code, cache)
    brief = (src.parent.parent.parent / "instruction.md").read_text().strip()
    tasks = questions(code, brief)
    folder = ROOT / code
    note = dict(
        observations=digest(obs),
        meta=seal["meta"],
        model=cache.model,
        brief=brief,
        tasks=tasks,
        order=list(tasks),
        options=[list(q["criteria"]) for q in tasks.values()],
        protocol=file_digest(PROTOCOL),
    )
    save(folder / "inputs.json", note)
    rows = []
    traces = []
    for i, o in enumerate(obs):
        check_time()
        state = local.state({"goal": brief}, o["asr"], o["frames"])
        answer, tr = api.call(cache, state, o["frames"], tasks)
        rows.append(dict(index=i, key=tr["key"], **joint(answer, tasks)))
        traces.append(tr)
        if i % 40 == 0:
            print(code, i + 1, len(obs), cache.added, flush=True)
    cost = trace_summary(traces)
    save(folder / "answers.json", dict(seal=digest(note), rows=rows, cost=cost))
    print(code, cost, sum(len(set(r["picks"])) == 1 for r in rows), flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["measure", "replay"])
    args = p.parse_args()
    cache = Cache(args.mode == "measure")
    for task in choice.TASKS:
        run(task, cache)
