"""All legal closing choices for one ordered, disjoint candidate sequence."""

import math

import numpy as np

from .story_matched_dp import ticks


def frontiers(intervals, utility, targets, blocks):
    """Return a best path for each (exact total duration, index of final candidate).

    A gap opens a new run, consecutive touching shots share one. Keep an argmax
    over earlier non-touching candidates, and compare the single touching option
    independently. A negative parent encodes a touching predecessor.
    """
    a = np.asarray(utility, dtype=np.float64)
    if (
        a.ndim != 2
        or a.shape[1] != len(intervals)
        or not 1 <= len(intervals) < 32767
        or any(b > x for (_, b), (x, _) in zip(intervals, intervals[1:]))
        or np.isnan(a).any()
        or np.isposinf(a).any()
        or type(blocks) is not int
        or not 1 <= blocks <= len(a)
        or not targets
        or len(targets) != len(set(targets))
        or any(type(t) is not int or t <= 0 for t in targets)
    ):
        raise ValueError("Invalid ending problem")
    ds = [ticks(start, end) for start, end in intervals]
    limit = max(targets)
    history = []
    impossible = -32768
    previous = None
    prev_lower = 0
    for step, row in enumerate(a):
        lower = max(1, blocks - (len(a) - 1 - step))
        upper = min(step + 1, blocks)
        shape = len(intervals), upper - lower + 1, limit + 1
        layer = np.full(shape, -np.inf)
        pointer = np.full(shape, impossible, dtype=np.int16)
        if previous is None:
            for j, d in enumerate(ds):
                if d <= limit:
                    layer[j, 0, d] = row[j]
        else:
            best = np.full(previous.shape[1:], -np.inf)
            source = np.full(previous.shape[1:], impossible, dtype=np.int16)
            cursor = 0
            for j, (start, _) in enumerate(intervals):
                while cursor < j and intervals[cursor][1] < start:
                    better = previous[cursor] > best
                    source[better] = cursor
                    np.maximum(best, previous[cursor], out=best)
                    cursor += 1
                if not np.isfinite(row[j]) or ds[j] > limit:
                    continue
                d = ds[j]
                for g in range(lower, upper + 1):
                    k = g - prev_lower
                    scores = layer[j, g - lower, d:]
                    parents = pointer[j, g - lower, d:]
                    if 0 < k <= len(best):
                        scores[:] = best[k - 1, :-d]
                        parents[:] = source[k - 1, :-d]
                    if cursor < j and 0 <= k < len(best):
                        if cursor != j - 1 or intervals[cursor][1] != start:
                            raise ValueError("Expected consecutive touching candidates")
                        v = previous[cursor, k, :-d]
                        parents[v > scores] = -cursor - 1
                        np.maximum(v, scores, out=scores)
                    scores += row[j]
        history.append((lower, pointer))
        previous = layer
        prev_lower = lower

    frontier = {}
    for t in targets:
        choices = {}
        for z in np.flatnonzero(previous[:, 0, t] != -np.inf):
            last = int(z)
            value = float(previous[last, 0, t])
            j, g, remaining = last, blocks, t
            path = []
            for idx in range(len(a) - 1, -1, -1):
                path.append(j)
                low, pred = history[idx]
                parent = int(pred[j, g - low, remaining])
                remaining -= ds[j]
                if idx:
                    if parent == impossible:
                        raise RuntimeError("Invalid parent")
                    if parent >= 0:
                        g -= 1
                    j = parent if parent >= 0 else -1 - parent
            path.reverse()
            runs = 1 + sum(intervals[one][1] != intervals[two][0] for one, two in zip(path, path[1:]))
            check = math.fsum(a[i, j] for i, j in enumerate(path))
            if (
                remaining != 0
                or g != 1
                or path != sorted(set(path))
                or runs != blocks
                or not math.isclose(check, value, rel_tol=1e-11, abs_tol=1e-11)
            ):
                raise RuntimeError("Inconsistent ending traceback")
            choices[last] = dict(path=path, objective=value, ticks=t)
        frontier[t] = choices
    return frontier


def decide(frontier, raw, temporal):
    if not frontier or len(temporal) != len(raw):
        raise ValueError("No feasible ending or mismatched scores")
    if any(not math.isfinite(raw[i]) or not math.isfinite(temporal[i]) for i in frontier):
        raise ValueError("Non-finite ending scores")
    total = lambda i: frontier[i]["objective"]
    return dict(
        joint=max(frontier, key=lambda i: (total(i), -i)),
        unpenalized=max(frontier, key=lambda i: (total(i) + temporal[i], -i)),
        jev=max(frontier, key=lambda i: (raw[i], total(i), -i)),
        latest=max(frontier),
    )
