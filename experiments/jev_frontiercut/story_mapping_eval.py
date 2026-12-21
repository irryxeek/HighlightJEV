"""Score only the full sealed permutation table, without constructing alternative edits."""

from itertools import permutations
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_cues, story_evidence, story_recheck
from . import story_mapping as exp
from .local_p01_arms import check_time


def metrics(code, plan, reference, original):
    if not plan:
        return dict(feasible=False, hits=0, overlap=0, paired=0, content=0, seconds=0, same=False)
    compare = story_recheck.compare(code, plan, original)
    if code == "P05":
        info = story_cues.measure(plan, reference)
        amount = info["whole"]
        content = info["fraction"]
        paired = info["paired"]
    else:
        amount = len(story_evidence.trace(plan["cuts"], reference)["complete"])
        content = paired = None
    return dict(
        feasible=True,
        hits=amount,
        overlap=compare["iou"],
        content=content,
        paired=paired,
        seconds=plan["seconds" if code == "P05" else "duration"],
        same=compare["same"],
    )


def describe(original, others):
    if not original["feasible"] or not others:
        raise ValueError("No valid baseline or contrast")
    useful = ["hits", "overlap", "seconds"]
    if original["content"] is not None:
        useful += ["content", "paired"]
    out = dict(
        n=len(others), failed=sum(not x["feasible"] for x in others), unchanged=sum(x["same"] for x in others)
    )
    for k in useful:
        a = original[k]
        scores = [x[k] for x in others]
        out[k] = dict(
            original=a,
            mean=mean(scores),
            lower=sum(s < a for s in scores),
            equal=sum(s == a for s in scores),
            higher=sum(s > a for s in scores),
        )
    return out


def analyze():
    check_time()
    proof = read(exp.ROOT / "inputs.json")
    data = read(exp.ROOT / "decisions.json")
    if (
        proof["protocol"] != file_digest(exp.PROTOCOL)
        or proof["roles"] != {k: list(v) for k, v in exp.ROLES.items()}
        or proof["sources"] != digest(exp.inputs())
        or data["seal"] != digest(proof)
        or set(data["trials"]) != {"_".join(spec) for spec in exp.specs()}
    ):
        raise ValueError("Invalid evaluation lock")
    for keys in exp.specs():
        batch = data["trials"]["_".join(keys)]
        if [tuple(t["order"]) for t in batch] != list(permutations(exp.ROLES[keys[0]])):
            raise ValueError("Incomplete comparison")
    marks = {code: story_evidence.examples(code) for code in exp.ROLES}
    summary = {}
    for keys in exp.specs():
        code = keys[0]
        tag = "_".join(keys)
        batch = data["trials"][tag]
        source = batch[0]["plan"]
        results = [metrics(code, t["plan"], marks[code], source) for t in batch]
        groups = {"all": results[1:]}
        if code == "P08":
            roles = exp.ROLES[code]
            groups["middle"] = [
                r
                for t, r in zip(batch[1:], results[1:], strict=True)
                if t["order"][0] == roles[0] and t["order"][-1] == roles[-1]
            ]
            if len(groups["middle"]) != 23 or roles[0] != "identity" or roles[-1] != "ending":
                raise ValueError("Invalid role subset")
        summary[tag] = {k: describe(results[0], v) for k, v in groups.items()}
        for kind, part in summary[tag].items():
            print(
                tag,
                kind,
                part["hits"],
                "mean overlap",
                round(part["overlap"]["mean"], 3),
                "same",
                part["unchanged"],
                "failed",
                part["failed"],
                flush=True,
            )
    save(
        exp.ROOT / "diagnosis.json",
        dict(official=False, trial=digest(data), marks=digest(marks), results=summary),
    )


if __name__ == "__main__":
    analyze()
