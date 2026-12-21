"""Revisit original head and tail times from the two adjacent views. Local replay only."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_position.api import ROOT as CACHE
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_adaptive, p01_keep, p01_shift, pilot, recheck_p01
from .local_p01_arms import check_time

ROOT = p01_shift.ROOT.parent / "aligned"
PROTOCOL = Path(__file__).with_name("p01_aligned_1220.md")
MODES = ("aligned", "relative")


def confirm(original, other, side, mode):
    if side not in (0, 1) or mode not in MODES:
        raise ValueError("Unknown edge")
    step = (-1.5, 1.5)[side]
    if (
        original["shift"] != 0
        or other["shift"] != step
        or [a + step for a in original["span"]] != other["span"]
    ):
        raise ValueError("Wrong observation for edge")
    for item in (original, other):
        if p01_shift.actions(*item["blocks"]) != item["instruction"]:
            raise ValueError("Inconsistent location")
        if item["instruction"][side] != "trim":
            return False
    # A from the parent is B in the earlier view. E is D in the later view.
    return mode == "relative" or other["blocks"][side] in ("CDE", "ABC")[side]


def receipt(t):
    key = t["key"]
    data = read(CACHE / "raw" / (key + ".json"))
    out = data["output"]
    if digest(out) != data["sha256"] or key != out["key"] or out["questions"] != p01_shift.locate_questions():
        raise ValueError("Changed cached request")
    if p01_shift.summarize("locate", out["answers"])["probabilities"] != t["probabilities"]:
        raise ValueError("Different raw decision")
    return dict(key=key, n=len(out["questions"]), cost=out["cost"])


def prepare():
    check_time()
    previous = read(p01_shift.ROOT / "plans.json")
    trials = p01_shift.load()
    if previous["source"] != digest(trials):
        raise ValueError("Stale records")
    known = {}
    for name in ("move", "adaptive", "keep", "cut", "negative", "lead", "veto", "p01", "cycle"):
        for k, v in read(ROOT.parent / name / "plans.json")["plans"].items():
            known.setdefault(digest(v["cuts"]), [name, k])
    slots = read(p01_keep.ROOT / "inputs.json")["slots"]
    old = read(recheck_p01.DEST / "plans.json")["plans"]
    plans = {}
    aliases = {}
    audit = {}
    for bank, keys in slots.items():
        src = old[bank]
        original = {}
        extra = {}
        styles = {m: [] for m in MODES}
        for key, cut in zip(keys, src["cuts"], strict=True):
            items = trials["locate"][key]
            orig = p01_shift.zero(items)
            if orig["span"] != cut:
                raise ValueError("Cohort mismatch")
            original[orig["key"]] = receipt(orig)
            decisions = {m: [False, False] for m in MODES}
            for i, step in enumerate((-1.5, 1.5)):
                if orig["instruction"][i] != "trim":
                    continue
                (again,) = [x for x in items if x["shift"] == step]
                extra[again["key"]] = receipt(again)
                for m in MODES:
                    decisions[m][i] = confirm(orig, again, i, m)
            for m in MODES:
                styles[m].append(decisions[m])
        audit[bank] = dict(
            primary=trace_summary(list(original.values())),
            extra=trace_summary(list(extra.values())),
            asked=list(original),
            rechecked=list(extra),
            decisions=styles,
        )
        print(bank, "requests", len(original), len(extra), flush=True)
        for mode, take in styles.items():
            for k, cuts in p01_adaptive.crops(src["cuts"], take).items():
                name = f"{bank}_{mode}_{k}"
                stamp = digest(cuts)
                seconds = sum(b - a for a, b in cuts)
                print(name, round(seconds, 2), known.get(stamp, "new"), flush=True)
                if stamp in known:
                    aliases[name] = known[stamp]
                else:
                    plans[name] = dict(kept=src["kept"], cuts=cuts, seconds=seconds)
                    known[stamp] = [ROOT.name, name]
    result = dict(
        source=digest(previous), protocol=file_digest(PROTOCOL), plans=plans, aliases=aliases, audit=audit
    )
    save(ROOT / "plans.json", result)
    print("new", len(plans), "reused", len(aliases), flush=True)
    return plans


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("plan", "export"))
    stage = parser.parse_args().stage
    outputs = prepare()
    if stage == "export":
        recheck_p01.export(pilot.inputs("P01")[0], outputs, ROOT, workers=3)
