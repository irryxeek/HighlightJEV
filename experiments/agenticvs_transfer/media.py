"""Only the original video files are inputs to the prediction programs."""

import os
from pathlib import Path

ROOT = Path(os.environ.get("ROOT", os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/agenticvs_transfer_v1"))
TV = Path(os.environ.get("JEV_BENCHMARK_ROOT", os.path.expanduser("~/.local/share/highlightjev/benchmark_data")) + "/TVSum/official_release/ydata-tvsum50-v1_1")


def sources():
    for path in sorted((TV / "video").glob("*.mp4")):
        yield "tv_" + path.stem, path
    for path in sorted((ROOT / "videos").glob("*.webm")):
        yield "sm_" + path.stem, path


def ranges(n, mode):
    """Balanced non-overlapping time spans, at most 128 two-second positions each."""
    import math

    if mode not in ("sv", "short"):
        raise ValueError(mode)
    k = math.ceil(n / 128)
    if mode == "short":
        k = max(4, 2 * math.ceil(k / 2))
    sizes = [n // k + (i < n % k) for i in range(k)]
    return [(sum(sizes[:i]), sum(sizes[: i + 1])) for i in range(k)]


def segments(n):
    return sorted(set(ranges(n, "sv") + ranges(n, "short")))


def selected_frames(times, lo, hi):
    ids = [i for i, time in enumerate(times) if 2 * lo <= time < 2 * hi]
    return ids if len(ids) <= 6 else [ids[(2 * j + 1) * len(ids) // 12] for j in range(6)]
