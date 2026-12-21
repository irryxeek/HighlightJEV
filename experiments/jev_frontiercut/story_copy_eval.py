"""Evaluate case-wise responses on known duplicate clips, separately from clip relevance."""

from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest

from . import story_copy as exp
from . import story_delta_decide as decide


def verify(material, actual, where, variant):
    expected = dict(actual)
    if variant != "actual":
        expected[where] = actual[variant]
    if material != expected or any(len(r["frames"]) != 8 for r in actual.values()):
        raise ValueError("Only the nominated context may change")
    matches = {}
    for label in exp.ask.ORDERS[0]:
        sides = [material[k] for k in ("before", "after") if k in material]
        exact = any(material[label] == row for row in sides)
        frames = any(material[label]["frames"] == row["frames"] for row in sides)
        if exact != frames or exact != (label == variant):
            raise ValueError("Ambiguous or incorrect duplicate case")
        matches[label] = "yes" if exact else "no"
    return matches


def pair_for(kind, obs):
    return [dict(key=r["key"], scores={s: r["scores"][kind + s] for s in exp.delta.SIDES}) for r in obs]


def responses(entry):
    result = {}
    for kind in exp.KINDS:
        pair = pair_for(kind, entry["responses"])
        decision = decide.verdict(pair, False)
        chosen = decision["decision"]
        if kind == "copy":
            chosen = dict(original="alternate", alternate="original").get(chosen, chosen)
        labels = {}
        for who in exp.ask.ORDERS[0]:
            values = [d["sides"][who] for d in decision["details"]]
            names = [e["label"] for e in values]
            labels[who] = dict(
                answer=names[0] if names[0] == names[1] else "disputed", net=[e["signal"] for e in values]
            )
        result[kind] = dict(labels=labels, prefer=chosen)
    return result


def grade(control, obs):
    correct = "yes" if control else "no"
    if obs not in ("yes", "no"):
        return "unresolved"
    return "correct" if correct == obs else "incorrect"


def review(doc):
    where_keys = doc["proof"]["positions"]
    groups = {}
    counts = {
        k: Counter()
        for k in (
            "copy_positive",
            "copy_negative",
            "clean_negative",
            "unique_repeated",
            "unique_matched_clean",
        )
    }
    align = Counter()
    for where, k in where_keys.items():
        versions = doc["records"][where]
        original = versions["actual"]["material"]
        scores = {}
        for v in exp.VARIANTS:
            row = versions[v]
            goal = verify(row["material"], original, where, v)
            predictions = responses(row)
            for who, expected in goal.items():
                bucket = (
                    "clean_negative"
                    if v == "actual"
                    else "copy_positive"
                    if expected == "yes"
                    else "copy_negative"
                )
                counts[bucket][grade(expected == "yes", predictions["copy"]["labels"][who]["answer"])] += 1
            scores[v] = predictions
        for v in ("original", "alternate"):
            counts["unique_repeated"][scores[v]["unique"]["labels"][v]["answer"]] += 1
            counts["unique_matched_clean"][scores["actual"]["unique"]["labels"][v]["answer"]] += 1
        for kind in exp.KINDS:
            n = sum(
                scores[v][kind]["prefer"] == winner
                for v, winner in [("original", "alternate"), ("alternate", "original")]
            )
            align[kind + "_empty" if n == 0 else kind + "_one" if n == 1 else kind + "_both"] += 1
        groups[where] = dict(key=k, answers=scores)
    return dict(
        code=doc["code"],
        official=False,
        synthetic=True,
        seal=digest(doc),
        implementation=file_digest(__file__),
        groups=groups,
        grade={k: dict(v) for k, v in counts.items()},
        switches=dict(align),
        cost=doc["cost"],
    )


def main():
    records = {c: exp.run(c, exp.CpuCache(False)) for c in ("P05", "P08")}
    for code, doc in records.items():
        data = review(doc)
        save(exp.ROOT / code / "check.json", data)
        print(code, data["grade"], data["switches"])


if __name__ == "__main__":
    main()
