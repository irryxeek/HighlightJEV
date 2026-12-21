"""Paired checks on alternatives. Count distinct proposals and keep the two sources separate."""

from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import story_tradeoff as job


def rows(record):
    groups = {}
    for label in ("duels", "universe"):
        ordered = {}
        for item in record[label]["comparisons"]:
            a, b = item["keys"]
            key = tuple(sorted((a, b)))
            if a == b or key in ordered or a.rsplit("/", 1)[0] != b.rsplit("/", 1)[0]:
                raise ValueError("Need unique pairs from the same initial edit")
            y = dict(zip([a, b], item["deltas"], strict=True))
            if y[a] == y[b]:
                if item["outcome"] != "equal":
                    raise ValueError("Tied gain classified as a win")
                continue
            winner = item["winner"]
            if winner not in key or item["outcome"] != (
                "higher" if y[winner] == max(y.values()) else "lower"
            ):
                raise ValueError("Missing comparison or wrong direction")
            ordered[key] = (tuple(y[k] for k in key), item["outcome"] == "higher")
        groups[label] = ordered
    if any(groups["universe"].get(pair) != x for pair, x in groups["duels"].items()):
        raise ValueError("Earlier competition absent from the full set")
    groups["other"] = {k: v for k, v in groups.pop("universe").items() if k not in groups["duels"]}
    return groups


def paired(test, late):
    if test.keys() != late.keys() or any(test[k][0] != late[k][0] for k in late):
        raise ValueError("Incomparable alternatives")
    counts = Counter()
    starts = Counter()
    for pair, (_, chosen) in test.items():
        starts[pair[0].rsplit("/", 1)[0]] += 1
        counts[("both_wrong", "improve", "lose", "both_right")[int(chosen) + 2 * int(late[pair][1])]] += 1
    return dict(
        counts=dict(counts),
        starts=dict(starts),
        total=len(late),
        higher=counts["improve"] + counts["both_right"],
    )


def main():
    for code in ("P05", "P08"):
        root = job.ROOT / code
        doc = read(root / "impact.json")
        if doc["official"] or doc["seal"] != digest(read(root / "plans.json")):
            raise ValueError("Invalid replay")
        late = rows(doc["methods"]["late"])
        grouped = {}
        for name, rec in doc["methods"].items():
            grouped[name] = {k: paired(v, late[k]) for k, v in rows(rec).items()}
        print(code, grouped["support_add"])
        save(
            root / "paired_counts.json",
            dict(official=False, development=True, source=digest(doc), pairs=grouped),
        )


if __name__ == "__main__":
    main()
