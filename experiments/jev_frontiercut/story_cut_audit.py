"""Count missing registered statements in frozen P05 plays without changing their score."""

from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import story_evidence as ev

OUTPUT = (
    ev.pilot.ROOT.parent / "jev_frontiercut_recheck_20261220" / "diagnostic_limits" / "chapter_losses.json"
)
CASES = ("same", "wrong", "broken", "other_fragment", "absent")


def witnesses():
    marks = ev.examples("P05")
    ref = read(ev.BASE / "p05/reference.json")
    words = read(ev.pilot.ROOT / "words/P05.json")["words"]
    out = {}
    for p in ref["points"]:
        for j, clause in enumerate(p["parts"]):
            for i, hit in enumerate(clause["evidence"]):
                name = f"{p['id']}-{j}-{i}"
                a, b = hit["tokens"]
                seq = words[a : b + 1]
                if (
                    marks[name] != [seq[0][0], seq[-1][1]]
                    or "".join(w[2] for w in seq).strip() != hit["quote"]
                    or name in out
                ):
                    raise ValueError("Archive changed")
                out[name] = seq
    if set(out) != set(marks) or len(out) != 49:
        raise ValueError("Incomplete phrase reference")
    return out


def fragments(lo, hi, examples):
    """Summarize missing words for single contiguous overlaps. No disjoint cuts are joined."""
    if not 0 <= lo < hi:
        raise ValueError("Bad cut")
    out = []
    for name, tokens in examples.items():
        start, stop = tokens[0][0], tokens[-1][1]
        if not lo < stop or not hi > start:
            continue
        first = next((i for i, w in enumerate(tokens) if w[0] >= lo and w[1] <= hi), None)
        last = next((i for i, w in reversed(list(enumerate(tokens))) if w[0] >= lo and w[1] <= hi), None)
        if first is None:
            continue

        def quote(seq):
            return "".join(w[2] for w in seq).strip()

        pre, inside, post = tokens[:first], tokens[first : last + 1], tokens[last + 1 :]
        out.append(
            dict(
                key=name,
                item=name.rsplit("-", 1)[0],
                interval=[start, stop],
                full=lo <= start < stop <= hi,
                count=len(tokens),
                kept=len(inside),
                left=quote(pre),
                right=quote(post),
                kept_words=quote(inside),
                head=round(max(0, lo - start), 4),
                tail=round(max(0, stop - hi), 4),
            )
        )
    return out


def classify(key, items):
    same = [v for v in items if v["chapter"] == key[0]]
    if any(v["full"] for v in same):
        return "same"
    if any(v["full"] for v in items):
        return "wrong"
    if same:
        return "broken"
    return "other_fragment" if items else "absent"


def review(plan, ids, expected, examples):
    entries = {name.rsplit("-", 1)[0]: [] for name in examples}
    clips = iter(ids)
    for chapter, info in zip("ABC", plan["chapters"], strict=True):
        for start, stop in info["cuts"]:
            which = next(clips)
            for piece in fragments(start, stop, examples):
                entries[piece["item"]].append(dict(index=which, chapter=chapter, **piece))
    if next(clips, None) is not None or len(entries) != 24:
        raise ValueError("Wrong number of clips or items")
    membership = {key: classify(key, items) for key, items in entries.items()}
    counts = Counter(membership.values())
    if sorted(k for k, v in membership.items() if v == "same") != sorted(expected):
        raise ValueError("Locked local credit was changed")
    closest = {}
    for k, items in entries.items():
        if membership[k] == "broken":
            candidates = [r for r in items if r["chapter"] == k[0]]
            closest[k] = min(
                candidates, key=lambda r: (r["count"] - r["kept"], r["head"] + r["tail"], r["key"])
            )
    return dict(groups=membership, counts=[counts[k] for k in CASES], observations=entries, closest=closest)


def main():
    from . import story_chapters_view as ui
    from . import story_roles_plan as roles

    scopes = {}
    examples = witnesses()
    keys = {k: (mod, tag) for k, (mod, tag, _, _) in ui.modes().items()}
    keys.update(
        {
            k: (roles, k)
            for k in (
                "auto_both",
                "small",
                "average_correct",
                "average_swap",
                "average_mean",
                "average_maximum",
            )
        }
    )
    systems = {}
    for k, (module, tag) in keys.items():
        if module not in scopes:
            scopes[module] = ui.verify_archive(module)
        tables, reports, media, verified = scopes[module]
        row = tables[tag]
        stats = reports[tag]
        ui.verify_key(row, k, row["plan"], stats, media[tag], verified)
        data = review(row["plan"], stats["indices"], stats["chapter"]["parts"], examples)
        print(
            k, data["counts"], [(i, r["index"], r["count"] - r["kept"]) for i, r in data["closest"].items()]
        )
        systems[k] = dict(proof=digest(row), sha256=media[tag]["sha256"], **data)
    save(
        OUTPUT,
        dict(
            official=False,
            scope="P05-0001 development",
            reference=digest(examples),
            categories=list(CASES),
            systems=systems,
        ),
    )


if __name__ == "__main__":
    main()
