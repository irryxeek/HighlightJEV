"""Test whether real context is necessary. Substituted evidence never reaches the editor."""

import argparse
from copy import deepcopy
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import pilot
from . import recheck_p01 as re
from .local_p01_arms import allow, check_time, plan

ROOT = re.DEST.parent / "negative"
PROTOCOL = Path(__file__).with_name("recheck_negative_1220.md")
OBSERVED = {
    "outcome": (
        "Which immediate result is actually visible for the shot RELEASED in TARGET? Look for ball movement through the hoop or the restart of play. Judge only this same attempt.",
        dict(
            yes="A made basket is confirmed: the ball passes down through the net or the opponent inbounds it from out of bounds under the basket after this make.",
            no="The ball comes off the rim, play continues with a rebound, the attempt is disallowed, or there is no live shot released in TARGET.",
            unclear="The ball path or restart is ambiguous. A possession change, a score graphic by itself or a later shot is insufficient.",
        ),
    )
}
ARMS = ("shift9", "shift10", "repeat", "observed")


def substitute(data, other):
    frames = data["frames"]
    if len(frames) != 20 or other is not None and len(other["frames"]) != 20:
        raise ValueError("Expected full target and two flanks")
    replacement = other["frames"] if other is not None else frames[5:15]
    images = replacement[:5] + frames[5:15] + replacement[-5:]
    state = deepcopy(data["state"])
    refs = [block for block in state["messages"][0]["content"] if block["type"] == "image_url"]
    for ref, img in zip(refs, images, strict=True):
        ref["image_url"]["url"] = img["path"]
    return state, images


def run(measure):
    check_time()
    cache = Cache(measure)
    prev = read(re.DEST / "inputs.json")
    prior = read(re.DEST / "plans.json")
    if (
        prev["model"] != cache.model
        or prior["seal"] != digest(prev)
        or prev["questions"] != pilot.tasks(re.SPEC)
    ):
        raise ValueError("Mismatched original")
    source, obs, obs_key, *_ = re.prepare(cache)
    if obs_key != prev["observations"]:
        raise ValueError("Changed observation order")
    ids = sorted(set().union(*prev["eligible"].values()))
    if len(ids) != 19:
        raise ValueError("Wrong development cohort")
    proof = dict(
        original=digest(prev),
        protocol=file_digest(PROTOCOL),
        questions=pilot.tasks(OBSERVED),
        arms=list(ARMS),
        ids=ids,
    )
    save(ROOT / "inputs.json", proof)
    data = {i: read(re.DEST / "responses" / f"context_{i}.json") for i in ids}
    for i, d in data.items():
        state, frames = re.message(
            obs[i], (obs[i - 1]["frames"][-5:], obs[i]["frames"], obs[i + 1]["frames"][:5])
        )
        key = api.request_key(cache.tag, state, frames, prev["questions"])
        if d["seal"] != digest(prev) or d["state"] != state or d["frames"] != frames or d["request"] != key:
            raise ValueError("Changed frame order or prompt")
    logs = {k: [] for k in ARMS}
    output = {}
    for j, i in enumerate(ids):
        check_time()
        resp = {}
        for arm in ARMS:
            other = i
            questions = prev["questions"]
            if arm == "observed":
                questions = proof["questions"]
                state, frames = data[i]["state"], data[i]["frames"]
            else:
                other = None if arm == "repeat" else ids[(j + int(arm[5:])) % len(ids)]
                if other is not None and abs(other - i) < 2:
                    raise ValueError("Context overlaps target")
                state, frames = substitute(data[i], data.get(other))
            ans, tr = api.call(cache, state, frames, questions)
            vals = pilot.combine(ans, OBSERVED if arm == "observed" else re.SPEC)["outcome"]
            resp[arm] = dict(
                donor=other,
                key=tr["key"],
                probabilities=vals,
                rounds=[a["probabilities"] for a in ans.values()],
            )
            logs[arm].append(tr)
        output[str(i)] = resp
        print("candidate", i, cache.added, flush=True)
    save(
        ROOT / "responses.json",
        dict(seal=digest(proof), output=output, costs={k: trace_summary(x) for k, x in logs.items()}),
    )
    records = {}
    archived = {digest(v["cuts"]): k for k, v in prior["plans"].items()}
    aliases = {}
    for group, indices in prev["eligible"].items():
        keep = prior["plans"][group + "_base"]["kept"]
        confirmed = [i for i in indices if allow(output[str(i)]["observed"]["probabilities"])]
        recipe = plan(obs, sorted(keep + confirmed))
        name = group + "_observed"
        h = digest(recipe["cuts"])
        if h in archived:
            aliases[name] = archived[h]
        else:
            records[name] = recipe
        print(name, confirmed, recipe["seconds"], flush=True)
    save(
        ROOT / "plans.json",
        dict(seal=digest(proof), plans=records, aliases=aliases, decisions=digest(output)),
    )
    return source, records


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["measure", "replay", "export"])
    args = p.parse_args()
    source, records = run(args.mode == "measure")
    if args.mode == "export":
        re.export(source, records, ROOT)
