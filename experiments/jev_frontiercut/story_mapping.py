"""Assign fixed answers to all roles. Seal ordinary, unlabelled decisions before scoring."""

import argparse
import math
from concurrent.futures import ProcessPoolExecutor
from itertools import permutations
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p08_edit, story_cues
from . import story_choice as choice
from .local_p01_arms import check_time

ROOT = choice.DEST.parent / "story_mapping"
PROTOCOL = Path(__file__).with_name("story_mapping_1220.md")
ROLES = dict(
    P05=story_cues.ROLES, P08=tuple(k for k in p08_edit.questions() if k not in {"story", "playable"})
)
MODES = ("answers", "rank")
GROUPS = {"P05": ("manual", "auto_role"), "P08": ("manual", "auto")}
CONDITIONS = {"P05": ("full", "none"), "P08": ("fixed",)}
_DATA = None


def inputs():
    p05 = story_cues.read_sources()
    table = {"P05": {k: p05[k] for k in GROUPS["P05"]}, "P08": {}}
    doc = read(choice.DEST / "P08/plans.json")
    controls = read(choice.DEST / "P08/inputs.json")
    if doc["inputs"] != digest(controls):
        raise ValueError("Changed film cohort")
    for k, folder in choice.ORIGINS.items():
        p = folder / "P08/scores.json"
        x = read(p)
        if file_digest(p) != controls["prior"][k] or p08_edit.pick(x["rows"]) != doc["plans"][k]:
            raise ValueError("Baseline invalid")
        table["P08"][k] = x["rows"]
    return table


def assign(rows, roles, perm, mode, code):
    if sorted(roles) != sorted(perm) or len(roles) != len(set(roles)) or mode not in MODES:
        raise ValueError("Expected a bijection")
    out = [dict(row, scores=dict(row["scores"])) for row in rows]
    for dest, src in zip(roles, perm, strict=True):
        if dest == src:
            continue
        if mode == "answers":
            for i, r in enumerate(rows):
                out[i]["scores"][dest] = r["scores"][src]
            continue

        def value(i, k):
            p = rows[i]["scores"][k]
            return p["yes"] if code == "P05" else p["yes"] - max(p["no"], p["unclear"])

        # Tied source values use the destination's previous order then the input index.
        source = sorted(range(len(rows)), key=lambda i: (-value(i, src), -value(i, dest), i))
        target = sorted(range(len(rows)), key=lambda i: (-value(i, dest), i))
        for i, j in zip(source, target, strict=True):
            out[i]["scores"][dest] = rows[j]["scores"][dest]
    return out


def compact(plan):
    if not plan:
        return None
    if "chapters" in plan:
        return plan
    return dict(cuts=plan["cuts"], duration=plan["duration"])


def trial(cfg, rows):
    code, kind, setting, mode, order = cfg
    mapped = assign(rows, ROLES[code], order, mode, code)
    pick = p08_edit.pick if code == "P08" else story_cues.editor(setting)
    try:
        plan = pick(mapped)
    except ValueError as exc:
        if not str(exc).startswith(("No eligible three-chapter", "No feasible 180-300")):
            raise
        plan = None
    if order == ROLES[code]:
        old = (
            read(choice.DEST / code / "plans.json")["plans"][kind]
            if code == "P08"
            else read(story_cues.ROOT / "all.json")["plans"][setting + "_" + kind]
        )
        if rows != mapped or old != plan:
            raise ValueError("Identity not exact")
    return compact(plan)


def init(data):
    global _DATA
    _DATA = data


def chunk(spec):
    code, kind, setting, mode, orders = spec
    out = []
    for order in orders:
        check_time()
        plan = trial((code, kind, setting, mode, order), _DATA[code][kind])
        out.append(dict(order=list(order), plan=plan))
    return code, kind, setting, mode, out


def specs():
    for code in GROUPS:
        for kind in GROUPS[code]:
            for setting in CONDITIONS[code]:
                for mode in MODES:
                    yield code, kind, setting, mode


def batches():
    for code, kind, setting, mode in specs():
        seq = list(permutations(ROLES[code]))
        width = 12 if code == "P08" else 1
        for start in range(0, len(seq), width):
            yield code, kind, setting, mode, seq[start : start + width]


def run(workers):
    check_time()
    raw = inputs()
    meta = dict(
        protocol=file_digest(PROTOCOL),
        sources=digest(raw),
        roles=ROLES,
        programs=[
            file_digest(p)
            for p in (__file__, p08_edit.__file__, story_cues.original.__file__, story_cues.__file__)
        ],
    )
    save(ROOT / "inputs.json", meta)
    docs = {"_".join(p): [] for p in specs()}
    with ProcessPoolExecutor(max_workers=workers, initializer=init, initargs=(raw,)) as exe:
        for code, kind, setting, mode, outputs in exe.map(chunk, batches()):
            tag = "_".join((code, kind, setting, mode))
            docs[tag].extend(outputs)
            if len(docs[tag]) == math.factorial(len(ROLES[code])):
                print(tag, len(docs[tag]), flush=True)
    for spec in specs():
        if [tuple(x["order"]) for x in docs["_".join(spec)]] != list(permutations(ROLES[spec[0]])):
            raise ValueError("Missing or duplicated permutation")
    save(ROOT / "decisions.json", dict(seal=digest(meta), trials=docs))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workers", type=int, default=4, choices=range(1, 9))
    run(p.parse_args().workers)
