"""Post-edit counts. Credit one registered item even if several source statements cover it."""

from collections import Counter

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import story_axes, story_evidence, story_factors_eval
from . import story_delta as past


def group(ids):
    unique = sorted(set(ids))
    labels = [k.rsplit("-", 1)[0] for k in unique]
    by_part = Counter(labels)
    pairs = sorted({p[:-2] for p in labels if p[-2:] == "-0" and p[:-2] + "-1" in by_part})
    return dict(
        examples=unique, parts=sorted(by_part), pairs=pairs, counts=[len(unique), len(by_part), len(pairs)]
    )


def interview(plan, marks):
    # Different chapter cards break continuity. An unfinished sentence cannot be
    # credited by joining its beginning and end across a card.
    same, all_seen = set(), set()
    for chapter, card in zip("ABC", plan["chapters"], strict=True):
        hit = story_evidence.trace(card["cuts"], marks)["complete"]
        all_seen.update(hit)
        same.update(k for k in hit if k.startswith(chapter))
    return dict(chapter=group(same), anywhere=group(all_seen))


def record(code, p, marks):
    base = story_factors_eval.metrics(code, p, marks)
    if code == "P05":
        count = interview(p, marks)
        if count["chapter"]["examples"] != base["hits"] or count["chapter"]["counts"][2] != base["paired"]:
            raise ValueError("Same-chapter counts must match existing measurements")
        return dict(**count, seconds=base["seconds"])
    if code != "P08":
        raise ValueError(code)
    return dict(plot=base["hits"], count=base["whole"], seconds=base["seconds"])


def old(code, marks):
    grids = {}
    scores = {}
    for module in [story_axes, past]:
        path = module.ROOT / code
        grid = read(path / "plans.json")
        previous = read(path / "impact.json")
        if previous["seal"] != digest(grid) or previous["official"]:
            raise ValueError("Archive drift")
        if module is past and (
            previous["previous"] != digest(scores["story_axes"]) or previous["marks"] != digest(marks)
        ):
            raise ValueError("Different prior archive or reference")
        grids[module.ROOT.name] = grid
        scores[module.ROOT.name] = previous
    baseline = scores["story_delta"]
    results = {}
    for tag, grid in grids.items():
        for k, p in grid["plans"].items():
            if story_factors_eval.metrics(code, p, marks) != scores[tag]["results"][k]:
                raise ValueError("Changed baseline")
            row = record(code, p, marks)
            if results.setdefault(k, row) != row:
                raise ValueError("Inconsistent archive")
    return baseline, results


if __name__ == "__main__":
    marks = story_evidence.examples("P05")
    prior, results = old("P05", marks)
    print("P05 old plans / chapter / anywhere")
    for name, r in results.items():
        print(name, r["chapter"]["counts"], r["anywhere"]["counts"])
