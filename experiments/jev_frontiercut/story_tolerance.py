"""Revisit a fixed interview edit's exact-duration preference without touching the original solver."""

import math
from itertools import product
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import interview_grid as grid
from . import story_slots as slots

ctx = grid.ctx
job = grid.source
dp = job.base.dp
ROOT = ctx.ROOT.parent / "story_tolerance"
PROTOCOL = Path(__file__).with_name("story_tolerance_1221.md")
FAMILIES = ("auto", "manual")
MODES = ("exact", "relaxed")
MASKS = tuple("".join(bits) for bits in product("01", repeat=3))
EXPORTED = ("000", "111")
WIDTH = 40


def band(intervals, utility, target, tolerance=WIDTH, gap=0.30):
    """Maximize utility across all admissible durations, breaking ties by proximity, then shorter.

    Encode duration bins as zero-utility terminal DP states. No terminal is a source
    cut or a candidate for any editing position. Only return indices of real excerpts.
    """
    if (
        not intervals
        or not utility
        or type(target) is not int
        or type(tolerance) is not int
        or not 0 <= tolerance < target
    ):
        raise ValueError("Invalid time band")
    if any(len(line) != len(intervals) for line in utility) or not math.isfinite(gap) or gap < 0:
        raise ValueError("Invalid candidate matrix")
    if not tolerance:
        return dp.select(intervals, utility, target, min_gap=gap)
    terminal = math.ceil(max(b for _, b in intervals) + gap) + 1
    total = target + tolerance + 1
    durations = sorted(range(target - tolerance, target + tolerance + 1), key=lambda n: (abs(n - target), n))
    endings = [[terminal, terminal + (total - n) / 100] for n in durations]
    n = len(intervals)
    weights = [list(line) + [-math.inf] * len(endings) for line in utility]
    weights.append([-math.inf] * n + [0.0] * len(endings))
    trace = dp.select(list(intervals) + endings, weights, total, min_gap=gap)
    ids = trace["path"][:-1]
    bin_id = trace["path"][-1] - n
    ticks = sum(dp.ticks(*intervals[k]) for k in ids)
    if not 0 <= bin_id < len(durations) or ticks != durations[bin_id] or len(ids) != len(utility):
        raise ValueError("Unexpected terminal state")
    if not math.isclose(
        trace["objective"], math.fsum(utility[i][j] for i, j in enumerate(ids)), abs_tol=1e-9
    ):
        raise ValueError("Unaccounted score")
    return dict(path=ids, ticks=ticks, objective=trace["objective"])


def hybrid(lines, family, mask):
    if mask not in MASKS or family not in FAMILIES:
        raise ValueError("Unregistered order")
    return [
        lines[family + ("_reverse" if bit == "1" else "")][j * 2 + position]
        for j, bit in enumerate(mask)
        for position in range(2)
    ]


def choose(n, rows, scores):
    matrix = slots.matrix(scores, rows, 2, 53)
    spans = [[r["start"], r["end"]] for r in rows]
    budget = 100 * (n - job.CARDS)
    trace = band(spans, matrix, budget)
    ids = trace["path"]
    cuts = [spans[j] for j in ids]
    chapters = []
    for j, name in enumerate(job.TOPICS):
        x = slice(j * 2, j * 2 + 2)
        pair = [[rows[i]["first"], rows[i]["last"]] for i in ids[x]]
        chapters.append(dict(id=name, title=job.base.p05_edit.TOPICS[name][0], cuts=cuts[x], rows=pair))
    sec = round(math.fsum(b - a for a, b in cuts) + job.CARDS, 5)
    if abs(sec - n) > WIDTH / 100 + 1e-8 or not math.isclose(
        sec, job.CARDS + trace["ticks"] / 100, abs_tol=1e-6
    ):
        raise ValueError("Unaccounted duration")
    plan = dict(chapters=chapters, cuts=cuts, seconds=sec, card_seconds=job.base.p05_edit.CARD_SECONDS)
    return dict(plan=plan, trace=trace)


def stamp():
    return dict(
        program=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        source=file_digest(grid.task.ROOT / "lock.json"),
        util=file_digest(slots.__file__),
        grid=file_digest(grid.__file__),
        planner=file_digest(job.__file__),
        solver=file_digest(dp.__file__),
    )


def freeze():
    ctx.check_resource()
    old, rows = grid.inputs()
    timelines = {}
    for n in job.BUDGETS:
        task = {}
        for family in FAMILIES:
            for mask in MASKS:
                ctx.check_resource()
                raw = hybrid(old["scores"], family, mask)
                cuts, trace = job.choose(n, rows, raw)
                exact = dict(plan=cuts, trace=trace)
                key = family + "_" + mask + "_"
                if mask in EXPORTED:
                    historic = family + ("_reverse" if mask == "111" else "")
                    if exact != old["timelines"][str(n)][historic]:
                        raise ValueError("Prior control not reproducible")
                task[key + "exact"] = exact
                flexible = choose(n, rows, raw)
                if flexible["trace"]["objective"] + 1e-9 < trace["objective"]:
                    raise ValueError("Better exact solution exists")
                task[key + "relaxed"] = flexible
            print(n, family, len(task), "frozen for joint seal", flush=True)
        timelines[str(n)] = task
    final = dict(timelines=timelines, old=digest(old), source=digest(rows), proof=stamp())
    save(ROOT / "plans.json", final)
    save(ROOT / "lock.json", dict(plans=digest(final)))
    print("locked", sum(map(len, timelines.values())), flush=True)


def frozen():
    ctx.check_resource()
    old, rows = grid.inputs()
    data = read(ROOT / "plans.json")
    if (
        data["proof"] != stamp()
        or data["old"] != digest(old)
        or data["source"] != digest(rows)
        or read(ROOT / "lock.json") != {"plans": digest(data)}
    ):
        raise ValueError("Changed score source, protocol or plans")
    return data


if __name__ == "__main__":
    freeze()
