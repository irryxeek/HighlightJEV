"""Offline review of approved position rankings with identical round-trip cut plans."""

from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import story_evidence
from . import story_factors_eval as measure
from . import story_priority_eval as prev
from . import story_replace_eval as evaluate
from . import story_tradeoff as job


def winners(values, pairs):
    out = []
    for a, b in pairs:
        delta = values[a] - values[b]
        out.append(dict(keys=[a, b], winner=None if delta == 0 else a if delta > 0 else b, delta=delta))
    return out


def outcomes(pairs, available):
    scored = prev.compare_gain(pairs, available)
    return dict(outcomes=dict(Counter(x["outcome"] for x in scored)), comparisons=scored)


def review(doc):
    code = doc["code"]
    marks = story_evidence.examples(code)
    task = job.job.task
    grid = read(job.earlier.previous.axis.ROOT / code / "plans.json")
    old = read(job.earlier.previous.axis.ROOT / code / "impact.json")
    contests = read(job.earlier.ROOT / code / "impact.json")
    same = read(job.job.ROOT / code / "impact.json")
    if (
        doc["old"] != digest(grid)
        or old["seal"] != digest(grid)
        or same["previous"] != digest(old)
        or same["marks"] != digest(marks)
        or contests["history"] != digest(old)
        or same["available"] != old["available"]
    ):
        raise ValueError("Review data changed")
    available = old["available"]
    previous = {}
    for kind, result in contests["methods"].items():
        if [r["keys"] for r in result["pairs"]] != doc["duels"]:
            raise ValueError("Judge inputs differ")
        restored = outcomes([dict(keys=r["keys"], winner=r["winner"]) for r in result["pairs"]], available)
        if restored["outcomes"] != result["outcomes"] or any(
            row["outcome"] != ref["outcome"] or row["deltas"] != ref["deltas"]
            for row, ref in zip(restored["comparisons"], result["pairs"], strict=True)
        ):
            raise ValueError("Could not restore old comparisons")
        previous[kind] = result["outcomes"]
    methods = {}
    for name, values in doc["values"].items():
        changes = {}
        scores = {}
        for tag, decision in doc["decisions"][name].items():
            k = decision["chosen"]
            after = measure.metrics(code, decision["plan"], marks)
            if after != available[k]["summary"] or decision["previous"] != grid["changed"][tag]:
                raise ValueError("Recreated edit does not match")
            if decision["previous"] == k:
                if decision["plan"] != grid["plans"][tag]:
                    raise ValueError("Unchanged plan mismatch")
                continue
            sig = digest([task.base.physical(p) for p in (grid["plans"][tag], decision["plan"])])
            effect = evaluate.diff(old["results"][tag], after)
            scores[tag] = dict(chosen=k, previous=decision["previous"], effect=effect, signature=sig)
            record = changes.setdefault(sig, dict(effect=effect, settings=[]))
            if record["effect"] != effect:
                raise ValueError("Non-reproducible edit")
            record["settings"].append(tag)
        methods[name] = dict(
            duels=outcomes(winners(values, doc["duels"]), available),
            universe=outcomes(winners(values, doc["universe"]), available),
            changes=scores,
            physical=changes,
            kinds=dict(Counter(row["effect"]["change"] for row in changes.values())),
            ties=sum(x["tied"] for x in doc["decisions"][name].values()),
        )
    return dict(
        code=code,
        development=True,
        official=False,
        seal=digest(doc),
        audit=digest(same),
        prior=previous,
        methods=methods,
    )


def main():
    docs = [job.prepare(c) for c in job.job.task.prev.CODES]
    for d in docs:
        payload = review(d)
        save(job.ROOT / d["code"] / "impact.json", payload)
        print(d["code"], payload["prior"])
        for name, report in payload["methods"].items():
            print(
                name,
                report["duels"]["outcomes"],
                report["universe"]["outcomes"],
                len(report["changes"]),
                report["kinds"],
                report["ties"],
            )


if __name__ == "__main__":
    main()
