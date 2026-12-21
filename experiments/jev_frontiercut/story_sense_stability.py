"""Leave one response order out. The production EDL and the decision rule remain frozen."""

import math
from collections import Counter
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_sense as job
from . import story_sense_control as control
from . import story_sense_cut as cut
from . import story_sense_decide as decide

PROTOCOL = Path(__file__).with_name("story_sense_stability_1221.md")


def rotated(answer, leave):
    if type(leave) is not int or leave not in range(3):
        raise ValueError("One answer order must be excluded")
    return {
        kind: {
            label: math.fsum(answer[kind + str(i)]["probabilities"][label] for i in range(3) if i != leave)
            / 2
            for label in job.OPTIONS
        }
        for kind in job.STEMS
    }


def read_raw(entry):
    raw = read(job.ROOT / "raw" / (entry["key"] + ".json"))
    data = raw["payload"]
    if (
        digest(data) != raw["sha"]
        or data["key"] != entry["key"]
        or data["questions"] != job.questions()
        or job.combine(data["answers"]) != entry["answers"]
    ):
        raise ValueError("Unverified raw answers")
    return data["answers"]


def alternatives(pair):
    rows = [read_raw(x) for x in pair]
    return [
        [dict(key=entry["key"], answers=rotated(obs, leave)) for entry, obs in zip(pair, rows, strict=True)]
        for leave in range(3)
    ]


def priority(local):
    return sorted(k for k, r in local.items() if r["decision"] == "alternate")


def change_category(original, altered):
    main = decide.original.strongest(original)
    other = decide.original.strongest(altered)
    if main == other:
        return "same"
    if main is None or other is None or other not in priority(original) or main not in priority(altered):
        return "eligibility"
    return "ranking"


def status(record):
    a, b = record["aligned"]
    if "skip" in (a, b):
        return "unclear"
    return "same_clip" if a == b else "same_display"


def control_report():
    old = read(control.ROOT / "answers.json")
    verified = read(control.ROOT / "results.json")
    if verified["answers"] != digest(old):
        raise ValueError("Changed controls")
    outcome = {}
    for tag, r in old["rows"].items():
        variants = alternatives(r["entries"])
        outcome[tag] = {}
        for m in job.STEMS:
            before = verified["rows"][tag]["strict"][m]["pick"]
            values = [job.verdict([entry["answers"] for entry in pair], m)["pick"] for pair in variants]
            outcome[tag][m] = dict(
                before=before, leave_one_out=values, stable=all(v == before for v in values)
            )
    return {
        m: dict(Counter("stable" if r[m]["stable"] else "changed" for r in outcome.values()))
        for m in job.STEMS
    }, outcome


def inspect_task(code):
    f = cut.ROOT / code
    obs, grid, inputs = [read(f / (name + ".json")) for name in ("observed", "plans", "input")]
    if (
        read(cut.ROOT / "locked.json")[code] != digest(grid)
        or grid["record"] != digest(obs)
        or obs["inputs"] != digest(inputs)
    ):
        raise ValueError("Unverified results")
    kept = {k: pair for k, pair in obs["records"].items() if not inputs["slots"][k]["missing"]}
    runs = {k: alternatives(pair) for k, pair in kept.items()}
    histories = {}
    for m in job.STEMS:
        positions, unique, applied = {}, {}, {}
        for tag, local in grid["decisions"].items():
            if not tag.endswith("_" + m):
                continue
            old_pick = decide.original.strongest(local)
            if old_pick != grid["changed"][tag]:
                raise ValueError("Unexpected previous selection")
            sims = []
            for omit in range(3):
                sim = {
                    k: dict(index=r["index"], **decide.decide(inputs["slots"][k], runs[k][omit], m))
                    if k in kept
                    else r
                    for k, r in local.items()
                }
                sims.append(sim)
            chosen = [decide.original.strongest(x) for x in sims]
            flags = [change_category(local, x) for x in sims]
            applied[tag] = dict(
                main=old_pick, without=chosen, mechanism=flags, stable=all(k == old_pick for k in chosen)
            )
            for k, r in local.items():
                if k not in kept:
                    if r["decision"] != "missing":
                        raise ValueError("Missing text must be protected")
                    continue
                if r["decision"] != decide.decide(inputs["slots"][k], kept[k], m)["decision"]:
                    raise ValueError("Decision changed")
                choices = [x[k]["decision"] for x in sims]
                key = digest([e["key"] for e in kept[k]])
                v = dict(
                    decision=r["decision"],
                    status=status(r),
                    without=choices,
                    stable=all(x == r["decision"] for x in choices),
                )
                if unique.setdefault(key, v) != v:
                    raise ValueError("Same request pair yielded different choices")
                positions[k] = v
        if positions.keys() != kept.keys() or len(applied) != 4:
            raise ValueError("Incomplete replay")

        def counts(x):
            return dict(
                count=len(x),
                stable=sum(v["stable"] for v in x.values()),
                by_display=dict(Counter(k["status"] for k in x.values())),
            )

        totals = dict(
            positions=counts(positions),
            distinct=counts(unique),
            guarded=len(obs["records"]) - len(positions),
            applied=dict(
                Counter(
                    ("swap" if v["main"] else "stay") + ("_stable" if v["stable"] else "_changed")
                    for v in applied.values()
                )
            ),
            mechanism=dict(Counter(y for v in applied.values() for y in v["mechanism"])),
        )
        histories[m] = dict(totals=totals, positions=positions, applied=applied)
        print(code, m, totals)
    out = dict(
        development=True,
        official=False,
        grid=digest(grid),
        program=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        history=histories,
    )
    save(f / "stability.json", out)
    return out


if __name__ == "__main__":
    print("Control", control_report()[0])
    for code in cut.CODES:
        inspect_task(code)
