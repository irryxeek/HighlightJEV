"""Label-free ceiling on the number of supported narrative assignments, not an edit policy."""

import math
from collections import Counter
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_attribution
from . import p08_edit as editor
from . import story_blocks as base
from . import story_headroom as limit
from .local_p01_arms import check_time

PROTOCOL = Path(__file__).with_name("story_support_1220.md")
ROOT = base.ROOT.parent / "story_support"


def optimum(rows, arc=editor._ARC, cap=299, minimum=181):
    n = len(arc)
    if not n or len(rows) < n or sum(sorted(limit.seconds(row) for row in rows)[:n]) < minimum:
        raise ValueError("Cannot certify minimum duration")
    # For each prefix of the script and exact charged seconds, keep its maximal count.
    # Backward iteration prevents assigning one row twice. No adjacency term in this objective.
    best = [{} for _ in range(n + 1)]
    best[0][0] = (0, ())
    for i, row in enumerate(rows):
        if not limit.eligible(row):
            continue
        length = math.ceil(limit.seconds(row))
        for j in reversed(range(n)):
            if not best[j] or not limit.allowed(j, n, row, rows[-1]["end"]):
                continue
            chosen = max(arc[j], key=lambda k: editor._evidence(row, k))
            value = int(editor._evidence(row, chosen) > 0)
            for cost, (count, seq) in best[j].items():
                if cost + length > cap:
                    continue
                if count + value > best[j + 1].get(cost + length, (-1, ()))[0]:
                    best[j + 1][cost + length] = (count + value, seq + ((i, chosen),))
    if not best[-1]:
        return None
    cost, (count, seq) = max(best[-1].items(), key=lambda x: (x[1][0], -x[0]))
    if (
        cost != sum(math.ceil(limit.seconds(rows[i])) for i, _ in seq)
        or len(seq) != n
        or len({i for i, k in seq}) != n
        or count != sum(editor._evidence(rows[i], k) > 0 for i, k in seq)
    ):
        raise ValueError("Invalid ceiling witness")
    return dict(confirmed=count, charged=cost, witness=seq)


def audit(record):
    rows = record["response"]["rows"]
    plan = record["plans"]["original"]
    if editor.pick(rows) != plan or len(plan["beats"]) != len(editor._ARC):
        raise ValueError("Unexpected archived plan or fallback")
    seq = [(b["index"], b["role"]) for b in plan["beats"]]
    if tuple(seq) != limit.solve(rows, ()):
        raise ValueError("Stored sequence differs from original objective")
    votes = [p01_attribution.verdict(rows[i]["scores"][k]) for i, k in seq]
    current = votes.count("yes")
    upper = optimum(rows)
    if current != sum(b["supported"] for b in plan["beats"]) or upper is None or current > upper["confirmed"]:
        raise ValueError("Inconsistent support bound")
    roles = {}
    for role in base.MAIN["P08"]:
        positive = [row for row in rows if editor._evidence(row, role) > 0]
        roles[role] = dict(all=len(positive), eligible=sum(limit.eligible(row) for row in positive))
    return dict(
        actual=current,
        verdicts=dict(Counter(votes)),
        ceiling=upper,
        forced=len(seq) - upper["confirmed"],
        avoidable=upper["confirmed"] - current,
        eligible=sum(limit.eligible(row) for row in rows),
        roles=roles,
    )


def path_changes():
    """Price both fixed paths under each answer mixture, including every assigned role."""
    from . import story_channels as ch
    from . import story_packet

    out = {}
    for tag in story_packet.KEYS:
        check_time()
        original, group = tag.split("_")
        rows = [
            read(base.ROOT / "P08" / "joint" / arm / "record.json")["response"]["rows"]
            for arm in (original, tag)
        ]
        pairs = dict(new_only=ch.mixed(*rows, story_packet.SUBSETS[group]), whole=rows[1])
        paths = {key: limit.solve(items, ()) for key, items in pairs.items()}
        if not all(paths.values()):
            raise ValueError("Both paths should be feasible")
        for key, values in pairs.items():
            selected = editor.pick(values)
            if paths[key] != tuple((x["index"], x["role"]) for x in selected["beats"]):
                raise ValueError("Path mismatch")
        excluded = {
            key: [i for path in paths.values() for i, _ in path if not limit.eligible(items[i])]
            for key, items in pairs.items()
        }
        if any(excluded.values()):
            out[tag] = dict(source=digest(rows), paths=paths, excluded=excluded, full_minus_reuse=None)
            continue
        components = {
            key: {name: limit.decompose(items, path) for name, path in paths.items()}
            for key, items in pairs.items()
        }
        diff = {k: sum(v["whole"].values()) - sum(v["new_only"].values()) for k, v in components.items()}
        if diff["new_only"] > 1e-8 or diff["whole"] < -1e-8:
            raise ValueError("Returned path is not optimal")
        out[tag] = dict(source=digest(rows), paths=paths, components=components, full_minus_reuse=diff)
    save(ROOT / "reprice.json", dict(official=False, records=out))


def run():
    out = {}
    for arm in base.ENDS:
        for mode in base.STYLES:
            check_time()
            record = read(base.ROOT / "P08" / mode / arm / "record.json")
            entry = audit(record)
            out[arm + "_" + mode] = dict(source=digest(record), result=entry)
            print(
                arm,
                mode,
                entry["verdicts"],
                entry["ceiling"]["confirmed"],
                [v["eligible"] for v in entry["roles"].values()],
            )
    save(
        ROOT / "diagnosis.json",
        dict(
            official=False, protocol=file_digest(PROTOCOL), selector=file_digest(editor.__file__), results=out
        ),
    )
    path_changes()


if __name__ == "__main__":
    run()
