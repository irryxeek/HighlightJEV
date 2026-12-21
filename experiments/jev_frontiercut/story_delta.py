"""Compare standalone relevance and information lost on removal, with identical-pair checks."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest

from . import pilot, story_axes, story_choice
from . import story_replace as task
from . import story_replace_ask as ask
from .local_p01_arms import check_time

ROOT = task.ROOT.parent / "story_delta"
PROTOCOL = Path(__file__).with_name("story_delta_1221.md")
STEMS = {
    "support": "Does option {side} itself state or show a specific fact, action, or result that serves the assigned chapter question or story role? Judge its own material even if another excerpt covers it.",
    "unique": "If option {side} were left out and the OTHER option used instead, would the viewer lose a specific fact, action, or result needed for the assigned chapter question or story role? Count only information in {side} that neither the other option nor any retained excerpt conveys. Different wording or a different view alone does not count.",
}
ANSWERS = dict(yes="Yes.", no="No.", unclear="The available evidence is insufficient to tell.")
SIDES = ("A", "B")
MODES = ("real", "duplicate")


def spec(kind):
    return {label: (STEMS[kind].format(side=label), ANSWERS) for label in SIDES}


def evidence(prior):
    return dict(
        implementation=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        prior=digest(prior),
        questions={k: pilot.tasks(spec(k)) for k in STEMS},
    )


def variants(slot):
    for order in ask.ORDERS:
        yield "real", slot, order
    for label in ask.ORDERS[0]:
        span = slot[label]
        yield "duplicate", dict(slot, original=span, alternate=span), ask.ORDERS[0]


def costs(traces, code, mode):
    report = {}
    for group, data in traces.items():
        report[group] = {kind: trace_summary(list(logs.values())) for kind, logs in data.items()}
        count = report[group]["support"]["calls"]
        expected = 2 if mode == "probe" else dict(P05=44, P08=56)[code]
        if count <= 0 or count > expected or (group == "real" and count != expected):
            raise ValueError("Unexpected unique inputs")
        for row in report[group].values():
            if (
                row["calls"] != count
                or row["visual_tokens"] != count * dict(P05=672, P08=896)[code]
                or row["questions"] != count * 6
            ):
                raise ValueError("Changed question or image count")
    return report


def run(code, mode):
    check_time()
    doc = task.locked(code)
    cache = Cache(mode != "replay")
    old = Cache(False)
    _, source, obs, _ = story_choice.load(code, old)
    goal = (source.parent.parent.parent / "instruction.md").read_text().strip()
    prior = story_axes.verify_old(code, doc, obs, goal, cache.tag)
    proof = evidence(prior)
    folder = ROOT / code
    if mode != "probe":
        first = story_axes.unseal(folder / "probe.json")
        if first["proof"] != proof:
            raise ValueError("Probe changed")
    slots = [(k, v) for k, v in doc["slots"].items() if v["alternate"]]
    if len(slots) != dict(P05=22, P08=31)[code]:
        raise ValueError("Changed candidate pool")
    if mode == "probe":
        slots = slots[:1]
    traces = {m: {k: {} for k in STEMS} for m in MODES}
    records = {}
    for key, slot in slots:
        entry = {m: {k: [] for k in STEMS} for m in MODES}
        for m, variant, order in variants(slot):
            state, frames = ask.packet(goal, obs, variant, order)
            if m == "real":
                ans, trace = api.call(old, state, frames, ask.prompts("edit"))
                scores = pilot.combine(ans, dict(edit=(None, ask.CHOICES)))["edit"]
                if (
                    dict(key=trace["key"], scores=scores)
                    != prior["records"][key]["edit"][ask.ORDERS.index(order)]
                ):
                    raise ValueError("Evidence no longer matches the archive")
            for k in STEMS:
                check_time()
                ans, tr = api.call(cache, state, frames, proof["questions"][k])
                entry[m][k].append(dict(key=tr["key"], scores=pilot.combine(ans, spec(k))))
                traces[m][k][tr["key"]] = tr
        records[key] = entry
        if len(records) % 4 == 0:
            print(code, len(records), "slots", cache.added, "new", flush=True)
    summary = costs(traces, code, mode)
    if mode != "probe" and first["records"] != {slots[0][0]: records[slots[0][0]]}:
        raise ValueError("Probe answers changed")
    out = dict(proof=proof, records=records, traces=traces, costs=summary)
    save(folder / ("probe.json" if mode == "probe" else "record.json"), dict(out, seal=digest(out)))
    print(code, mode, len(records), cache.added, summary, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("probe", "measure", "replay"))
    cli.add_argument("code", choices=task.prev.CODES)
    args = cli.parse_args()
    run(args.code, args.mode)
