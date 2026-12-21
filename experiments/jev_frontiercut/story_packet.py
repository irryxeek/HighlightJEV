"""Measure selective question wording changes, distinguishing them from response substitution."""

import argparse
from pathlib import Path

from sv_jev_direct.run import Cache
from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest

from . import story_channels as channels
from . import story_factors as exp
from . import story_recheck, story_rotate
from .local_p01_arms import check_time

ROOT = exp.ROOT.parent / "story_packet"
PROTOCOL = Path(__file__).with_name("story_packet_1220.md")
SUBSETS = {"roles": channels.MAIN, "other": channels.ALL ^ channels.MAIN}
KEYS = tuple(f"{a}_{k}" for a in channels.PAIRS for k in SUBSETS)


def spec(key, cfg):
    if key not in KEYS:
        raise ValueError("Unknown partial replacement")
    arm, part = key.split("_")
    original = exp.mix(arm, cfg)
    modified = exp.mix(channels.PAIRS[arm], cfg)
    if original["goal"] != modified["goal"] or original["order"] != [
        f"{name}{i}" for i in range(3) for name in channels.ROLES
    ]:
        raise ValueError("Unexpected question layout")
    qs = {}
    for name in original["order"]:
        one = original["questions"][name]
        two = modified["questions"][name]
        if (
            list(one["criteria"].items()) != list(two["criteria"].items())
            or one["instructions"] == two["instructions"]
        ):
            raise ValueError("Expected wording-only change")
        bit = 1 << channels.ROLES.index(name[:-1])
        qs[name] = two if bit & SUBSETS[part] else one
    return dict(original, questions=qs)


def run(keys, measure):
    check_time()
    mod, obs, cfg, sources = exp.load("P08")
    cache = Cache(measure)
    for key in keys:
        check_time()
        before = cache.added
        prompt = spec(key, cfg)
        path = ROOT / key
        proof = dict(
            key=key,
            protocol=file_digest(PROTOCOL),
            base=digest(cfg),
            observations=digest(obs),
            policy=file_digest(mod.__file__),
            prompt=prompt,
        )
        save(path / "inputs.json", proof)
        response = story_rotate.ask(cache, obs, prompt, sources["m"], prompt["questions"], key)
        plan = story_recheck.decide(mod, response["rows"])
        save(path / "scores.json", dict(seal=digest(proof), **response))
        save(path / "plan.json", dict(scores=digest(response), plan=plan))
        print(key, "new calls", cache.added - before, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("measure", "replay"))
    p.add_argument("keys", nargs="+", choices=KEYS)
    args = p.parse_args()
    run(args.keys, args.action == "measure")
