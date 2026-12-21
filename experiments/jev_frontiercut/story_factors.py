"""Factorial replay of the goal, question text and answer descriptions for P05/P08."""

import argparse
from itertools import product
from pathlib import Path

from sv_jev_direct.run import Cache
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_choice, story_cues, story_position, story_rotate
from . import story_recheck as re
from .local_p01_arms import check_time

ROOT = story_choice.DEST.parent / "story_factors"
PROTOCOL = Path(__file__).with_name("story_factors_1220.md")
ARMS = tuple("".join(t) for t in product("am", repeat=3))
ORIGINAL = {"aaa": "auto", "mmm": "manual"}
FIELDS = {
    "P05": ("speaker", "topic", "topic", "topic", "loss"),
    "P08": ("identity", "goal", "conflict", "choice", "consequence", "ending", "playable", "story"),
}


def mix(arm, configs):
    if arm not in ARMS:
        raise ValueError("Invalid prompt combination")
    goal, stem, options = (configs[key] for key in arm)
    order = goal["order"]
    if len(set(order)) != len(order) or any(
        list(v["questions"]) != order or v["order"] != order or v["options"] != goal["options"]
        for v in configs.values()
    ):
        raise ValueError("Role or answer order mismatch")
    qs = {}
    for name, keys in zip(order, goal["options"], strict=True):
        s = stem["questions"][name]
        o = options["questions"][name]
        if (
            list(o["criteria"]) != keys
            or set(keys) != {"yes", "no", "unclear"}
            or list(s["criteria"]) != keys
        ):
            raise ValueError("Changed option order")
        qs[name] = dict(s, criteria=dict(o["criteria"]))
    return dict(goal=goal["goal"], questions=qs, order=order, options=goal["options"])


def load(code):
    cache = Cache(False)
    mod, _, obs, _ = story_choice.load(code, cache)
    cfg = {}
    sources = {}
    for name, folder in story_choice.ORIGINS.items():
        original = read(folder / code / "inputs.json")
        rows = read(folder / code / "scores.json")["rows"]
        story_position.check_original(cache, obs, original, rows)
        cfg[name[0]] = original
        sources[name[0]] = rows
    if any(
        (a["start"], a["end"], a["asr"], list(a["scores"]))
        != (b["start"], b["end"], b["asr"], list(b["scores"]))
        for a, b in zip(sources["m"], sources["a"], strict=True)
    ):
        raise ValueError("Different presentation evidence")
    brief = read(story_choice.ORIGINS["auto"] / code / "brief.json")["brief"]
    if tuple(x["role"] for x in brief["checks"]) != FIELDS[code] or any(
        not cfg["a"]["questions"][k]["instructions"].endswith(x["claim"].strip())
        for i in range(3)
        for x, k in zip(brief["checks"], (q for q in cfg["a"]["order"] if q.endswith(str(i))), strict=True)
    ):
        raise ValueError("Changed mapping between claims and roles")
    return mod, obs, cfg, sources


def run(code, arm, measure):
    check_time()
    mod, obs, cfg, sources = load(code)
    prompt = mix(arm, cfg)
    root = ROOT / code / arm
    proof = dict(
        protocol=file_digest(PROTOCOL),
        base=digest(cfg),
        observations=digest(obs),
        picker=file_digest(mod.__file__),
        code=code,
        arm=arm,
        request=prompt,
    )
    save(root / "inputs.json", proof)
    cache = Cache(measure and arm not in ORIGINAL)
    results = story_rotate.ask(cache, obs, prompt, sources["m"], prompt["questions"], arm)
    if arm in ORIGINAL and results["rows"] != sources[arm[0]]:
        raise ValueError("Cannot exactly reproduce archived answers")
    save(root / "scores.json", dict(seal=digest(proof), **results))
    plan = re.decide(mod, results["rows"])
    if arm in ORIGINAL and plan != read(story_choice.ORIGINS[ORIGINAL[arm]] / code / "plan.json")["plan"]:
        raise ValueError("Changed original plan")
    plans = {"original": plan}
    if code == "P05":
        plans["none"] = story_cues.editor("none")(results["rows"])
    save(root / "plans.json", dict(scores=digest(results), plans=plans))
    print(code, arm, "new calls", cache.added, flush=True)


if __name__ == "__main__":
    c = argparse.ArgumentParser(description=__doc__)
    c.add_argument("action", choices=["measure", "replay"])
    c.add_argument("code", choices=list(FIELDS))
    c.add_argument("arm", choices=ARMS)
    a = c.parse_args()
    run(a.code, a.arm, a.action == "measure")
