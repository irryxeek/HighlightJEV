"""P05 role-by-lexicon attribution. No ground truth or scoring imports at selection time."""

import argparse
from pathlib import Path
from types import FunctionType

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p05_edit as original
from . import pilot
from . import story_choice as choice
from . import story_null as controls
from .local_p01_arms import check_time

ROOT = choice.DEST.parent / "cues" / "P05"
PROTOCOL = Path(__file__).with_name("story_cues_1220.md")
MODES = ("full", "gate", "none")
ROLES = tuple(original.TOPICS)


def spans(rows, topic, beat, mode):
    """Keep score arithmetic identical, toggling only the two uses of cue hits."""
    if mode not in MODES:
        raise ValueError("Unknown lexical policy")
    out = []
    for i, row in enumerate(rows):
        a = row["start"]
        texts = []
        confidence = []
        for j in range(i, min(len(rows), i + 7)):
            r = rows[j]
            b = r["end"]
            text = r["asr"]["inside"].strip()
            if not text or "?" in text or b - a > 85 or (j > i and r["start"] - rows[j - 1]["end"] > 2.5):
                break
            s = r["scores"]
            if s["guest"]["no"] > max(s["guest"]["yes"], s["guest"]["unclear"]):
                break
            texts.append(text)
            confidence.append(s[topic]["yes"] + 0.25 * s["essential"]["yes"] + 0.25 * s["guest"]["yes"])
            if b - a < 20 or not original.END.search(text) or text.endswith("..."):
                continue
            hits = 0
            if mode != "none":
                speech = " ".join(texts).lower()
                hits = sum(k in speech for k in original.BEATS[topic][beat])
                if not hits:
                    continue
            rank = (
                sum(confidence) / len(confidence)
                + 0.23 * (hits if mode == "full" else 0)
                - 0.25 * texts[0][0].islower()
                - 0.005 * abs(b - a - 53)
            )
            out.append((i, j, rank))
    return sorted(out, key=lambda x: -x[2])


def editor(mode):
    if mode not in MODES:
        raise ValueError("Unknown policy")

    # The historical picker's file hash is sealed with prior decisions.
    # Use an isolated globals dictionary; never patch the module shared by other runs.
    def options(rows, topic, beat):
        return spans(rows, topic, beat, mode)

    pick = original.pick
    return FunctionType(pick.__code__, {**pick.__globals__, "_spans": options}, pick.__name__)


def read_sources():
    code = "P05"
    src = choice.DEST / code
    frozen = read(src / "plans.json")
    raw = read(src / "inputs.json")
    if frozen["inputs"] != digest(raw):
        raise ValueError("Original inputs changed")
    data = {}
    for k, root in choice.ORIGINS.items():
        path = root / code / "scores.json"
        if file_digest(path) != raw["prior"][k]:
            raise ValueError("Scores changed")
        rows = read(path)["rows"]
        if original.pick(rows) != frozen["plans"][k]:
            raise ValueError("Decisions changed")
        data[k] = rows
    old = data["manual"]
    auto = data["auto"]
    if any(
        (a["start"], a["end"], a["asr"]) != (b["start"], b["end"], b["asr"])
        for a, b in zip(old, auto, strict=True)
    ):
        raise ValueError("Different observations")

    def assign(same, order):
        return [
            dict(r, scores={**r["scores"], **{k: same[order[k][i]]["scores"][k] for k in ROLES}})
            for i, r in enumerate(old)
        ]

    variants = dict(
        manual=old,
        mean=controls.change(old, ROLES, "mean", 0),
        single=assign(old, frozen["permutations"]["single"]),
        salience=assign(old, frozen["permutations"]["salience"]),
        auto_role=assign(auto, {k: list(range(len(old))) for k in ROLES}),
    )
    for k, rows in variants.items():
        for t in ROLES:
            for b in (0, 1):
                if spans(rows, t, b, "full") != original._spans(rows, t, b):
                    raise ValueError("Non-identical candidate scores")
        if k in ("single", "salience", "manual") and editor("full")(rows) != frozen["plans"][k]:
            raise ValueError("Failed historical reconstruction")
    if (
        controls.fields(editor("full")(variants["mean"]))
        != read(controls.ROOT / code / "plans.json")["trials"]["mean"][0]
    ):
        raise ValueError("Changed mean plan")
    return variants


def make():
    variants = read_sources()
    inputs = dict(
        archive=digest(variants),
        protocol=file_digest(PROTOCOL),
        picker=file_digest(original.__file__),
        method=file_digest(__file__),
    )
    save(ROOT / "inputs.json", inputs)
    plans = {}
    counts = {}
    for mode in MODES:
        for label, rows in variants.items():
            check_time()
            k = f"{mode}_{label}"
            counts[k] = [len(spans(rows, t, b, mode)) for t in ROLES for b in range(2)]
            try:
                plans[k] = editor(mode)(rows)
            except ValueError as e:
                if not str(e).startswith("No eligible "):
                    raise
                plans[k] = None
            print(k, plans[k]["seconds"] if plans[k] else "infeasible", counts[k], flush=True)
    save(ROOT / "all.json", dict(seal=digest(inputs), plans=plans, candidates=counts))
    subset = {k: v for k, v in plans.items() if k.startswith("none_") and k != "none_salience" and v}
    save(ROOT / "plans.json", dict(inputs=digest(inputs), plans=subset))
    return subset


def measure(cuts, labels):
    from .story_evidence import trace

    parts = []
    for let, ch, expected in zip("ABC", cuts["chapters"], ROLES, strict=True):
        if ch["id"] != expected:
            raise ValueError("Changed chapter order")
        subset = {k: v for k, v in labels.items() if k.startswith(let)}
        check = trace(ch["cuts"], subset)
        covered = {k.rsplit("-", 1)[0] for k in check["complete"]}
        paired = [
            let + str(i) for i in range(1, 5) if all(let + str(i) + "-" + str(p) in covered for p in [0, 1])
        ]
        parts.append(dict(chapter=expected, paired=paired, **check))
    covered_seconds = sum(x["intersection_seconds"] for x in parts)
    seconds = sum(x["selected_seconds"] for x in parts)
    return dict(
        seconds=cuts["seconds"],
        speech=round(seconds, 4),
        fraction=round(covered_seconds / seconds, 8),
        whole=sum(len(x["complete"]) for x in parts),
        paired=sum(len(x["paired"]) for x in parts),
        chapters=parts,
    )


def evaluate():
    from .local_p05 import overlap
    from .story_evidence import examples

    frozen = read(ROOT / "all.json")
    if frozen["seal"] != digest(read(ROOT / "inputs.json")):
        raise ValueError("Wrong inputs")
    labels = examples("P05")
    stats = {}
    for name, p in frozen["plans"].items():
        if not p:
            stats[name] = None
            continue
        r = measure(p, labels)
        base = frozen["plans"]["full_" + name.split("_", 1)[1]]
        if base:
            r["retained"] = round(
                sum(
                    overlap(a["cuts"], b["cuts"])["intersection_seconds"]
                    for a, b in zip(base["chapters"], p["chapters"], strict=True)
                )
                / (base["seconds"] - 3 * original.CARD_SECONDS),
                7,
            )
        stats[name] = r
        print(
            name,
            r["seconds"],
            round(r["fraction"] * 100, 2),
            r["whole"],
            r["paired"],
            r.get("retained"),
            [len(ch["complete"]) for ch in r["chapters"]],
            flush=True,
        )
    save(
        ROOT / "report.json",
        dict(inputs=digest(frozen), labels=digest(labels), official=False, results=stats),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["plan", "evaluate", "export"])
    arg = parser.parse_args()
    check_time()
    if arg.mode == "plan":
        make()
    elif arg.mode == "evaluate":
        evaluate()
    else:
        subset = read(ROOT / "plans.json")["plans"]
        expected = read(ROOT / "all.json")
        if expected["seal"] != digest(read(ROOT / "inputs.json")) or subset != {
            k: v for k, v in expected["plans"].items() if k.startswith("none_") and k != "none_salience" and v
        }:
            raise ValueError("Unvalidated plan")
        src = pilot.DATA / "tasks/en/P05-0001/environment/Input/interview.mp4"
        choice.export("P05", src, subset, ROOT, reuse=[choice.DEST / "P05"])
