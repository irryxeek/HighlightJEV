"""Confirm the previous contrast outside both prior editing cohorts. No label access."""

from collections import Counter
from time import perf_counter, sleep

from highlightjev.campaign import read
from highlightjev.contracts import digest

from .base import FOLDER, payment_free_gpu
from .fresh import ROOT, cohort, folder
from .replay import plan, save
from .replication import compute, control


def fixed_duration(rows, use_value, use_direction, prefer_playable=False):
    """Diagnostic only: require three ten-second clips even if all candidates are uncertain."""

    def score(e):
        playable = any(e["cuts"][k]["complete"] >= 0.5 for k in ["early", "late"])
        return (int(playable) if prefer_playable else 0, e["value"] if use_value else 0)

    top = sorted(rows, key=score, reverse=True)[:3]
    clips = []
    for e in sorted(top, key=lambda a: a["t"]):
        x, y = e["cuts"]["early"]["complete"], e["cuts"]["late"]["complete"]
        name = "center" if not use_direction or x == y else ("early" if x > y else "late")
        start = e["t"] - 4 if name == "center" else e["cuts"][name]["start"]
        clips.append(dict(start=start, end=start + 10, event=e["event"], name=name))
    if len(clips) != 3 or any(
        left["end"] > right["start"] for left, right in zip(clips, clips[1:], strict=False)
    ):
        raise ValueError("Not three distinct ten-second choices")
    return dict(seconds=30, clips=clips)


def controls(game, methods):
    augmented = {k: dict(events=v, plan=plan(v)) for k, v in methods.items()}
    augmented["fixed"] = dict(plan=control(game))
    for source in ["joint", "separate"]:
        events = methods[source]
        for tag, values in [
            ("choose", (True, False)),
            ("direction", (False, True)),
            ("both", (True, True)),
            ("playable", (True, True, True)),
        ]:
            fixed = fixed_duration(events, *values)
            augmented[source + "_" + tag] = dict(plan=fixed)
        assert fixed_duration(events, False, False) == augmented["fixed"]["plan"]
    return augmented


def run(engine):
    start = perf_counter()
    sample = cohort(True)
    results = {}
    costs = Counter()
    for i, g in enumerate(sample):
        methods = {}
        for j, e in enumerate(g["events"]):
            limit = perf_counter() + 120
            evidence = folder(g, e) / "frames.json"
            while not evidence.is_file() and engine is not None and perf_counter() < limit:
                sleep(1)
            values, timing = compute(engine, g, e, 6 * i + j, two_masks_only=True)
            for k, r in values.items():
                methods.setdefault(k, []).append(r)
            costs.update(timing)
        results[g["vid"]] = controls(g, methods)
        print(i + 1, g["vid"], round(perf_counter() - start, 1), flush=True)
    seal = read(FOLDER / "remaining_set.json")
    assert set(results) == set(seal["vids"]) and set(costs) == {"joint", "separate"}
    save(ROOT / "confirmation.json", results)
    save(
        FOLDER / "confirmation_seal.json",
        dict(
            sha256=digest(results),
            source_manifest=seal["sha256"],
            events=len(sample) * 6,
            measured_forward_s=costs,
            validity=None,
        ),
    )


if __name__ == "__main__":
    import sys

    run(None if "--read-only" in sys.argv else payment_free_gpu())
