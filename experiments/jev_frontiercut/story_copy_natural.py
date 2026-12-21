"""Measure literal duplication in the original legal alternatives without modifying them."""

from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest

from . import story_copy as probe

CHECKS = ("overlap", "any_frame", "same_frames", "same_nonempty_text", "equal_input")


def compare(left, right):
    if len(left["frames"]) != 8 or len(right["frames"]) != 8:
        raise ValueError("Expected eight original frames")
    a, b = left["seconds"]
    c, d = right["seconds"]
    frames = left["frames"] == right["frames"]
    speech = left["words"] == right["words"]
    return dict(
        overlap=max(a, c) < min(b, d),
        any_frame=bool(set(left["frames"]) & set(right["frames"])),
        same_frames=frames,
        same_nonempty_text=speech and left["spoken"],
        equal_input=frames and speech,
    )


def review(code):
    probe.check_time()
    doc = probe.delta.task.locked(code)
    record = probe.delta.story_axes.unseal(probe.ROOT / code / "record.json")
    _, _, obs, _ = probe.delta.story_choice.load(code, probe.Cache(False))
    if digest(doc) != record["proof"]["prior"] or digest(obs) != record["proof"]["observations"]:
        raise ValueError("Stale natural inputs")
    cache = {}

    def material(pair):
        key = tuple(pair)
        if key not in cache:
            words, images = probe.ask.block(obs, pair)
            if any(file_digest(Path(r["path"])) != r["sha256"] for r in images):
                raise ValueError("Stale image")
            cache[key] = dict(
                seconds=probe.delta.task.interval(obs, pair),
                frames=[x["sha256"] for x in images],
                words=digest(words),
                spoken=bool(words.strip()),
            )
        return cache[key]

    situations = {}
    for k, slot in doc["slots"].items():
        if not slot["alternate"]:
            continue
        comparisons = {}
        for target in ("original", "alternate"):
            for side in ("before", "after"):
                if slot[side]:
                    comparisons[target + "_" + side] = compare(material(slot[target]), material(slot[side]))
        if len(comparisons) != {"P05": 2, "P08": 4}[code]:
            raise ValueError("Incomplete context")
        situations[k] = comparisons
    counts = {
        name: sum(any(row[name] for row in tests.values()) for tests in situations.values())
        for name in CHECKS
    }
    total = sum(len(r) for r in situations.values())
    print(code, len(situations), total, counts)
    save(
        probe.ROOT / code / "natural.json",
        dict(
            official=False,
            prior=record["proof"]["prior"],
            code=code,
            implementation=file_digest(__file__),
            checks=situations,
            comparisons=total,
            positions=counts,
        ),
    )


if __name__ == "__main__":
    for k in ("P05", "P08"):
        review(k)
