"""Select one playable timeline per rule from a frozen menu. No reference text is loaded."""

from statistics import fmean

from sv_jev_direct.measure import trace_summary
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_preview as job

ROOT = job.ROOT
ARMS = {
    "joint": ("joint", 0),
    "single": ("single", 0),
    "general": ("joint", None),
    "shift1": ("joint", 1),
    "shift2": ("joint", 2),
}
ORDERS = (*job.ORDERS, "both")
BASE = ("auto_both", "small")


def evidence(ids, mode):
    if len(ids) != 2 or ids[0] >= ids[1] or mode not in job.MODES:
        raise ValueError("Invalid pair")
    return [job.version_key(ids)] if mode == "joint" else [str(i) for i in ids]


def score_pair(ids, runs, mode, order):
    if order not in ORDERS:
        raise ValueError("Unknown order")
    orders = job.ORDERS if order == "both" else (order,)
    rows = [runs[mode + "_" + o]["table"][k] for k in evidence(ids, mode) for o in orders]
    return {q: fmean(v[q]["yes"] for v in rows) for q in (*job.TOPICS, "general")}


def chapters(ids, runs, mode, order, offset):
    if len(ids) != 6 or sorted(set(ids)) != ids or offset not in (0, 1, 2, None):
        raise ValueError("Different menu")
    group = []
    for j in range(3):
        key = "general" if offset is None else job.TOPICS[(j + offset) % 3]
        group.append(score_pair(ids[2 * j : 2 * j + 2], runs, mode, order)[key])
    return group


def best(rows):
    if not rows:
        raise ValueError("Empty menu")
    return min(rows, key=lambda k: (-rows[k]["mean"], rows[k]["ids"]))


def freeze():
    job.ctx.check_resource()
    meta, raw = job.locked()
    runs = raw["runs"]
    timelines = {}
    for t, menu in meta["menus"].items():
        job.ctx.check_resource()
        candidates = {}
        costs = {}
        for mode, keys in job.units({t: menu}).items():
            costs[mode] = trace_summary(
                [runs[mode + "_" + o]["stamps"][job.version_key(i)] for i in keys for o in job.ORDERS]
            )
        for rule, (mode, offset) in ARMS.items():
            for order in ORDERS:
                tab = {}
                for name, row in menu.items():
                    lines = chapters(row["ids"], runs, mode, order, offset)
                    tab[name] = dict(ids=row["ids"], lines=lines, mean=fmean(lines))
                candidates[rule + "_" + order] = dict(menu=tab, selected=best(tab))
        picked = {k: c["selected"] for k, c in candidates.items()}
        for key in BASE:
            (picked[key],) = [k for k, r in menu.items() if key in r["labels"]]
        timelines[t] = dict(choices=picked, scores=candidates, costs=costs)
        print(t, len(menu), "choices", len(set(picked.values())), flush=True)
    record = dict(
        source=digest(meta), answers=digest(raw), program=file_digest(__file__), timelines=timelines
    )
    save(ROOT / "plans.json", record)
    save(ROOT / "lock.json", dict(plans=digest(record)))


def frozen():
    meta, answers = job.locked()
    record = read(ROOT / "plans.json")
    if (
        record["source"] != digest(meta)
        or record["answers"] != digest(answers)
        or record["program"] != file_digest(__file__)
        or read(ROOT / "lock.json") != dict(plans=digest(record))
    ):
        raise ValueError("Changed timeline or scoring")
    return meta, answers, record


if __name__ == "__main__":
    freeze()
