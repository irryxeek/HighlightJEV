"""Read-only counterfactual analysis of the old P08 selector. Never exports a diagnostic edit."""

import math
from functools import lru_cache
from itertools import combinations
from pathlib import Path

from sv_jev_direct.run import Cache
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p08_edit as edit
from . import story_choice as choice
from . import story_evidence
from .local_p01_arms import check_time

ROOT = choice.DEST.parent / "story_headroom"
PROTOCOL = Path(__file__).with_name("story_headroom_1220.md")
TERMS = ("role", "playable", "story", "clock", "neighbor")


def seconds(row):
    return row["end"] - row["start"]


def eligible(row):
    p = row["scores"]["story"]
    return not (edit._evidence(row, "story") < 0 and p["no"] >= p["unclear"])


def allowed(j, n, row, total):
    position = (row["start"] + row["end"]) / (2 * total)
    return not ((j == 0 and position > 0.30) or (j == n - 1 and position < 0.75))


def terms(row, j, role, n, total, touch):
    position = (row["start"] + row["end"]) / (2 * total)
    return dict(
        role=edit._evidence(row, role),
        playable=0.45 * edit._evidence(row, "playable"),
        story=0.25 * edit._evidence(row, "story"),
        clock=-abs(position - j / (n - 1)),
        neighbor=0.24 * int(touch),
    )


def solve(rows, required, arc=edit._ARC, cap=299, min_seconds=181):
    """Exact objective at the locked 11 slots. Pruning by ceiling cost is safe only under the duration proof."""
    n = len(arc)
    required = frozenset(required)
    if not required.issubset(range(len(rows))):
        raise ValueError("Unknown forced index")
    if len(required) > n or len(rows) < n:
        return ()
    if sum(sorted(map(seconds, rows))[:n]) < min_seconds:
        raise ValueError("Cannot certify lower bound after compressing duration")
    if any(not eligible(rows[i]) for i in required):
        return ()
    if sum(math.ceil(seconds(rows[i])) for i in required) > cap:
        return ()
    best = [{} for _ in range(n + 1)]
    best[0][0] = (0.0, ())
    prev = [{} for _ in best]
    total = rows[-1]["end"]
    for i, row in enumerate(rows):
        nxt = [{} for _ in best]
        if not eligible(row):
            prev = nxt
            continue
        length = math.ceil(seconds(row))
        contiguous = i > 0 and row["start"] == rows[i - 1]["end"]
        for j, roles in enumerate(arc):
            if not best[j] or not allowed(j, n, row, total):
                continue
            role = max(roles, key=lambda x: edit._evidence(row, x))
            value = terms(row, j, role, n, total, False)
            local = value["role"] + (value["playable"] + value["story"]) + value["clock"]
            for cost, (score, path) in best[j].items():
                if cost + length > cap:
                    continue
                if contiguous and cost in prev[j]:
                    old, adjacent = prev[j][cost]
                    if old + 0.24 > score:
                        score, path = old + 0.24, adjacent
                nxt[j + 1][cost + length] = (score + local, path + ((i, role),))
        if i in required:
            # Throw away every prefix which skipped i, including the empty path.
            best = [dict(layer) for layer in nxt]
        else:
            for j, layer in enumerate(nxt):
                for cost, node in layer.items():
                    if cost not in best[j] or node[0] > best[j][cost][0]:
                        best[j][cost] = node
        prev = nxt
    if not best[-1]:
        return ()
    path = max(best[-1].values())[1]
    if not required.issubset(i for i, _ in path) or sum(seconds(rows[i]) for i, _ in path) < min_seconds:
        raise ValueError("Unmet constraint")
    return path


def decompose(rows, path):
    if not path:
        raise ValueError("No path")
    scores = []
    for j, (i, role) in enumerate(path):
        adjacent = bool(j and i == path[j - 1][0] + 1 and rows[i]["start"] == rows[i - 1]["end"])
        scores.append(terms(rows[i], j, role, len(path), rows[-1]["end"], adjacent))
    return {k: sum(v[k] for v in scores) for k in TERMS}


def required_rows(rows, marks):
    if any(a["end"] != b["start"] for a, b in zip(rows[:-1], rows[1:], strict=True)):
        raise ValueError("Not a contiguous partition")
    out = {}
    for name, (start, end) in marks.items():
        if not rows[0]["start"] <= start < end <= rows[-1]["end"]:
            raise ValueError("Invalid diagnostic time")
        out[name] = frozenset(i for i, r in enumerate(rows) if r["start"] < end and start < r["end"])
    return out


def analyze(rows, existing, marks):
    needs = required_rows(rows, marks)
    denied = {i for i, r in enumerate(rows) if not eligible(r)}
    all_indices = frozenset(range(len(rows)))
    n = len(edit._ARC)
    original = tuple((x["index"], x["role"]) for x in existing["beats"])
    if len(original) != n or solve(rows, ()) != original or edit.pick(rows) != existing:
        raise ValueError("Cannot replay original selection exactly")
    chosen = {i for i, _ in original}
    base = decompose(rows, original)
    prior = frozenset(t for t, ix in needs.items() if ix <= chosen)

    def union(labels):
        return frozenset().union(*(needs[k] for k in labels))

    @lru_cache(maxsize=128)
    def force(indices):
        check_time()
        return solve(rows, indices)

    details = {}
    for k, ix in needs.items():
        path = force(ix)
        entry = dict(
            indices=sorted(ix),
            complete=k in prior,
            missing=sorted(ix - chosen),
            rejected=sorted(ix & denied),
            feasible=bool(path),
        )
        if path:
            alt = decompose(rows, path)
            gap = {t: base[t] - alt[t] for t in TERMS}
            if sum(gap.values()) < -1e-8:
                raise ValueError("Constrained value exceeded the full objective")
            used = {i for i, _ in path}
            entry.update(
                loss=sum(gap.values()),
                changes=gap,
                replace=sorted(chosen - used),
                other_lost=sorted(t for t in prior if not needs[t] <= used),
                other_gained=sorted(t for t, j in needs.items() if j <= used and t not in prior and t != k),
            )
        details[k] = entry

    def upper(scope, preserve=False):
        checked = 0
        for size in range(len(marks), -1, -1):
            for keys in combinations(marks, size):
                if preserve and not prior.issubset(keys):
                    continue
                ix = union(keys)
                checked += 1
                if sum(seconds(rows[i]) for i in ix) > 300:
                    continue
                if scope == "time":
                    return dict(count=size, tried=checked)
                if len(ix) > n:
                    continue
                filler = sorted(math.ceil(seconds(rows[i])) for i in all_indices - ix)[: n - len(ix)]
                cost = sum(math.ceil(seconds(rows[i])) for i in ix) + sum(filler)
                if cost > 299:
                    continue
                if scope == "slots":
                    return dict(count=size, tried=checked)
                path = force(ix)
                if path:
                    ids = [i for i, _ in path]
                    if sum(v.issubset(ids) for v in needs.values()) != size:
                        raise ValueError("Inconsistent bound")
                    # Save a checkable witness, never a playable edit or a new selector input.
                    return dict(
                        count=size,
                        tried=checked,
                        required=sorted(ix),
                        indices=ids,
                        seconds=sum(seconds(rows[i]) for i in ids),
                        rounded=sum(math.ceil(seconds(rows[i])) for i in ids),
                    )
        raise ValueError("No feasible witness")

    everything = union(marks)
    return dict(
        selected=sorted(chosen),
        existing=sorted(prior),
        components=base,
        all_seconds=sum(seconds(rows[i]) for i in everything),
        all_slots=len(everything),
        time=upper("time"),
        slots=upper("slots"),
        feasible=upper("full"),
        retaining=upper("full", True),
        details=details,
    )


def datasets():
    code = "P08"
    cache = Cache(False)
    _, source, obs, _ = choice.load(code, cache)
    wd = choice.DEST / code
    prior = read(wd / "plans.json")
    inputs = read(wd / "inputs.json")
    direct = read(wd / "direct.json")
    if (
        prior["inputs"] != digest(inputs)
        or direct["inputs"] != digest(inputs)
        or prior["direct"] != digest(direct["rows"])
        or inputs["observations"] != digest(obs)
        or inputs["raw"] != (source.parent.parent.parent / "instruction.md").read_text().strip()
    ):
        raise ValueError("Original controls do not match")
    data = {k: read(root / code / "scores.json")["rows"] for k, root in choice.ORIGINS.items()}
    for name, order in (
        ("salience", choice.salience(code, obs, cache)),
        ("single", [choice.value(code, t["probabilities"]) for t in direct["rows"]]),
    ):
        candidate, permutations = choice.transplant(code, data["manual"], order)
        if permutations != prior["permutations"][name]:
            raise ValueError("Score substitution mismatch")
        data[name] = candidate
    return data, prior


def run():
    check_time()
    rows, prior = datasets()
    marks = story_evidence.examples("P08")
    table = {}
    for name, items in rows.items():
        result = analyze(items, prior["plans"][name], marks)
        print(
            name,
            len(result["existing"]),
            {k: result[k]["count"] for k in ("time", "slots", "feasible", "retaining")},
            "required",
            result["all_slots"],
            round(result["all_seconds"], 3),
            flush=True,
        )
        for t, detail in result["details"].items():
            if detail["complete"]:
                continue
            print(
                t,
                detail["indices"],
                detail["rejected"],
                round(detail.get("loss", 0), 3),
                {k: round(v, 3) for k, v in detail.get("changes", {}).items()},
                flush=True,
            )
        table[name] = result
    save(
        ROOT / "diagnosis.json",
        dict(
            official=False,
            diagnostic_only=True,
            protocol=file_digest(PROTOCOL),
            old=digest(prior),
            marks=digest(marks),
            results=table,
        ),
    )


if __name__ == "__main__":
    run()
