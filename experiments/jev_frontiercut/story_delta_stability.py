"""Audit order sensitivity, cross-option influences and natural matched contexts, offline."""

from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_delta as job
from . import story_delta_decide as choose

PROTOCOL = Path(__file__).with_name("story_stability_1221.md")


def rebuild(raw, kind, skip):
    output = {}
    prompts = job.pilot.tasks(job.spec(kind))
    for key in raw["traces"]["real"][kind]:
        record = read(job.api.ROOT / "raw" / (key + ".json"))
        answer = record["output"]
        if record["sha256"] != digest(answer) or answer["key"] != key or answer["questions"] != prompts:
            raise ValueError("Raw choices or cache changed")
        job.api.check_answers(dict(questions=prompts), answer["answers"])
        output[key] = group(answer["answers"], skip)
    return output


def group(answers, skip):
    if skip not in (None, 0, 1, 2):
        raise ValueError("Unknown rotation")
    result = {}
    for side in job.SIDES:
        rows = [answers[side + str(i)]["probabilities"] for i in range(3) if i != skip]
        for row in rows:
            choose.label(row)
        result[side] = {k: sum(r[k] for r in rows) / len(rows) for k in job.ANSWERS}
    return result


def rerank(raw, doc, grid, method, skip):
    kind, safe = choose.METHODS[method]
    rebuilt = rebuild(raw, kind, skip)
    decisions = {}
    for k, r in raw["records"].items():
        regenerated = [dict(key=t["key"], scores=rebuilt[t["key"]]) for t in r["real"][kind]]
        if skip is None and regenerated != r["real"][kind]:
            raise ValueError("New averaging differs")
        decisions[k] = dict(index=doc["slots"][k]["index"], **choose.verdict(regenerated, safe))
    selections = {}
    for base in doc["starts"]:
        local = {k: v for k, v in decisions.items() if doc["slots"][k]["base"] == base}
        tag = base + "_" + method
        selected = choose.original.strongest(local)
        original = grid["changed"][tag]
        if skip is None and (selected != original or local != grid["decisions"][tag]):
            raise ValueError("Archived edit could not be restored")
        selections[base] = dict(
            selected=selected,
            different=selected != original,
            leads={k: v["margin"] for k, v in local.items() if v["decision"] == "alternate"},
        )
    flipped = [
        k
        for k, v in decisions.items()
        if v["decision"] != grid["decisions"][doc["slots"][k]["base"] + "_" + method][k]["decision"]
    ]
    return dict(choices=selections, changed=flipped)


def transitions(raw, kind):
    matches = {}
    for item in raw["records"].values():
        for i, obs in enumerate(item["real"][kind]):
            for side, role in zip(job.SIDES, job.ask.ORDERS[i], strict=True):
                other = item["duplicate"][kind][job.ask.ORDERS[0].index(role)]
                prev = obs["scores"][side]
                new = other["scores"][side]
                data = dict(
                    real=choose.label(prev),
                    duplicate=choose.label(new),
                    delta=(new["yes"] - new["no"]) - (prev["yes"] - prev["no"]),
                )
                if matches.setdefault((obs["key"], side), data) != data:
                    raise ValueError("Control alignment drift")
    if len(matches) != raw["costs"]["real"][kind]["calls"] * 2:
        raise ValueError("Missing counterpart")
    return dict(
        sides=len(matches),
        labels=dict(Counter(v["real"] + "_" + v["duplicate"] for v in matches.values())),
        mean_delta=mean(v["delta"] for v in matches.values()),
        mean_abs=mean(abs(v["delta"]) for v in matches.values()),
    )


def contexts(doc, raw):
    groups = defaultdict(dict)
    for k, r in raw["records"].items():
        s = doc["slots"][k]
        pair = sorted(tuple(s[x]) for x in job.ask.ORDERS[0])
        context = digest([s["before"], s["after"]])
        identity = digest([s["goal"], *pair])
        sides = [job.ask.ORDERS[0].index(x) for x in sorted(job.ask.ORDERS[0], key=s.get)]
        roles = [job.ask.ORDERS[0][i] for i in sides]
        record = dict(key=k, before=s["before"], after=s["after"], pair=pair, goal=s["goal"], votes={})
        for kind in job.STEMS:
            d = choose.verdict(r["real"][kind], False)
            record["votes"][kind] = dict(
                winner=roles.index(d["decision"]) if d["decision"] in roles else None,
                scores=[[p["sides"][role]["signal"] for p in d["details"]] for role in roles],
            )
        groups[identity].setdefault(context, record)
    return [list(items.values()) for items in groups.values() if len(items) > 1]


def measure(code):
    doc, raw = choose.prepared(code)
    grid = read(job.ROOT / code / "plans.json")
    if grid["record"] != digest(raw):
        raise ValueError("Decision file mismatch")
    output = dict(
        code=code,
        protocol=file_digest(PROTOCOL),
        grid=digest(grid),
        comparisons={k: transitions(raw, k) for k in job.STEMS},
        contexts=contexts(doc, raw),
        data={},
    )
    for method in choose.METHODS:
        versions = [rerank(raw, doc, grid, method, i) for i in (None, 0, 1, 2)]
        changes = sorted({k for choice in versions for k in choice["changed"]})
        affected = sorted(
            {name for choice in versions for name, v in choice["choices"].items() if v["different"]}
        )
        output["data"][method] = dict(runs=versions, decision_changes=changes, edit_changes=affected)
        print(code, method, "changed decisions", len(changes), "changed edits", len(affected), affected)
    save(job.ROOT / code / "stability.json", output)
    print(code, output["comparisons"], "context groups", len(output["contexts"]))


if __name__ == "__main__":
    for code in job.task.prev.CODES:
        measure(code)
