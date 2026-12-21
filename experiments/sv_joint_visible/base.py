"""Same-frame GPU reference for joint judging. Do not touch the original CPU records."""

import os
import time
from pathlib import Path

from highlightjev.campaign import atomic
from highlightjev.contracts import digest
from highlightjev.joint_edit.e1 import games
from highlightjev.joint_edit.inference import LocalValen
from highlightjev.joint_edit.protocol import cuts, validate

FOLDER = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")))
OLD = ROOT / "joint_edit_20261216_v1"
MANIFEST = ROOT / "svh_montage32_20261202_v1/manifest.json"
RUN = ROOT / "joint_visible_20261216_v1"


def cached(g, e, rate=1):
    return Path("decisions") / g["vid"] / e["id"] / f"fps{rate}.json"


def reference(engine, g, e):
    dest = RUN / cached(g, e)
    if dest.is_file() or not (OLD / cached(g, e)).is_file():
        return engine.decide(g, e, RUN)
    row = LocalValen("cpu").decide(g, e, OLD)
    meta = dict(row["meta"], device="cuda")
    answers, stats = engine.predict(row["request"], row["frames"])
    validate(answers, cuts(e["core_start"], g["duration"]))
    sig = digest([list(row["request"]["questions"].items()), row["order"], row["frames"], answers, meta])
    result = dict(
        row,
        meta=meta,
        answers=answers,
        cost=dict(stats, decode_s=0),
        signature=sig,
        cached_frames_from=row["signature"],
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    atomic(dest, result)
    return result


def payment_free_gpu():
    import torch

    if torch.cuda.device_count() != 1 or "4090" not in torch.cuda.get_device_name(0):
        raise RuntimeError("Require one explicitly selected local 4090")
    if torch.cuda.mem_get_info()[0] < 16 * 1024**3:
        raise RuntimeError("Not enough unused memory to start")
    engine = LocalValen("cuda")
    start = time.perf_counter()
    engine.load()
    print(
        "loaded", time.perf_counter() - start, "s", next(engine.model.backbone.parameters()).dtype, flush=True
    )
    return engine


if __name__ == "__main__":
    engine = payment_free_gpu()
    for group in ("debug", "eval"):
        for game in games(MANIFEST, group):
            for event in game["events"]:
                item = reference(engine, game, event)
                print(group, game["vid"], event["core_start"], item["cost"]["forward_s"], flush=True)
