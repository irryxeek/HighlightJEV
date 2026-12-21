"""Keep questions and options fixed, rearrange readouts; inspect the resulting EDLs separately."""

import argparse
from pathlib import Path
from statistics import mean

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local, p01_attribution, pilot
from . import story_choice as choice
from .local_p01_arms import check_time

ROOT = choice.DEST.parent / "story_position"
PROTOCOL = Path(__file__).with_name("story_position_1220.md")
ARMS = ("old", "reversed", "grouped")


def arrange(qs, roles, style):
    order = [k + str(i) for i in range(3) for k in roles]
    if list(qs) != order or len(roles) != len(set(roles)):
        raise ValueError("Expected three complete cycles")
    if style == "reversed":
        order = [k + str(i) for i in range(3) for k in reversed(roles)]
    elif style == "grouped":
        order = [k + str(i) for k in roles for i in range(3)]
    elif style != "old":
        raise ValueError("Unknown layout")
    return {k: qs[k] for k in order}


def check_original(cache, obs, cfg, rows):
    if (
        cfg["model"] != cache.model
        or list(cfg["questions"]) != cfg["order"]
        or [list(v["criteria"]) for v in cfg["questions"].values()] != cfg["options"]
        or digest(obs) != cfg["observations"]
    ):
        raise ValueError("Changed original inputs")
    for item, row in zip(obs, rows, strict=True):
        frames = item["frames"]
        state = local.state({"goal": cfg["goal"]}, item["asr"], frames)
        sig = api.request_key(cache.tag, state, frames, cfg["questions"])
        if len(frames) != 8 or sig != row["key"] or not (api.ROOT / "raw" / (sig + ".json")).is_file():
            raise ValueError("Old request cannot be reused")


def one(cache, obs, source, config, layout):
    spec = {name: (None, answers) for name, answers in source[0]["scores"].items()}
    qs = arrange(config["questions"], list(spec), layout)
    results = []
    tr = []
    for i, (frame, row) in enumerate(zip(obs, source, strict=True)):
        check_time()
        state = local.state({"goal": config["goal"]}, frame["asr"], frame["frames"])
        ans, stamp = api.call(cache, state, frame["frames"], qs)
        if list(ans) != list(qs):
            raise ValueError("Question identifier sequence drift")
        scores = pilot.combine(ans, spec)
        if layout == "old" and (stamp["key"] != row["key"] or scores != row["scores"]):
            raise ValueError("Did not reproduce old decisions")
        results.append(dict(row, scores=scores, key=stamp["key"]))
        tr.append(stamp)
        if i % 50 == 0:
            print(layout, i + 1, "of", len(obs), "new", cache.added, flush=True)
    return dict(order=list(qs), rows=results, cost=trace_summary(tr))


def collect(code, measure):
    check_time()
    root = ROOT / code
    cache = Cache(measure)
    mod, _, obs, _ = choice.load(code, cache)
    data = read(choice.DEST / code / "plans.json")["plans"]
    jobs = {}
    for version, base in choice.ORIGINS.items():
        folder = base / code
        cfg = read(folder / "inputs.json")
        source = read(folder / "scores.json")["rows"]
        check_original(cache, obs, cfg, source)
        jobs[version] = (source, cfg)
    lock = dict(
        protocol=file_digest(PROTOCOL),
        jobs=digest(jobs),
        observations=digest(obs),
        policy=file_digest(mod.__file__),
        layouts={
            v: {k: list(arrange(c["questions"], list(s[0]["scores"]), k)) for k in ARMS}
            for v, (s, c) in jobs.items()
        },
    )
    save(root / "inputs.json", lock)
    plans = {}
    for k in ARMS:
        for v, (source, cfg) in jobs.items():
            run = one(cache, obs, source, cfg, k)
            tag = v + "_" + k
            save(root / (tag + ".json"), dict(seal=digest(lock), **run))
            try:
                result = mod.pick(run["rows"])
            except ValueError as exc:
                if str(exc) not in (
                    "No eligible three-chapter plan in the requested duration",
                    "No feasible 180-300 second story. Inspect coverage and source quality.",
                ):
                    raise
                result = None
            if k == "old" and result != data[v]:
                raise ValueError("Did not reproduce original edits")
            plans[tag] = dict(answers=digest(run), plan=result)
            print(code, tag, "same cuts", bool(result and result["cuts"] == data[v]["cuts"]), flush=True)
    save(root / "plans.json", dict(inputs=digest(lock), plans=plans))
    print("new model calls", cache.added, flush=True)


def changes(orig, new):
    per_role = {}
    for t in orig[0]["scores"]:
        pairs = [(a["scores"][t], b["scores"][t]) for a, b in zip(orig, new, strict=True)]
        per_role[t] = dict(
            n=len(pairs),
            mae=mean(abs(p["yes"] - q["yes"]) for p, q in pairs),
            delta=mean(q["yes"] - p["yes"] for p, q in pairs),
            flips=sum(p01_attribution.verdict(p) != p01_attribution.verdict(q) for p, q in pairs),
        )
    return per_role


def audit(code):
    from . import story_evidence, story_order

    check_time()
    root = ROOT / code
    src = read(root / "plans.json")
    inputs = read(root / "inputs.json")
    if src["inputs"] != digest(inputs) or inputs["protocol"] != file_digest(PROTOCOL):
        raise ValueError("Changed protocol")
    examples = story_evidence.examples(code)
    report = {}
    old = {}
    for tag, entry in src["plans"].items():
        v, layout = tag.split("_")
        answers = read(root / (tag + ".json"))
        if (
            answers.pop("seal") != src["inputs"]
            or digest(answers) != entry["answers"]
            or inputs["layouts"][v][layout] != answers["order"]
        ):
            raise ValueError("Archive mismatch")
        if layout == "old":
            old[v] = answers["rows"]
        base = src["plans"][v + "_old"]["plan"]
        metrics = story_order.inspect_plan(code, base, entry["plan"], examples)
        details = changes(old[v], answers["rows"])
        flips = sum(x["flips"] for x in details.values())
        print(code, tag, metrics, flips, round(mean(x["mae"] for x in details.values()), 4))
        report[tag] = dict(change=details, metrics=metrics)
    save(
        root / "diagnosis.json",
        dict(official=False, scope="EDL only", plans=digest(src), examples=digest(examples), results=report),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("code", choices=["P05", "P08"])
    cli.add_argument("action", choices=["measure", "replay", "audit"])
    args = cli.parse_args()
    if args.action == "audit":
        audit(args.code)
    else:
        collect(args.code, args.action == "measure")
