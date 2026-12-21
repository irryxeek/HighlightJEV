"""Change positions of decision questions within a single request, not the option rotations."""

import argparse
from pathlib import Path
from statistics import mean

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local, pilot, story_choice, story_position
from . import story_recheck as re
from .local_p01_arms import check_time

PROTOCOL = Path(__file__).with_name("story_rotate_1220.md")
ROOT = story_position.ROOT.parent / "story_rotate"


def schedule(questions, roles, code, base, rotating, backward):
    if base not in ("initial", "novel") or len(roles) < 3:
        raise ValueError("Unsupported layout")
    if list(questions) != [r + str(i) for i in range(3) for r in roles]:
        raise ValueError("Invalid original question identifiers")
    order = list(roles)
    if base == "novel":
        order.sort(key=lambda x: digest([20261220, code, x]))
        if order in (list(roles), list(reversed(roles))):
            raise ValueError("Primary order already seen")
    keys = []
    for k in range(3):
        j = k * len(roles) // 3 if rotating else 0
        batch = order[j:] + order[:j]
        if backward:
            batch.reverse()
        keys.extend(r + str(k) for r in batch)
    return {k: questions[k] for k in keys}


def layouts(cfg, roles, code, base):
    return {
        form + "_" + direction: schedule(
            cfg["questions"], roles, code, base, form == "rotate", direction == "back"
        )
        for form in ("fixed", "rotate")
        for direction in ("front", "back")
    }


def ask(cache, obs, cfg, rows, qs, arm):
    spec = {k: (None, v) for k, v in rows[0]["scores"].items()}
    results = []
    traces = []
    for i, (image, row) in enumerate(zip(obs, rows, strict=True)):
        check_time()
        state = local.state({"goal": cfg["goal"]}, image["asr"], image["frames"])
        answers, stamp = api.call(cache, state, image["frames"], qs)
        if list(answers) != list(qs):
            raise ValueError("Question order changed in prediction")
        results.append(dict(row, scores=pilot.combine(answers, spec), key=stamp["key"]))
        traces.append(stamp)
        if i % 50 == 0:
            print(arm, i + 1, "of", len(rows), "new calls", cache.added, flush=True)
    return dict(order=list(qs), rows=results, cost=trace_summary(traces))


def path(code, base, kind):
    return ROOT / base / code / kind


def run(code, base, kind, measure):
    check_time()
    cache = Cache(False)
    mod, _, obs, _ = story_choice.load(code, cache)
    origin = story_choice.ORIGINS[kind] / code
    cfg = read(origin / "inputs.json")
    rows = read(origin / "scores.json")["rows"]
    story_position.check_original(cache, obs, cfg, rows)
    root = path(code, base, kind)
    forms = layouts(cfg, list(rows[0]["scores"]), code, base)
    old_orders = read(story_position.ROOT / code / "inputs.json")["layouts"][kind]
    if base == "novel":
        first = read(path(code, "initial", kind) / "inputs.json")
        seen = list(old_orders.values()) + list(first["order"].values())
        if any(list(qs) in seen for qs in forms.values()):
            raise ValueError("Test layout has already been used")
        if not gate():
            raise ValueError("First experiment did not pass")
    proof = dict(
        protocol=file_digest(PROTOCOL),
        source=digest(rows),
        inputs=digest(cfg),
        observations=digest(obs),
        policy=file_digest(mod.__file__),
        code=code,
        kind=kind,
        base=base,
        order={k: list(qs) for k, qs in forms.items()},
    )
    save(root / "inputs.json", proof)
    plans = {}
    for arm, qs in forms.items():
        prior = base == "initial" and arm.startswith("fixed")
        cache.measure = bool(measure and not prior)
        result = ask(cache, obs, cfg, rows, qs, arm)
        if prior:
            prev = "old" if arm == "fixed_front" else "reversed"
            src = read(story_position.ROOT / code / (kind + "_" + prev + ".json"))
            if result != {k: src[k] for k in result}:
                raise ValueError("Did not reproduce control")
        plan = re.decide(mod, result["rows"])
        save(root / (arm + ".json"), dict(seal=digest(proof), **result))
        plans[arm] = dict(plan=plan, ans=digest(result))
    save(root / "plans.json", dict(seal=digest(proof), plans=plans))
    print(code, kind, "new calls", cache.added, flush=True)


def verified(code, base, kind):
    root = path(code, base, kind)
    inputs = read(root / "inputs.json")
    if (
        inputs["protocol"] != file_digest(PROTOCOL)
        or inputs["policy"] != file_digest(story_choice.TASKS[code].__file__)
        or (inputs["code"], inputs["kind"], inputs["base"]) != (code, kind, base)
    ):
        raise ValueError("Source or protocol drift")
    plans = read(root / "plans.json")
    if plans["seal"] != digest(inputs) or len(plans["plans"]) != 4:
        raise ValueError("Incomplete trial")
    answers = {}
    for arm, item in plans["plans"].items():
        doc = read(root / (arm + ".json"))
        if (
            doc.pop("seal") != plans["seal"]
            or item["ans"] != digest(doc)
            or doc["order"] != inputs["order"][arm]
        ):
            raise ValueError("Input corruption")
        answers[arm] = doc
    return plans, answers


def stability(answers, form):
    a, b = [answers[form + "_" + k]["rows"] for k in ("front", "back")]
    if any(any(x[k] != y[k] for k in ("start", "end", "asr")) for x, y in zip(a, b, strict=True)):
        raise ValueError("Changed candidate")
    details = story_position.changes(a, b)
    return dict(
        n=sum(v["n"] for v in details.values()),
        flips=sum(v["flips"] for v in details.values()),
        mae=mean(v["mae"] for v in details.values()),
        by_role=details,
    )


def gate():
    pairs = []
    for code in story_choice.TASKS:
        for kind in story_choice.ORIGINS:
            _, answers = verified(code, "initial", kind)
            a, b = [stability(answers, f)["flips"] for f in ("fixed", "rotate")]
            print(code, kind, a, b, flush=True)
            pairs.append(b < a)
    return any(pairs)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=["measure", "replay", "gate"])
    p.add_argument("base", choices=["initial", "novel"], nargs="?")
    p.add_argument("code", choices=story_choice.TASKS, nargs="?")
    p.add_argument("kind", choices=story_choice.ORIGINS, nargs="?")
    args = p.parse_args()
    if args.stage == "gate":
        print("proceed to novel layouts", gate())
    elif not args.kind:
        p.error("missing base, task or question source")
    else:
        run(args.code, args.base, args.kind, args.stage == "measure")
