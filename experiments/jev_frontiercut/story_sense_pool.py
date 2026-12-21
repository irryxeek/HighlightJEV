"""Diagnose where legal one-slot improvements disappear. Never select or export a reference-driven cut."""

import argparse
from collections import Counter
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_replace as task
from . import story_sense_cut as cut
from . import story_sense_decide as decide
from .local_p01_arms import check_time

PROTOCOL = Path(__file__).with_name("story_sense_pool_1221.md")
DEPTH = {"first": 1, "two": 2, "three": 3, "all": None}


def prepare(code):
    check_time()
    doc = task.locked(code)
    g = task.base.grid(code)[0]
    sources = task.base.sources(code)[0]
    pools = {}
    for key, r in doc["slots"].items():
        base = r["base"]
        start = doc["starts"][base]
        rows = sources[r["arm"]]
        j = r["index"]
        seq = task.segments(start)
        mode = g["edits"][base]["mode"]
        raw = (
            task.talk_options(rows, start, seq, j, mode)
            if code == "P05"
            else task.film_options(rows, start, seq, j)
        )
        seqs = sorted(
            raw,
            key=lambda z: (-z[1], abs(task.length(rows, z[0]) - task.length(rows, seq[j])), z[0][0], z[0][1]),
        )
        opts = [x for x, _ in seqs]
        if (opts[0] if opts else None) != r["alternate"] or len(opts) != r["available"]:
            raise ValueError("Prior candidate priority cannot be reproduced")
        if len({tuple(o) for o in opts}) != len(opts):
            raise ValueError("Duplicate candidate")
        pools[key] = opts
    doc_id = digest([pools, digest(doc), file_digest(PROTOCOL)])
    result = dict(
        code=code,
        count=sum(map(len, pools.values())),
        slots=len(pools),
        nominees=sum(bool(x) for x in pools.values()),
        identity=doc_id,
    )
    save(cut.ROOT / code / "pool_identity.json", result)
    print(result, flush=True)
    return doc, pools, sources


def funnel(exists, improved, decision, executed):
    if improved and not exists:
        raise ValueError("The first alternative must belong to the pool")
    if executed and decision != "alternate":
        raise ValueError("Cannot execute unapproved replacement")
    if not exists:
        return "no_gain_possible"
    if not improved:
        return "shortlist"
    if decision == "missing":
        return "missing"
    if decision != "alternate":
        return "choice"
    return "applied" if executed else "priority"


def same_fact(a, b):
    return any(x != y and x.rsplit("-", 1)[0] == y.rsplit("-", 1)[0] for x in a for y in b)


def duplicate(slot, rows, alt, marks):
    from .story_evidence import trace

    chapter = "ABC"[slot["index"] // 2]
    within = {tag: w for tag, w in marks.items() if tag.startswith(chapter)}

    def complete(positions):
        return trace([task.interval(rows, positions)], within)["complete"]

    context = complete(slot["before"] or slot["after"])
    a, b = complete(slot["original"]), complete(alt)
    left, right = [same_fact(context, x) for x in (a, b)]

    def parts(hits):
        return {k.rsplit("-", 1)[0] for k in hits}

    return dict(
        either=left or right,
        asymmetric=left != right,
        other_adds=(left != right and bool(parts(b if left else a) - parts(context))),
        left=left,
        right=right,
    )


def profile(items, limits, groups, axes):
    out = {}
    for name, m in limits.items():
        row = {}
        for i, axis in enumerate(axes):
            opportunities = {key: max([0] + [v["delta"][i] for v in x[:m]]) for key, x in items.items()}
            row[axis] = dict(
                positions=sum(n > 0 for n in opportunities.values()),
                maximum={group: max(opportunities[k] for k in keys) for group, keys in groups.items()},
            )
        out[name] = row
    return out


def analyze(code):
    from . import story_sense_facts as facts

    sealed = read(cut.ROOT / "locked.json")
    if sealed != {name: digest(read(cut.ROOT / name / "plans.json")) for name in cut.CODES}:
        raise ValueError("Wait for both seals")
    folder = cut.ROOT / code
    doc, pools, sources = prepare(code)
    grid = read(folder / "plans.json")
    result = read(folder / "impact.json")
    if result["seal"] != sealed[code]:
        raise ValueError("Missing fixed-plan review")
    marks = facts.story_evidence.examples(code)
    if digest(marks) != result["marks"]:
        raise ValueError("Changed reference")
    axes = ["examples", "parts", "paired"] if code == "P05" else ["plot"]

    def vector(record):
        return record["chapter"]["counts"] if code == "P05" else [record["count"]]

    items = {}
    groups = {base: [] for base in doc["starts"]}
    gates = {k: {} for k in decide.METHODS}
    for key, opts in pools.items():
        check_time()
        slot = doc["slots"][key]
        base = slot["base"]
        start = doc["starts"][base]
        rows = sources[slot["arm"]]
        first = vector(result["groups"][base])
        groups[base].append(key)
        assessments = []
        for alt in opts:
            p = task.replace(rows, start, slot["index"], alt)
            after = vector(facts.record(code, p, marks))
            delta = [b - a for a, b in zip(first, after, strict=True)]
            dup = duplicate(slot, rows, alt, marks) if code == "P05" else None
            assessments.append(dict(delta=delta, dup=dup))
        items[key] = assessments
        if opts and assessments[0]["delta"][0] != result["available"][key]["difference"]["delta"]:
            raise ValueError("Changed first-candidate gain")
        for m in decide.METHODS:
            tag = base + "_" + m
            decision = grid["decisions"][tag][key]["decision"] if opts else None
            gates[m][key] = funnel(
                any(v["delta"][0] > 0 for v in assessments),
                bool(opts and assessments[0]["delta"][0] > 0),
                decision,
                grid["changed"][tag] == key,
            )
    duplication = {}
    if code == "P05":
        for name in ("first", "all"):
            duplication[name] = {
                what: sum(any(a["dup"][what] for a in rows[: DEPTH[name]]) for rows in items.values())
                for what in ("either", "asymmetric", "other_adds", "left", "right")
            }
    depths = profile(items, DEPTH, groups, axes)
    outcomes = {k: dict(Counter(v.values())) for k, v in gates.items()}
    snapshot = dict(
        official=False,
        diagnostic_only=True,
        code=code,
        protocol=file_digest(PROTOCOL),
        program=file_digest(__file__),
        source=digest(result),
        composition=digest(items),
        depths=depths,
        stages=outcomes,
        by_slot=gates,
        similar=duplication,
    )
    save(folder / "opportunity.json", snapshot)
    for k, v in depths.items():
        print(code, k, [(m, r["positions"], list(r["maximum"].values())) for m, r in v.items()])
    print(duplication, outcomes)
    return snapshot


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("prepare", "diagnose"))
    args = parser.parse_args()
    for c in cut.CODES:
        (prepare if args.mode == "prepare" else analyze)(c)
