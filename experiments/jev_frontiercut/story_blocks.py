"""Change cross-question visibility with frozen observations, prompts and edit policies."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_isolate.order import BlockCache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local, pilot, story_channels, story_cues, story_packet, story_recheck
from . import story_factors as exp
from .local_p01_arms import check_time

PROTOCOL = Path(__file__).with_name("story_blocks_1220.md")
ROOT = exp.ROOT.parent / "story_blocks"
STYLES = ("joint", "masked", "split")
ENDS = ("aaa", "mmm")
ARM_SETS = {"P05": ENDS, "P08": exp.ARMS + story_packet.KEYS}
MAIN = {"P05": story_cues.ROLES, "P08": story_channels.ROLES[:6]}


def partitions(code, spec, questions, style):
    order = [r + str(i) for i in range(3) for r in spec]
    if style not in STYLES or code not in MAIN or list(questions) != order:
        raise ValueError("Unexpected request order")
    if set(spec) != set(MAIN[code]) | ({"guest", "essential"} if code == "P05" else {"playable", "story"}):
        raise ValueError("Unexpected question roles")
    if style != "split":
        return [questions]
    groups = [
        {k: q for k, q in questions.items() if (k[:-1] in MAIN[code]) == is_main} for is_main in (True, False)
    ]
    if not all(groups) or set(groups[0]) & set(groups[1]) or sum(map(len, groups)) != len(order):
        raise ValueError("Missing or duplicated question")
    return groups


def form(code, arm, cfg):
    if arm not in ARM_SETS[code]:
        raise ValueError("Invalid configuration")
    return story_packet.spec(arm, cfg) if arm in story_packet.KEYS else exp.mix(arm, cfg)


def answer(cache, code, style, obs, rows, prompt):
    spec = {k: (None, v) for k, v in rows[0]["scores"].items()}
    groups = partitions(code, spec, prompt["questions"], style)
    traces = []
    results = []
    for i, (image, row) in enumerate(zip(obs, rows, strict=True)):
        check_time()
        state = local.state({"goal": prompt["goal"]}, image["asr"], image["frames"])
        combined = {}
        keys = []
        for group in groups:
            answers, t = api.call(cache, state, image["frames"], group)
            if list(answers) != list(group):
                raise ValueError("Wrong question order")
            combined.update(answers)
            keys.append(t["key"])
            traces.append(t)
        results.append(
            dict(row, scores=pilot.combine(combined, spec), key=keys[0] if len(keys) == 1 else keys)
        )
        if (i + 1) % 60 == 0:
            print(code, style, i + 1, cache.added, flush=True)
    return dict(order=prompt["order"], rows=results, cost=trace_summary(traces))


def previous(code, arm):
    path = story_packet.ROOT / arm if arm in story_packet.KEYS else exp.ROOT / code / arm
    old = read(path / "scores.json")
    doc = read(path / "inputs.json")
    if old.pop("seal") != digest(doc):
        raise ValueError("Changed baseline")
    if arm in story_packet.KEYS:
        result = read(path / "plan.json")
        plans = {"original": result["plan"]}
    else:
        result = read(path / "plans.json")
        plans = result["plans"]
    if result["scores"] != digest(old):
        raise ValueError("Changed prior answer")
    return old, plans


def cuts(mod, code, rows):
    out = {"original": story_recheck.decide(mod, rows)}
    if code == "P05":
        try:
            out["none"] = story_cues.editor("none")(rows)
        except ValueError as e:
            if str(e) != "No eligible three-chapter plan in the requested duration":
                raise
            out["none"] = None
    return out


def validate(style, results, prior, n):
    cost = results["cost"]
    if (
        len(results["rows"]) != n
        or cost["calls"] != n * (1 + (style == "split"))
        or cost["questions"] != prior["cost"]["questions"]
        or cost["visual_tokens"] != prior["cost"]["visual_tokens"] * (1 + (style == "split"))
        or style != "split"
        and cost["logical_tokens"] != prior["cost"]["logical_tokens"]
    ):
        raise ValueError("Changed execution budget")
    if style == "joint" and results != prior:
        raise ValueError("Original joint requests did not reproduce")


def run(code, style, arms, action):
    check_time()
    if style == "joint" and action != "replay":
        raise ValueError("Only offline replay is allowed for the joint baseline")
    if not arms or len(arms) != len(set(arms)):
        raise ValueError("Expected unique arm names")
    mod, obs, cfg, sources = exp.load(code)
    cache = (BlockCache if style == "masked" else Cache)(False)
    for arm in arms:
        check_time()
        prompt = form(code, arm, cfg)
        path = ROOT / code / style / arm
        prior, origin = previous(code, arm)
        proof = dict(
            protocol=file_digest(PROTOCOL),
            selector=file_digest(mod.__file__),
            source=digest(obs),
            prompt=prompt,
            code=code,
            style=style,
            arm=arm,
            baseline=digest(prior),
            tag=cache.tag,
        )
        begin = cache.added
        if style != "joint":
            base = read(ROOT / code / "joint" / arm / "record.json")
            if base["response"] != prior or base["plans"] != origin:
                raise ValueError("Missing verified baseline")
        if action == "measure":
            probe = read(ROOT / "probe" / code / (style + "_aaa.json"))
            if (
                probe["proof"]["tag"] != cache.tag
                or probe["proof"]["source"] != proof["source"]
                or probe["proof"]["protocol"] != file_digest(PROTOCOL)
                or probe["proof"]["prompt"] != form(code, "aaa", cfg)
                or len(probe["rows"]) != 2
            ):
                raise ValueError("Pilot or model mismatch")
        cache.measure = action != "replay" and not (style == "split" and arm in story_packet.KEYS)
        n = 2 if action == "probe" else len(obs)
        results = answer(cache, code, style, obs[:n], sources["m"][:n], prompt)
        if action == "probe":
            if results["cost"]["calls"] != 2 * (1 + (style == "split")):
                raise ValueError("Bad probe")
            save(
                ROOT / "probe" / code / (style + "_" + arm + ".json"), dict(proof=proof, rows=results["rows"])
            )
        else:
            validate(style, results, prior, n)
            plans = cuts(mod, code, results["rows"])
            if style == "joint" and plans != origin:
                raise ValueError("Selector drift")
            if action == "measure" and arm == "aaa" and probe["rows"] != results["rows"][:2]:
                raise ValueError("Pilot request changed")
            save(path / "record.json", dict(proof=proof, response=results, plans=plans))
        print(code, style, action, arm, n, "new", cache.added - begin, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("probe", "measure", "replay"))
    cli.add_argument("code", choices=tuple(ARM_SETS))
    cli.add_argument("style", choices=STYLES)
    cli.add_argument("arms", nargs="+")
    args = cli.parse_args()
    run(args.code, args.style, args.arms, args.action)
