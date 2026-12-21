"""Report transcript support with a fixed next utterance, fixed preceding cue, and balanced groups."""

from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest

from . import story_bridge as job
from . import story_bridge_contrast as setup
from . import story_bridge_pairs as audit

ARMS = ("lift", "add", "value", "shared")


def difference(a, b):
    return "matched" if a > b else "other" if b > a else "equal"


def cycles(foil):
    if set(foil) != set(foil.values()) or any(k == v for k, v in foil.items()):
        raise ValueError("Expected the same set of cues permuted without fixed points")
    visited = set()
    groups = []
    for k in foil:
        if k in visited:
            continue
        group = []
        key = k
        while key not in visited:
            visited.add(key)
            group.append(key)
            key = foil[key]
        if key != k:
            raise ValueError("Not cyclic")
        groups.append(group)
    return groups


def candidate(after, base, shared):
    pre = job.margin(base["why"])
    post = job.margin(after["why"])
    return dict(
        raw=post,
        lift=post - pre,
        add=job.margin(after["add"]),
        value=job.margin(after["value"]),
        shared=shared,
        accepted=post > 0 and post > pre,
    )


def compare(records, foil):
    groups = cycles(foil)
    inverse = {v: k for k, v in foil.items()}
    if records.keys() != foil.keys():
        raise ValueError("Incomplete observations")
    scores = {}
    for m in ARMS:
        right = {k: difference(r["own"][m], r["other"][m]) for k, r in records.items()}
        left = {k: difference(r["own"][m], records[inverse[k]]["other"][m]) for k, r in records.items()}
        whole = [
            difference(sum(records[k]["own"][m] for k in g), sum(records[k]["other"][m] for k in g))
            for g in groups
        ]
        scores[m] = dict(
            fixed_next=right,
            fixed_cue=left,
            groups=whole,
            counts=[dict(Counter(seq)) for seq in (right.values(), left.values(), whole)],
        )
    passes = Counter(
        ("yes" if r["own"]["accepted"] else "no") + "_" + ("yes" if r["other"]["accepted"] else "no")
        for r in records.values()
    )
    return dict(groups=groups, methods=scores, passes=dict(passes))


def run(code):
    job.check_time()
    doc, obs = setup.run(code, "replay")
    pairs = audit.pairs(code)
    records = {}
    for k, row in doc["requests"].items():
        f = doc["foil"][k]
        current = pairs[k]["late"]["text"]
        base = obs["answers"][row["none"]]

        def score(which, source, row=row, base=base, current=current):
            return candidate(
                obs["answers"][row[which]], base, job.join_score(pairs[source]["early"]["text"], current)
            )

        records[k] = dict(own=score("own", k), other=score("other", f), before=job.margin(base["why"]))
    stats = compare(records, doc["foil"])
    out = dict(
        development=True,
        official=False,
        program=file_digest(__file__),
        setup=digest(doc),
        observed=digest(obs),
        records=records,
        summary=stats,
    )
    save(setup.ROOT / code / "results.json", out)
    for k, v in stats["methods"].items():
        print(code, k, v["counts"])
    print(code, "pass", stats["passes"])
    return out


if __name__ == "__main__":
    for c in job.CODES:
        run(c)
