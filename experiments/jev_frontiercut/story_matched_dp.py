"""Exact duration and continuity constrained selection using only proposed source cuts."""

import math
from decimal import ROUND_HALF_UP, Decimal

import numpy as np


def ticks(start, end):
    if not 0 <= start < end < math.inf:
        raise ValueError("Invalid interval")
    width = (Decimal(str(end)) - Decimal(str(start))) * 100
    result = int(width.to_integral_value(rounding=ROUND_HALF_UP))
    if not result:
        raise ValueError("Sub-centisecond candidate")
    return result


def select(intervals, utility, target, *, blocks=None, min_gap=0.0, tolerance=0):
    """Optimize total utility, first minimizing absolute duration error.

    State is (last option, contiguous run count, total duration). Sweep predecessors
    by end time. For the film a touching predecessor keeps the run count, while
    every separated predecessor opens another run. For the interview adjacent
    spans closer than the minimum gap are excluded. -inf masks unavailable slots.
    """
    a = np.asarray(utility, dtype=np.float64)
    grouped = blocks is not None
    if (
        a.ndim != 2
        or len(intervals) != a.shape[1]
        or not len(intervals)
        or not a.shape[0]
        or len(intervals) >= 32767
        or np.isnan(a).any()
        or np.isposinf(a).any()
        or type(target) is not int
        or target <= 0
        or type(tolerance) is not int
        or tolerance < 0
        or not math.isfinite(min_gap)
        or min_gap < 0
        or (grouped and (type(blocks) is not int or not 1 <= blocks <= len(a) or min_gap != 0))
    ):
        raise ValueError("Invalid selection inputs")
    nsteps, n = a.shape
    limit = target + tolerance
    durations = [ticks(x, y) for x, y in intervals]
    by_start = sorted(range(n), key=lambda i: (intervals[i][0], i))
    by_end = sorted(range(n), key=lambda i: (intervals[i][1], i))
    touching = {}
    if grouped:
        for i, (_, end) in enumerate(intervals):
            touching.setdefault(end, []).append(i)
    last = None
    old_low = 1
    history = []
    for step in range(nsteps):
        low = max(1, blocks - (nsteps - step - 1)) if grouped else 1
        high = min(blocks, step + 1) if grouped else 1
        shape = n, high - low + 1, limit + 1
        current = np.full(shape, -np.inf)
        pred = np.full(shape, -32768, dtype=np.int16)
        if step == 0:
            for j, width in enumerate(durations):
                if width <= limit:
                    current[j, 0, width] = a[0, j]
        else:
            best = np.full(last.shape[1:], -np.inf)
            who = np.full(best.shape, -32768, dtype=np.int16)
            cursor = 0
            for j in by_start:
                if a[step, j] == -np.inf or durations[j] > limit:
                    continue
                start = intervals[j][0]
                while cursor < n:
                    i = by_end[cursor]
                    stop = intervals[i][1]
                    if stop >= start if grouped else start - stop < min_gap - 1e-9:
                        break
                    better = last[i] > best
                    np.copyto(who, i, where=better, casting="unsafe")
                    np.maximum(best, last[i], out=best)
                    cursor += 1
                w = durations[j]
                for g in range(low, high + 1):
                    dest = current[j, g - low, w:]
                    parent = pred[j, g - low, w:]
                    k = g - old_low - int(grouped)
                    if 0 <= k < len(best):
                        dest[:] = best[k, :-w]
                        parent[:] = who[k, :-w]
                    if grouped and 0 <= g - old_low < len(best):
                        for i in touching.get(start, ()):
                            score = last[i, g - old_low, :-w]
                            better = score > dest
                            np.copyto(parent, -1 - i, where=better, casting="unsafe")
                            np.maximum(dest, score, out=dest)
                    dest += a[step, j]
        history.append((low, pred))
        last = current
        old_low = low
    g = blocks if grouped else 1
    result = None
    for t in sorted(range(max(1, target - tolerance), limit + 1), key=lambda q: (abs(q - target), q)):
        vals = last[:, g - old_low, t]
        j = int(np.argmax(vals))
        if not np.isfinite(vals[j]):
            continue
        result = (t, float(vals[j]))
        break
    if result is None:
        raise ValueError("No matching duration and number of clips")
    path = []
    for step in range(nsteps - 1, -1, -1):
        path.append(j)
        lbound, pointer = history[step]
        prev = int(pointer[j, g - lbound, t])
        t -= durations[j]
        if step:
            if prev == -32768:
                raise RuntimeError("Broken predecessor")
            if grouped and prev >= 0:
                g -= 1
            j = prev if prev >= 0 else -1 - prev
    path.reverse()
    spans = [intervals[j] for j in path]
    if (
        t != 0
        or g != 1
        or len(set(path)) != nsteps
        or any(right[0] - left[1] < min_gap - 1e-9 for left, right in zip(spans[:-1], spans[1:], strict=True))
        or grouped
        and 1 + sum(left[1] != right[0] for left, right in zip(spans[:-1], spans[1:], strict=True)) != blocks
        or not math.isclose(math.fsum(a[i, j] for i, j in enumerate(path)), result[1], abs_tol=1e-8)
    ):
        raise RuntimeError("Bad replay")
    return dict(path=path, ticks=result[0], objective=result[1])
