"""Ask for coverage and continuity on the same candidate pairs, separately and together."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import pilot, story_choice
from . import story_replace as task
from . import story_replace_ask as ask
from .local_p01_arms import check_time

ROOT = task.ROOT.parent / "story_axes"
PROTOCOL = Path(__file__).with_name("story_axes_1221.md")
STEMS = {
    "focus": "Which option gives a first-time viewer clearer, more concrete information for the specified chapter question or story role? Judge what the option itself says or shows. Set aside how smoothly it joins the surrounding excerpts.",
    "link": "Which option makes the transition to or from the retained excerpt(s) easier for a first-time viewer to understand? Consider missing references, interrupted explanations, or a missing setup or result. A scene change alone is fine. Set aside which highlight is more important.",
}
PACKS = {"focus": ["focus"], "link": ["link"], "joint": ["focus", "link"]}


def prompts(pack):
    choices = list(ask.CHOICES.items())
    return {
        kind + str(i): pilot.question(STEMS[kind], dict(choices[i:] + choices[:i]))
        for i in range(3)
        for kind in PACKS[pack]
    }


def unseal(path):
    data = read(path)
    seal = data.pop("seal")
    if digest(data) != seal:
        raise ValueError("Altered input record")
    return data


def verify_old(code, doc, obs, goal, tag):
    prior = unseal(task.ROOT / code / "record.json")
    expected = dict(
        implementation=file_digest(ask.__file__),
        proposals=digest(doc),
        goal=goal,
        observations=digest(obs),
        model=tag,
        questions={k: ask.prompts(k) for k in ask.QUESTIONS},
    )
    if prior["proof"] != expected or set(prior["records"]) != {
        k for k, v in doc["slots"].items() if v["alternate"]
    }:
        raise ValueError("Prior setup or eligible set changed")
    return prior


def cost_by_pack(traces, code):
    summaries = {name: trace_summary(list(traces[name].values())) for name in PACKS}
    expected = {"P08": 896, "P05": 672}[code]
    for name, cost in summaries.items():
        if (
            cost["calls"] != summaries["focus"]["calls"]
            or not cost["calls"]
            or cost["visual_tokens"] != cost["calls"] * expected
            or cost["questions"] != cost["calls"] * 3 * len(PACKS[name])
        ):
            raise ValueError("Bad image, request or answer count")
    return summaries


def run(code, mode):
    check_time()
    doc = task.locked(code)
    cache = Cache(mode != "replay")
    old = Cache(False)
    _, source, obs, _ = story_choice.load(code, old)
    goal = (source.parent.parent.parent / "instruction.md").read_text().strip()
    prior = verify_old(code, doc, obs, goal, cache.tag)
    path = ROOT / code
    proof = dict(
        implementation=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        prior=digest(prior),
        questions={k: prompts(k) for k in PACKS},
    )
    if mode != "probe":
        probe = unseal(path / "probe.json")
        if probe["proof"] != proof:
            raise ValueError("Probe setup changed")
    eligible = [(k, v) for k, v in doc["slots"].items() if v["alternate"]]
    if len(eligible) != {"P05": 22, "P08": 31}[code]:
        raise ValueError("Unexpected slot count")
    if mode == "probe":
        eligible = eligible[:1]
    traces = {k: {} for k in PACKS}
    records = {}
    for key, slot in eligible:
        entry = {name: [] for name in PACKS}
        for idx, order in enumerate(ask.ORDERS):
            state, frames = ask.packet(goal, obs, slot, order)
            for kind in ask.QUESTIONS:
                response, tr = api.call(old, state, frames, ask.prompts(kind))
                scores = pilot.combine(response, {kind: (None, ask.CHOICES)})[kind]
                if prior["records"][key][kind][idx] != dict(key=tr["key"], scores=scores):
                    raise ValueError("Previous evidence or decisions changed")
            for pack, names in PACKS.items():
                check_time()
                response, tr = api.call(cache, state, frames, proof["questions"][pack])
                scores = pilot.combine(response, {k: (None, ask.CHOICES) for k in names})
                entry[pack].append(dict(key=tr["key"], axes=scores))
                traces[pack][tr["key"]] = tr
        records[key] = entry
        if len(records) % 5 == 0:
            print(code, len(records), "positions", cache.added, "new", flush=True)
    costs = cost_by_pack(traces, code)
    if mode != "probe" and probe["records"] != {eligible[0][0]: records[eligible[0][0]]}:
        raise ValueError("Probe predictions changed")
    result = dict(proof=proof, records=records, costs=costs, traces=traces)
    save(path / ("probe.json" if mode == "probe" else "record.json"), dict(result, seal=digest(result)))
    print(code, mode, len(records), cache.added, costs, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("probe", "measure", "replay"))
    cli.add_argument("code", choices=task.prev.CODES)
    args = cli.parse_args()
    run(args.code, args.mode)
