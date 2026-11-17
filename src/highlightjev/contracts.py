"""CPU-only time, probability and export contracts; no model imports."""

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from pathlib import Path

DIMENSIONS = ("outcome", "information", "affect", "kinetic", "sensory")
UPSTREAM_COMMIT = "7f8b38aa7df67721303cdc61f06d8435f3c7db89"
MODEL_REVISION = "b614f1a6248ba1f169cd3bec9e4392758b566e5d"


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    allow_nan=False, separators=(",", ":")).encode()).hexdigest()


def file_digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def loading_receipt(loading):
    """Transformers 5 returns sets for strict-load diagnostics; preserve them as lists."""
    if any(loading.values()):
        raise ValueError(f"Checkpoint did not load strictly: {loading}")
    return {k: sorted(v) if isinstance(v, set) else v for k, v in loading.items()}


@dataclass(frozen=True)
class Interval:
    id: str
    start: float
    end: float
    parents: tuple[str, ...] = ()

    def __post_init__(self):
        if not self.id or not (math.isfinite(self.start) and math.isfinite(self.end)
                               and 0 <= self.start < self.end):
            raise ValueError("Invalid interval")

    @property
    def duration(self):
        return self.end - self.start


def windows(duration, step):
    if not all(math.isfinite(x) and x > 0 for x in (duration, step)):
        raise ValueError("Duration and step must be positive and finite")
    return [Interval(f"w{i:05d}", i * step, min((i + 1) * step, duration))
            for i in range(math.ceil(duration / step))]


def probabilities(values, count):
    result = tuple(float(x) for x in values)
    if len(result) != count or any(not math.isfinite(x) or x < 0 or x > 1 for x in result):
        raise ValueError("Invalid option probabilities")
    if not math.isclose(sum(result), 1.0, abs_tol=1e-5):
        raise ValueError("Option probabilities must sum to one; do not repair model outputs")
    return result


def unique_winner(values):
    p = probabilities(values, len(values))
    winners = [i for i, x in enumerate(p) if x == max(p)]
    return winners[0] if len(winners) == 1 else None


def grade(values):
    p = probabilities(values, 7)
    # U wins ties. A conditional expectation must not conceal an unknown answer.
    unknown = p[6] >= max(p[:6])
    known = sum(p[:6])
    return {"probabilities": list(p), "p_unknown": p[6], "unknown": unknown,
            "score": None if unknown else sum(i * p[i] for i in range(6)) / known}


@dataclass
class ScoredInterval:
    interval: Interval
    dimensions: dict = field(default_factory=dict)
    status: str = "complete"

    @property
    def score(self):
        valid = [d["score"] for d in self.dimensions.values() if d["score"] is not None]
        return max(valid) if valid and self.status == "complete" else None

    @property
    def dominant(self):
        if self.score is None:
            return None
        return next(k for k in DIMENSIONS if self.dimensions[k]["score"] == self.score)

    def as_dict(self):
        return asdict(self) | {"score": self.score, "dominant": self.dominant}


def ranked(items):
    return sorted(items, key=lambda x: (x.score is None, -(x.score or 0), x.interval.start, x.interval.id))


def dense_export(items, duration, step=2.0):
    """Overlap-weighted L1 export, full denominator. Nulls use a declared sentinel."""
    ordered = sorted(items, key=lambda x: x.interval.start)
    cursor = 0.0
    for item in ordered:
        if not math.isclose(item.interval.start, cursor, abs_tol=1e-8):
            raise ValueError("Dense L1 export requires complete nonoverlapping coverage")
        cursor = item.interval.end
    if not math.isclose(cursor, duration, abs_tol=1e-8):
        raise ValueError("Dense L1 export must cover the full media duration")
    result = []
    for cell in windows(duration, step):
        value = 0.0
        unknown_seconds = 0.0
        failed_seconds = 0.0
        for item in ordered:
            overlap = max(0.0, min(cell.end, item.interval.end) - max(cell.start, item.interval.start))
            if not overlap:
                continue
            score = item.score
            value += overlap * (score if score is not None else -1.0)
            if score is None:
                unknown_seconds += overlap
            if item.status != "complete":
                failed_seconds += overlap
        result.append({"start": cell.start, "end": cell.end, "score": value / cell.duration,
                       "unknown_fraction": unknown_seconds / cell.duration,
                       "failure_fraction": failed_seconds / cell.duration})
    return result


def budget_select(order, budget, children=None):
    """No clipping, no duplicate coverage, unknowns excluded but retained upstream."""
    if not math.isfinite(budget) or budget < 0:
        raise ValueError("Budget must be finite and nonnegative")
    children = children or {}
    selected, used = [], 0.0

    def add(item):
        nonlocal used
        t = item.interval
        if item.score is None or used + t.duration > budget + 1e-8:
            return False
        if any(t.start < x.interval.end and x.interval.start < t.end for x in selected):
            return False
        selected.append(item)
        used += t.duration
        return True

    for item in order:
        if add(item):
            continue
        if item.interval.duration > budget - used + 1e-8:
            for child in ranked([children[p] for p in item.interval.parents if p in children]):
                add(child)
    return {"budget_seconds": budget, "used_seconds": used,
            "intervals": [x.as_dict() for x in sorted(selected, key=lambda x: x.interval.start)]}
