"""Allocate fixed cut durations across P01 plays using only frozen boundary posteriors."""

import argparse
import math
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_keep, pilot, recheck_p01
from . import p01_shift as loc
from .local_p01_arms import check_time

ROOT = loc.ROOT.parent / "edge_budget"
PROTOCOL = Path(__file__).with_name("p01_budget_1221.md")
LENGTHS = dict(manual_base=113.5, manual_dense=167, auto_context=91)
STEP = 1.5


def choices(row, limit):
    if row["shift"] != 0 or limit not in (1, 2):
        raise ValueError("Use only original requests and one or two possible blocks per end")
    blocks = [loc.locate(row["probabilities"][side]) for side in loc.PROMPT]
    flags = loc.actions(*blocks)
    if blocks != row["blocks"] or flags != row["instruction"]:
        raise ValueError("Decision trace differs")
    if "unclear" in flags:
        return []
    out = []
    for side, label in enumerate(loc.PROMPT):
        p = row["probabilities"][label]
        order = loc.BLOCKS if side == 0 else loc.BLOCKS[::-1]
        for count in range(1, limit + 1):
            safe = math.fsum(p[c] for c in order[count:])
            out.append(dict(edge=side, depth=count, safe=safe))
    return out


def allocate(rows, limit):
    required = sum(r["instruction"].count("trim") for r in rows)
    pool = [dict(index=i, **x) for i, r in enumerate(rows) for x in choices(r, limit)]
    pool.sort(key=lambda r: (-r["safe"], r["depth"], r["index"], r["edge"]))
    if len(pool) < required:
        raise ValueError("Infeasible budget")
    removed = [[0, 0] for _ in rows]
    for r in pool[:required]:
        side = removed[r["index"]]
        edge = r["edge"]
        if side[edge] + 1 != r["depth"]:
            raise ValueError("Interior removed before exterior")
        side[edge] += 1
    return dict(removed=removed, ranking=pool, required=required)


def trim(cuts, removed):
    spans = []
    for (a, b), sides in zip(cuts, removed, strict=True):
        if len(sides) != 2 or any(type(n) is not int or n not in range(3) for n in sides):
            raise ValueError("Invalid number of removed blocks")
        left = a + sides[0] * STEP
        right = b - sides[1] * STEP
        if (
            not 0 <= a <= left <= a + 3 <= b - 3 <= right <= b
            or right - left < 3.5
            or (spans and left < spans[-1][1])
        ):
            raise ValueError("Outside permitted trim or order")
        spans.append([left, right])
    return spans


def previous():
    known = {}
    for family in ("p01", "move", "cycle", "aligned", "keep", "adaptive", "cut", "negative", "veto", "lead"):
        for label, row in read(ROOT.parent / family / "plans.json")["plans"].items():
            known.setdefault(digest(row["cuts"]), [family, label])
    return known


def build():
    check_time()
    raw = loc.load()
    prior = read(loc.ROOT / "plans.json")
    if prior["source"] != digest(raw) or prior["protocol"] != file_digest(loc.PROTOCOL):
        raise ValueError("Original candidates changed")
    keys = read(p01_keep.ROOT / "inputs.json")["slots"]
    initial = read(recheck_p01.DEST / "plans.json")["plans"]
    if keys.keys() != LENGTHS.keys():
        raise ValueError("Changed cohorts")
    plans, aliases, details = {}, {}, {}
    known = previous()
    for tag, target in LENGTHS.items():
        source = initial[tag]
        older = prior["plans"][tag + "_jev"]
        rows = [loc.zero(raw["locate"][key]) for key in keys[tag]]
        original = [[int(x == "trim") for x in row["instruction"]] for row in rows]
        if (
            [r["span"] for r in rows] != source["cuts"]
            or trim(source["cuts"], original) != older["cuts"]
            or older["seconds"] != target
            or older["kept"] != source["kept"]
        ):
            raise ValueError("Not the exact historical cut")
        group = dict(old=original, keys=[x["key"] for x in rows], versions={})
        for name, limit in [("one", 1), ("two", 2)]:
            spec = allocate(rows, limit)
            group["versions"][name] = spec
            trims = spec["removed"]
            half = len(trims) // 2
            for suffix, settings in [("", trims), ("_shift", trims[half:] + trims[:half])]:
                label = tag + "_" + name + suffix
                spans = trim(source["cuts"], settings)
                total = math.fsum(b - a for a, b in spans)
                if total != target:
                    raise ValueError("Duration differs")
                sig = digest(spans)
                group.setdefault("signatures", {})[label] = sig
                if sig in known:
                    aliases[label] = known[sig]
                else:
                    plans[label] = dict(kept=source["kept"], cuts=spans, seconds=total)
                    known[sig] = [ROOT.name, label]
        details[tag] = group
    if len(plans) + len(aliases) != 12:
        raise ValueError("Missing assignment")
    output = dict(
        source=digest(prior),
        implementation=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        plans=plans,
        aliases=aliases,
        details=details,
    )
    save(ROOT / "plans.json", output)
    print("new", len(plans), "reused", len(aliases), aliases, flush=True)
    return output


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("plan", "export"))
    args = cli.parse_args()
    data = build()
    if args.mode == "export" and data["plans"]:
        recheck_p01.export(pilot.inputs("P01")[0], data["plans"], ROOT, workers=2)
