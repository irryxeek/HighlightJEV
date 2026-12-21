"""Validate the complete cross-over before allowing any evaluation or replay."""

from sv_joint_visible.base import FOLDER
from sv_joint_visible.fresh import ROOT as PREV
from sv_joint_visible.remaining import controls

from highlightjev.campaign import read
from highlightjev.contracts import digest

from .controls import mechanical, previous
from .prepare import EXP, ROOT, manifest

MASKS = ("joint", "separate")
FIXED = (
    "center",
    "middle",
    "early",
    "sum_two",
    "sum_three",
    "swap_sum_two",
    "joint_direction",
    "separate_direction",
)


def validate(g, plan, locked):
    picks = {e["id"]: e["core_start"] for e in g["events"]}
    clips = plan["clips"]
    if not 0 <= plan["seconds"] <= 30 or plan["seconds"] != sum(c["end"] - c["start"] for c in clips):
        raise ValueError("Invalid duration")
    chosen = {c["event"] for c in clips}
    if len(chosen) != len(clips) or (locked and chosen != set(list(picks)[:3])):
        raise ValueError("Core changed or repeated")
    end = 0
    for c in clips:
        t = picks[c["event"]]
        a, b = c["start"], c["end"]
        if not end <= a <= t < t + 2 <= b <= g["eval_end"] or not t - 8 <= a < b <= t + 6:
            raise ValueError("Invalid interval")
        if locked and (b - a != 10 or t - a not in (4, 6, 8)):
            raise ValueError("Fixed length comparison violated")
        end = b


def load_plans():
    seal = read(EXP / "plan_seal.json")
    cases = manifest()
    current = read(ROOT / "plans.json")
    if (
        digest(current) != seal["sha256"]
        or seal["inputs"] != digest(cases)
        or seal["images"] != read(EXP / "images.json")["sha256"]
        or seal["labels"] is not False
    ):
        raise ValueError("Invalid decisions")
    older = previous()
    old = {}
    for n, plan, roster, sealfile in [
        (64, "decisions", "replication_set", "replication_seal"),
        (211, "confirmation", "remaining_set", "confirmation_seal"),
    ]:
        decisions = read(PREV / (plan + ".json"))
        meta = read(FOLDER / (sealfile + ".json"))
        if (
            digest(decisions) != meta["sha256"]
            or read(FOLDER / (roster + ".json"))["sha256"] != meta["source_manifest"]
            or set(decisions) != {g["vid"] for g in cases if g["group"] == n}
        ):
            raise ValueError("Old roster changed")
        old.update(decisions)
    mechanical_plans = mechanical()
    assert set(current) == set(older) == set(old) == set(mechanical_plans)
    output = {}
    for g in cases:
        v = g["vid"]
        output[v] = {}
        for key, game, source in [("old", older[v], old[v]), ("current", g, current[v])]:
            rows = {m: source[m]["events"] for m in MASKS}
            for records in rows.values():
                if [(e["event"], e["t"]) for e in records] != [
                    (e["id"], e["core_start"]) for e in game["events"]
                ]:
                    raise ValueError("Unexpected rank order")
            reconstructed = controls(game, rows)
            for name, entry in reconstructed.items():
                if name in source and entry["plan"] != source[name]["plan"]:
                    raise ValueError(f"Plan mismatch {v} {key} {name}")
            plans = {k: items["plan"] for k, items in reconstructed.items() if k != "fixed"}
            plans.update(mechanical_plans[v][key]["plans"])
            assert plans["center"] == reconstructed["fixed"]["plan"]
            for name, p in plans.items():
                validate(game, p, name in FIXED)
            output[v][key] = dict(game=game, plans=plans, rows=rows)
    return output
