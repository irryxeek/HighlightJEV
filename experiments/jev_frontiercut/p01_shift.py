"""Time-shift P01 excerpts without selecting on reference locations. Export zero-offset edits only."""

import argparse
import math
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.direct import question

from . import p01_adaptive, p01_keep, pilot
from . import recheck_p01 as re
from .local_p01_arms import check_time

ROOT = p01_keep.ROOT.parent / "move"
PROTOCOL = Path(__file__).with_name("p01_shift_1220.md")
SHIFTS = (-4.5, -3.0, -1.5, 0.0, 1.5, 3.0, 4.5)
BLOCKS = "ABCDE"
OPTIONS = {k: f"Block {k}." for k in BLOCKS}
OPTIONS["unclear"] = "The relevant action cannot be located in the footage."
PROMPT = {
    "head": "To show the full scoring play, in which block is the FIRST necessary action seen? Find the start of the pass, drive or rebound directly leading to the final shot, or the release if it is the first part shown. Choose its location, not the most exciting image.",
    "tail": "To show the full scoring play, in which block is the LAST necessary action seen? Find the moment when the ball has gone in and the result of the final attempt is first clear. Exclude celebrations or the following possession. If the result cannot be verified, say so.",
}
ARMS = ("trim", "keep", "locate")


def locate_questions():
    pairs = list(OPTIONS.items())
    return {
        side + str(i): question(prompt, dict(pairs[i:] + pairs[:i]))
        for i in range(len(pairs))
        for side, prompt in PROMPT.items()
    }


def locate(prob):
    if (
        set(prob) != set(OPTIONS)
        or not math.isclose(sum(prob.values()), 1, abs_tol=1e-5)
        or not all(0 <= x <= 1 for x in prob.values())
    ):
        raise ValueError("Invalid locator distribution")
    keys = [k for k, v in prob.items() if v == max(prob.values())]
    return keys[0] if len(keys) == 1 else "unclear"


def actions(head, tail):
    if head not in OPTIONS or tail not in OPTIONS:
        raise ValueError("Unexpected block")
    if "unclear" in (head, tail) or BLOCKS.index(head) > BLOCKS.index(tail):
        return ["unclear", "unclear"]
    return ["keep" if head == "A" else "trim", "keep" if tail == "E" else "trim"]


def summarize(arm, answers):
    if arm == "locate":
        p = {
            side: {k: sum(answers[side + str(i)]["probabilities"][k] for i in range(6)) / 6 for k in OPTIONS}
            for side in PROMPT
        }
        pair = [locate(p[k]) for k in PROMPT]
        return dict(blocks=pair, instruction=actions(*pair), probabilities=p)
    p = pilot.combine(answers, p01_adaptive.SPEC if arm == "trim" else p01_keep.SPEC)
    cmds = [p01_keep.instruction(p[k], keep=arm == "keep") for k in PROMPT]
    return dict(instruction=cmds, probabilities=p)


def runs(arm, measure):
    check_time()
    cache = Cache(False)
    source, obs, obs_key, *_ = re.prepare(cache)
    manifest = read(re.DEST / "inputs.json")
    prior = read(p01_adaptive.ROOT / "plans.json")
    prev = read(p01_keep.ROOT / "plans.json")
    cfg = read(p01_keep.ROOT / "inputs.json")
    if (
        manifest["observations"] != obs_key
        or manifest["source"] != file_digest(source)
        or prev["proof"] != digest(cfg)
        or cfg["baseline"] != digest(prior)
        or cfg["model"] != cache.model
        or len(prior["responses"]) != 26
    ):
        raise ValueError("Changed source or response set")
    frames = [f for batch in obs for f in batch["frames"]]
    words = read(pilot.ROOT / "words/P01.json")["words"]
    brief = (source.parent.parent.parent / "instruction.md").read_text().strip()
    qs = {
        "keep": pilot.tasks(p01_keep.SPEC),
        "trim": pilot.tasks(p01_adaptive.SPEC),
        "locate": locate_questions(),
    }[arm]
    proof = dict(
        arm=arm, protocol=file_digest(PROTOCOL), prior=digest(prev), questions=qs, shifts=list(SHIFTS)
    )
    save(ROOT / (arm + "_inputs.json"), proof)
    table = {}
    stamps = {}
    for i, (parent, before) in enumerate(prior["responses"].items()):
        items = []
        for dt in SHIFTS:
            check_time()
            a, b = [v + dt for v in before["span"]]
            if not 0 <= a < b <= obs[-1]["end"]:
                raise ValueError("Shift extends beyond input")
            state, imgs = p01_keep.state(brief, [a, b], frames, words)
            req = api.request_key(cache.tag, state, imgs, qs)
            cached = dt == 0 and arm != "locate"
            if cached:
                target = parent if arm == "trim" else prev["responses"][parent]["key"]
                if req != target:
                    raise ValueError("Original input cannot be reused")
            cache.measure = measure and not cached
            answers, tr = api.call(cache, state, imgs, qs)
            resp = summarize(arm, answers)
            if cached:
                stored = before if arm == "trim" else prev["responses"][parent]
                if stored["probabilities"] != resp["probabilities"]:
                    raise ValueError("Replayed action mismatch")
            stamps[req] = tr
            items.append(dict(key=req, shift=dt, span=[a, b], pts=[f["pts"] for f in imgs], **resp))
        table[parent] = items
        if i % 4 == 0:
            print(arm, i + 1, len(table), len(stamps), cache.added, flush=True)
    save(
        ROOT / (arm + ".json"),
        dict(proof=digest(proof), table=table, cost=trace_summary(list(stamps.values()))),
    )
    print(arm, "cache misses", cache.added, "requests", len(stamps), flush=True)
    return source


def load():
    all_rows = {}
    cfg = read(p01_keep.ROOT / "plans.json")
    for arm in ARMS:
        proof = read(ROOT / (arm + "_inputs.json"))
        doc = read(ROOT / (arm + ".json"))
        if (
            proof["protocol"] != file_digest(PROTOCOL)
            or doc["proof"] != digest(proof)
            or proof["prior"] != digest(cfg)
            or set(doc["table"]) != set(cfg["responses"])
        ):
            raise ValueError("Stale answers")
        all_rows[arm] = doc["table"]
    for parent in all_rows["trim"]:
        for dt, *items in zip(SHIFTS, *(data[parent] for data in all_rows.values()), strict=True):
            if any(
                x["shift"] != dt or x["span"] != items[0]["span"] or x["pts"] != items[0]["pts"]
                for x in items
            ):
                raise ValueError("Unpaired trials")
    return all_rows


def zero(items):
    [original] = [x for x in items if x["shift"] == 0]
    return original


def cuts():
    data = load()
    slots = read(p01_keep.ROOT / "inputs.json")["slots"]
    old = read(re.DEST / "plans.json")["plans"]
    known = p01_keep.existing()
    for k, row in read(p01_keep.ROOT / "plans.json")["plans"].items():
        known.setdefault(digest(row["cuts"]), [p01_keep.ROOT.name, k])
    plans = {}
    aliases = {}
    for bank, keys in slots.items():
        prior = old[bank]
        original = [zero(data["locate"][key]) for key in keys]
        if [v["span"] for v in original] != prior["cuts"]:
            raise ValueError("Attempt to export shifted windows")
        choices = [[d == "trim" for d in row["instruction"]] for row in original]
        for label, spans in p01_adaptive.crops(prior["cuts"], choices).items():
            name = bank + "_" + label
            h = digest(spans)
            if h in known:
                aliases[name] = known[h]
            else:
                plans[name] = dict(
                    kept=prior["kept"], cuts=spans, seconds=math.fsum(b - a for a, b in spans), keys=keys
                )
                known[h] = [ROOT.name, name]
    save(
        ROOT / "plans.json",
        dict(protocol=file_digest(PROTOCOL), source=digest(data), aliases=aliases, plans=plans),
    )
    print("new edits", len(plans), "reused", len(aliases))
    return plans


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=("measure", "replay", "plan", "export"))
    p.add_argument("arm", choices=ARMS, nargs="?")
    cli = p.parse_args()
    if cli.stage in ("plan", "export"):
        schedules = cuts()
        if cli.stage == "export":
            source, *_ = pilot.inputs("P01")
            re.export(source, schedules, ROOT, workers=3)
    elif cli.arm:
        runs(cli.arm, cli.stage == "measure")
    else:
        p.error("missing question choice")
