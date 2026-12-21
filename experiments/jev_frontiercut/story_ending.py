"""Freeze 100 edits, without any knowledge of dialogue witnesses. No model calls."""

import math
from pathlib import Path

from sv_joint_visible.replay import save
from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_ending_dp as dp
from . import story_scope as scope

ctx = scope.ctx
base = ctx.base
ROOT = ctx.ROOT.parent / "story_ending"
PROTOCOL = Path(__file__).with_name("story_ending_1221.md")
CODE = "P08"
LENGTHS = (238, 239, 240, 241, 242)
MODES = ("short", "long", "only", "brief", "marked")
POLICIES = ("joint", "unpenalized", "jev", "latest")


def matrices():
    original = scope.grid.plan.frozen(CODE)
    results = {}
    for name in MODES:
        if name in ("short", "long"):
            controls = original
            root = ctx.ROOT
            col = "manual_" + name
            tag = "ctx_" + col
        else:
            controls = scope.grid.locked(name)[CODE]
            root = scope.grid.JOBS[name].ROOT
            col = "manual"
            tag = name + "_manual"
        scores = read(root / CODE / "channels.json")["scores"][col]
        results[name] = dict(
            scores=scores,
            baseline={
                str(n): dict(edit=controls[str(n)]["plans"][tag], diag=controls[str(n)]["logs"][tag])
                for n in LENGTHS
            },
        )
    return results


def prepare(intervals, matrix):
    positions = [(a + b) / (2 * intervals[-1][1]) for a, b in intervals]
    values = [
        [
            score - abs(p - i / (len(matrix) - 1))
            if not ((i == 0 and p > 0.30) or (i == len(matrix) - 1 and p < 0.75))
            else -math.inf
            for score, p in zip(line, positions, strict=True)
        ]
        for i, line in enumerate(matrix)
    ]
    return values, [abs(p - 1) for p in positions]


def assemble(intervals, values, seq):
    beats = []
    cuts = []
    for i, j in enumerate(seq):
        a, b = intervals[j]
        if cuts and a == cuts[-1][1]:
            cuts[-1][1] = b
        else:
            cuts.append([a, b])
        beats.append(dict(index=j, start=a, end=b, roles=list(base.slots(CODE)[i]), utility=values[i][j]))
    if len(cuts) != 5 or len(beats) != 11:
        raise ValueError("Wrong continuity")
    return dict(cuts=cuts, beats=beats, duration=math.fsum(b - a for a, b in cuts), external_synopsis=False)


def calculate(mode, intervals, reference):
    scores = reference["scores"]
    values, penalty = prepare(intervals, scores)
    outcomes = dp.frontiers(intervals, values, [n * 100 for n in LENGTHS], 5)
    raw = scores[-1]
    by_duration = {}
    for n in LENGTHS:
        options = outcomes[n * 100]
        choices = dp.decide(options, raw, penalty)
        best = options[choices["joint"]]
        old = reference["baseline"][str(n)]
        if any(best[k] != old["diag"][k] for k in ("ticks", "path", "objective")):
            raise ValueError(f"Different control at {mode} {n}")
        plans = {rule: assemble(intervals, values, options[j]["path"]) for rule, j in choices.items()}
        if plans["joint"] != old["edit"] or any(abs(p["duration"] - n) > 0.5 for p in plans.values()):
            raise ValueError("Wrong edit")
        fronts = {
            str(j): dict(
                **val,
                rank=raw[j],
                penalty=penalty[j],
                closing=values[-1][j],
                earlier=math.fsum(values[i][q] for i, q in enumerate(val["path"][:-1])),
            )
            for j, val in options.items()
        }
        by_duration[str(n)] = dict(options=fronts, choices=choices, plans=plans)
    return by_duration


def signature():
    return dict(
        protocol=file_digest(PROTOCOL), implementation=file_digest(__file__), dp=file_digest(dp.__file__)
    )


def freeze():
    ctx.check_resource()
    source, obs, _, _ = ctx.prepare(CODE)
    bank = matrices()
    intervals = [(r["start"], r["end"]) for r in obs]
    mode_outputs = {}
    for name, ref in bank.items():
        ctx.check_resource()
        data = calculate(name, intervals, ref)
        save(ROOT / (name + ".json"), data)
        mode_outputs[name] = digest(data)
        center = data["240"]
        print(name, len(center["options"]), center["choices"], flush=True)
    save(
        ROOT / "lock.json",
        dict(**signature(), inputs=digest(bank), source=digest(source), records=mode_outputs),
    )


def frozen():
    ctx.check_resource()
    seal = read(ROOT / "lock.json")
    if (
        seal["inputs"] != digest(matrices())
        or seal["source"] != digest(read(ctx.ROOT / CODE / "inputs.json"))
        or any(seal[k] != v for k, v in signature().items())
    ):
        raise ValueError("Changed question outputs or decision rules")
    data = {m: read(ROOT / (m + ".json")) for m in MODES}
    if seal["records"] != {m: digest(v) for m, v in data.items()}:
        raise ValueError("Different selected endings")
    return data


if __name__ == "__main__":
    freeze()
    frozen()
