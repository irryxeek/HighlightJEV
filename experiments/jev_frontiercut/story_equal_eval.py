"""Check sealed, budget-matched decisions, never resolving a tie with an annotation."""

from collections import Counter
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_cues, story_equal, story_evidence
from . import story_recheck as re
from .local_p01_arms import check_time

ROOT = story_equal.ROOT


def kept(code, plan, examples):
    if plan is None:
        return set()
    if code == "P05":
        detail = story_cues.measure(plan, examples)
        return {j for part in detail["chapters"] for j in part["complete"]}
    return set(story_evidence.trace(plan["cuts"], examples)["complete"])


def score(code, plan, examples, full, prior):
    hits = kept(code, plan, examples)
    matched = re.compare(code, plan, full)
    return dict(
        feasible=plan is not None,
        same=matched.get("same", False),
        iou=matched.get("iou", 0),
        whole=len(hits),
        hits=sorted(hits),
        restored=sorted(hits - prior),
        lost=sorted(prior - hits),
        seconds=0 if not plan else plan["seconds" if code == "P05" else "duration"],
    )


def summarize(draws):
    if not draws:
        raise ValueError("Missing draws")
    metrics = {k: mean(x[k] for x in draws) for k in ("feasible", "same", "iou", "whole", "seconds")}
    for field in ("lost", "restored", "hits"):
        metrics[field] = {
            k: v / len(draws) for k, v in sorted(Counter(e for x in draws for e in x[field]).items())
        }
    return metrics


def verify(doc, key, base, after, queue):
    code, tag, side = key
    loop = after["records"][tag][side]
    initial = base["records"][tag][side]["kept"]["rechecked"]
    if (
        doc["identity"] != list(key)
        or doc["archive"] != digest(after)
        or doc["seed_plans"] != digest(base)
        or doc["protocol"] != file_digest(story_equal.PROTOCOL)
        or doc["first"] != initial
        or doc["budget"] != len(loop["rechecked"])
        or doc["extra"] != len(loop["rechecked"]) - len(initial)
    ):
        raise ValueError("Budget or prior decisions changed")
    if set(doc["samples"]) != ({"second", "total"} if doc["extra"] else {"total"}):
        raise ValueError("Missing comparison")
    for level, trials in doc["samples"].items():
        fixed = set(initial) if level == "second" else set()
        groups = story_equal.policies(queue, fixed, doc["budget"], [*key, level])
        groups["follow"] = [loop["rechecked"]]
        if set(groups) != set(trials):
            raise ValueError("Missing policy")
        for method, samples in groups.items():
            for expected, item in zip(samples, trials[method], strict=True):
                if item["ids"] != expected or item["edl"] != digest(
                    story_equal.compact(doc["plans"][item["edl"]])
                ):
                    raise ValueError("Unexpected selection")
        if trials["follow"][0]["edl"] != digest(story_equal.compact(loop["plan"])):
            raise ValueError("Adaptive path changed")


def audit(code):
    root = ROOT / code
    index = read(root / "index.json")
    if index["protocol"] != file_digest(story_equal.PROTOCOL):
        raise ValueError("Protocol changed")
    bank, base, after = story_equal.inputs(code)
    inputs = {}
    for key in story_equal.keys(code):
        _, tag, side = key
        label = tag + "_" + side
        path = root / (label + ".json")
        if file_digest(path) != index["files"][label]:
            raise ValueError("Files changed")
        inputs[label] = read(path)
        queue = bank[tag.split("_")[0] + "_old" if side == "original" else tag]
        verify(inputs[label], key, base, after, queue)
    examples = story_evidence.examples(code)
    details = {}
    for label, doc in inputs.items():
        check_time()
        _, tag, side = doc["identity"]
        baseline = base["records"][tag][side]
        full = baseline["all"]["plan"]
        if not full:
            raise ValueError("Full plan not available")
        records = {}
        for level, trials in doc["samples"].items():
            prior = baseline["kept" if level == "second" else "none"]["plan"]
            prev = kept(code, prior, examples)
            scores = {k: score(code, p, examples, full, prev) for k, p in doc["plans"].items()}
            summary = {
                method: summarize([scores[x["edl"]] for x in batch]) for method, batch in trials.items()
            }
            summary["prior"] = summarize([score(code, prior, examples, full, prev)])
            summary["full"] = summarize([score(code, full, examples, full, prev)])
            records[level] = dict(summary=summary, scores=scores)
        details[label] = dict(total=doc["budget"], extra=doc["extra"], comparison=records)
    results = {}
    for level in ("total", "second"):
        matched = [v["comparison"][level]["summary"] for v in details.values() if level in v["comparison"]]
        if not matched:
            continue
        summary = {
            method: {
                field: mean(x[method][field] for x in matched)
                for field in ("feasible", "same", "iou", "whole", "seconds")
            }
            for method in matched[0]
        }
        results[level] = dict(count=len(matched), summary=summary)
        print(code, level, len(matched), flush=True)
        for k, d in summary.items():
            print(k, *[round(x, 5) for x in d.values()])
    save(
        root / "diagnosis.json",
        dict(
            official=False, input=digest(index), examples=digest(examples), results=results, records=details
        ),
    )


if __name__ == "__main__":
    for task in ("P05", "P08"):
        audit(task)
