"""Blind to references. Replay P01 question banks with identical playable lengths."""

import argparse
import math
from pathlib import Path

from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local, p01_budget, p01_edit, pilot, story_choice
from . import local_p01_arms as arms
from . import recheck_p01 as rev

ROOT = rev.DEST.parent / "equal_reels"
PROTOCOL = Path(__file__).with_name("p01_equal_1221.md")
BUDGETS = (8, 17)
FACTS = ("rim", "made", "live")


def margin(p):
    arms.allow(p)
    return p["yes"] - max(p["no"], p["unclear"])


def values(single, joint, follow=None):
    use = rev.eligible(joint)
    if use != (follow is not None):
        raise ValueError("Incorrect follow-up assignment")
    x = {k: margin(v) for k, v in joint.items()}
    group = min(x[f] for f in FACTS)
    return dict(
        single_yes=single["yes"],
        last_yes=joint["edit"]["yes"],
        single=margin(single),
        last=x["edit"],
        three=group,
        four=min(group, x["edit"]),
        dense=min(x["edit"], x["rim"], x["live"], margin(follow) if use else x["made"]),
    )


def choose(obs, scores, budget):
    if (
        not obs
        or len(scores) != len(obs)
        or any(not math.isfinite(x) for x in scores)
        or type(budget) is not int
        or budget <= 0
    ):
        raise ValueError("Invalid scores or count")
    accepted = {}
    rejected = {}
    for i in sorted(range(len(obs)), key=lambda j: (-scores[j], j)):
        a, b = obs[i]["start"] - 3, obs[i]["end"] + 1.5
        if a < 0 or b > obs[-1]["end"] or b - a != 9.5:
            rejected[str(i)] = "edge"
            continue
        conflict = next((j for j, (s, t) in accepted.items() if not (a > t or b < s)), None)
        if conflict is not None:
            rejected[str(i)] = conflict
            continue
        accepted[i] = (a, b)
        if len(accepted) == budget:
            break
    recipe = arms.plan(obs, sorted(accepted))
    if len(recipe["cuts"]) != budget or recipe["seconds"] != budget * 9.5:
        raise ValueError("Cannot fill with distinct shots")
    return recipe, dict(
        priority=list(accepted), skipped=rejected, nonpositive=[i for i in accepted if scores[i] <= 0]
    )


def cached(cache, obs, obs_key, root, goal, spec):
    hdr = read(root / "inputs.json")
    old = read(root / "scores.json")
    qs = pilot.tasks(spec)
    if (
        digest(hdr) != old["seal"]
        or hdr["model"] != cache.model
        or hdr["observations"] != obs_key
        or hdr["goal"] != goal
        or hdr["questions"] != qs
        or hdr["order"] != list(qs)
    ):
        raise ValueError("Question bank changed")
    out = []
    for i, (o, r) in enumerate(zip(obs, old["rows"], strict=True)):
        arms.check_time()
        state = local.state({"goal": goal}, o["asr"], o["frames"])
        ans, tr = api.call(cache, state, o["frames"], qs)
        if (
            r["key"] != tr["key"]
            or r.get("index", i) != i
            or r["start"] != o["start"]
            or r["end"] != o["end"]
            or o["asr"] != r.get("asr", o["asr"])
            or pilot.combine(ans, spec) != r["scores"]
        ):
            raise ValueError(f"Wrong request at {i} in {root}")
        out.append(r["scores"])
    return out


def followups(cache, source, obs, obs_key, banks):
    groups = {k: [i for i, s in enumerate(rr) if rev.eligible(s)] for k, rr in banks.items()}
    seal = dict(
        eligible=groups,
        source=file_digest(source),
        observations=obs_key,
        questions=pilot.tasks(rev.SPEC),
        model=cache.model,
        protocol=file_digest(rev.PROTOCOL),
        banks={k: digest(read(p / "scores.json")["rows"]) for k, p in rev.ROOTS.items()},
    )
    if read(rev.DEST / "inputs.json") != seal or read(rev.DEST / "plans.json")["seal"] != digest(seal):
        raise ValueError("Wrong supplementary input")
    out = {}
    for i in sorted(set().union(*groups.values())):
        arms.check_time()
        raw = read(rev.DEST / "responses" / f"dense_{i}.json")
        frames = read(rev.DEST / "decoded" / f"{i}.json")
        if len(frames) != 20 or any(file_digest(f["path"]) != f["sha256"] for f in frames):
            raise ValueError("Altered supplemental frames")
        state, images = rev.message(obs[i], ([], frames, []))
        ans, tr = api.call(cache, state, images, seal["questions"])
        p = pilot.combine(ans, rev.SPEC)["outcome"]
        if (
            raw["seal"] != digest(seal)
            or raw["request"] != tr["key"]
            or raw["probabilities"] != p
            or raw["frames"] != images
            or raw["state"] != state
        ):
            raise ValueError("Wrong follow-up")
        out[i] = p
    if (len(groups["manual"]), len(groups["auto"]), len(out)) != (16, 9, 19):
        raise ValueError("Wrong follow-up count")
    return groups, out, seal


def replay():
    cache = Cache(False)
    source, obs, key, goal, checks = arms.prepare(cache)
    scores = {"generic": story_choice.salience("P01", obs, cache)}
    banks = {}
    singles = {}
    for k, root in rev.ROOTS.items():
        spec = p01_edit.questions() if k == "manual" else checks
        name = k + "_single"
        g, single = arms.arm_spec(name, goal, checks)
        banks[k] = cached(cache, obs, key, root, g, spec)
        singles[k] = cached(cache, obs, key, arms.BASE / "arms" / name, g, single)
        print(k, "verified", len(obs), flush=True)
    groups, out, seal = followups(cache, source, obs, key, banks)
    for k, rr in banks.items():
        vv = [values(singles[k][i]["edit"], r, out[i] if i in groups[k] else None) for i, r in enumerate(rr)]
        if [i for i, v in enumerate(vv) if v["four"] > 0] != [
            item["index"] for item in read(rev.ROOTS[k] / "plan.json")["plan"]["kept"]
        ]:
            raise ValueError("Four-way sign differs from original")
        for method in vv[0]:
            scores[k + "_" + method] = [v[method] for v in vv]
    if len(scores) != 15 or cache.added:
        raise ValueError("Unexpected question or new request")
    return source, obs, scores, seal


def build():
    arms.check_time()
    source, obs, scores, seal = replay()
    known = p01_budget.previous()
    for tag, old in read(p01_budget.ROOT / "plans.json")["plans"].items():
        known.setdefault(digest(old["cuts"]), [p01_budget.ROOT.name, tag])
    plans, aliases, details = {}, {}, {}
    for k in BUDGETS:
        for name, curve in scores.items():
            tag = f"{name}_{k}"
            recipe, diag = choose(obs, curve, k)
            sig = digest(recipe["cuts"])
            if sig in known:
                aliases[tag] = known[sig]
            else:
                plans[tag] = recipe
                known[sig] = [ROOT.name, tag]
            details[tag] = dict(signature=sig, **diag)
    save(
        ROOT / "plans.json",
        dict(
            implementation=file_digest(__file__),
            protocol=file_digest(PROTOCOL),
            source=seal,
            plans=plans,
            aliases=aliases,
            details=details,
            scores=scores,
        ),
    )
    print("new", len(plans), "reused", len(aliases), aliases, flush=True)
    return source, plans


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=["plan", "export"])
    args = cli.parse_args()
    source, plans = build()
    if args.mode == "export" and plans:
        rev.export(source, plans, ROOT, workers=3)
