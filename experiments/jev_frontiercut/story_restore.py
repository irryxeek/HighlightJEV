"""Reuse unlabelled source excerpts in matched middle-shot restoration pairs."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest

from . import pilot, story_choice
from . import story_axes as axes
from . import story_replace_ask as ask
from .local_p01_arms import check_time

ROOT = axes.ROOT.parent / "story_restore"
PROTOCOL = Path(__file__).with_name("story_restore_1221.md")
BRIEF = "A video editor is choosing one excerpt for a single open position between two fixed excerpts."
GOAL = "Review the two alternatives for that position."
QUESTIONS = {
    "highlight": ask.QUESTIONS["highlight"],
    "link": axes.STEMS["link"],
    "restore": "Which option is most likely the original missing excerpt between the retained lead-in and follow-up? Look for evidence that the speech or visible action continues across both cuts.",
}


def positions(n):
    for g in range(n // 6):
        i = g * 6
        for j in (0, 3):
            yield dict(
                goal=GOAL,
                before=[i + j] * 2,
                after=[i + j + 2] * 2,
                original=[i + 1] * 2,
                alternate=[i + 4] * 2,
            )


def prompts(kind):
    choices = list(ask.CHOICES.items())
    return {kind + str(i): pilot.question(QUESTIONS[kind], dict(choices[i:] + choices[:i])) for i in range(3)}


def inputs(code):
    _, _, obs, _ = story_choice.load(code, Cache(False))
    if len(obs) != {"P05": 95, "P08": 186}[code] or any(
        a["end"] > b["start"] + 1e-6 for a, b in zip(obs[:-1], obs[1:], strict=True)
    ):
        raise ValueError("Changed chronological sequence")
    return obs


def proof(obs, tag):
    return dict(
        implementation=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        packet=file_digest(ask.__file__),
        model=tag,
        observations=digest(obs),
        slots=digest(list(positions(len(obs)))),
        questions={k: prompts(k) for k in QUESTIONS},
    )


def run(code, mode):
    check_time()
    cache = Cache(mode != "replay")
    obs = inputs(code)
    setup = proof(obs, cache.tag)
    folder = ROOT / code
    slots = list(positions(len(obs)))
    if mode == "probe":
        slots = slots[:2]
    else:
        probe = axes.unseal(folder / "probe.json")
        if probe["proof"] != setup:
            raise ValueError("Probe setup changed")
    records = []
    traces = {k: {} for k in QUESTIONS}
    for slot in slots:
        entry = {k: [] for k in QUESTIONS}
        for order in ask.ORDERS:
            state, frames = ask.packet(BRIEF, obs, slot, order)
            if len(frames) != 32:
                raise ValueError("Incomplete context")
            for kind, qs in setup["questions"].items():
                check_time()
                result, tr = api.call(cache, state, frames, qs)
                scores = pilot.combine(result, {kind: (None, ask.CHOICES)})[kind]
                entry[kind].append(dict(key=tr["key"], scores=scores))
                traces[kind][tr["key"]] = tr
        records.append(entry)
        if len(records) % 10 == 0:
            print(code, len(records), "contexts", cache.added, "new", flush=True)
    costs = {k: trace_summary(list(v.values())) for k, v in traces.items()}
    if any(
        t["calls"] != len(slots) * 2
        or t["visual_tokens"] != 896 * t["calls"]
        or t["questions"] != 3 * t["calls"]
        for t in costs.values()
    ):
        raise ValueError("Budget mismatch")
    if mode != "probe" and probe["records"] != records[:2]:
        raise ValueError("Probe changed")
    payload = dict(proof=setup, records=records, traces=traces, costs=costs)
    save(folder / ("probe.json" if mode == "probe" else "record.json"), dict(payload, seal=digest(payload)))
    print(code, mode, len(records), cache.added, costs, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("probe", "measure", "replay"))
    cli.add_argument("code", choices=axes.task.prev.CODES)
    args = cli.parse_args()
    run(args.code, args.mode)
