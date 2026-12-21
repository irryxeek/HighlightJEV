"""Separate role ranking from the other fixed decisions on the same P05/P08 candidates."""

import argparse
import math
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import brief_parse, brief_run, brief_salience, local, p05_edit, p08_edit, pilot, render
from .local_p01_arms import BASE, allow, check_time

DEST = BASE.parent / "jev_frontiercut_recheck_20261220/story"
PROTOCOL = Path(__file__).with_name("story_protocol_1220.md")
TASKS = {"P05": p05_edit, "P08": p08_edit}
ORIGINS = {"manual": pilot.ROOT, "auto": brief_parse.OUT}
SINGLE = {
    "keep": (
        "Given the complete editing brief and its limited running time, should the editor include this excerpt in the final video?",
        dict(
            yes="Keep it. The excerpt itself contributes material needed for this specific edit.",
            no="Omit it. The excerpt adds little to this task or is unsuitable as presented.",
            unclear="I cannot determine whether to include this excerpt.",
        ),
    )
}


def load(code, cache):
    if code not in TASKS:
        raise ValueError("Unsupported task")
    base = ORIGINS["auto"] / code
    old = read(base / "inputs.json")
    mod, source, _, obs, seal, _ = brief_run.prepare(code, cache)
    if seal != old or len(obs) != {"P05": 95, "P08": 186}[code]:
        raise ValueError("Changed candidate manifest")
    for origin in ORIGINS.values():
        folder = origin / code
        inputs = read(folder / "inputs.json")
        answers = read(folder / "scores.json")
        cut = read(folder / "plan.json")
        if (
            digest(inputs) != answers["seal"]
            or cut["seal"] != answers["seal"]
            or digest(answers["rows"]) != cut["decisions"]
            or cut["policy"] != file_digest(mod.__file__)
            or mod.pick(answers["rows"]) != cut["plan"]
        ):
            raise ValueError("Changed source decisions")
    return mod, source, obs, seal


def salience(code, obs, cache):
    # Verify the original cache for every item in read-only mode.
    folder = brief_parse.OUT / "salience" / code
    prior = read(folder / "scores.json")
    if (
        prior["observations"] != digest(obs)
        or prior["model"] != cache.model
        or prior["query"] != brief_salience.QUERY
        or prior["goal"] != brief_salience.GOAL
    ):
        raise ValueError("Incompatible highlight control")
    values = []
    for i, (o, row) in enumerate(zip(obs, prior["rows"], strict=True)):
        req = {
            "state": local.state({"goal": prior["goal"]}, o["asr"], o["frames"]),
            "questions": prior["query"],
        }
        key = digest([cache.tag, req, [f["sha256"] for f in o["frames"]]])
        raw = read(folder / "raw" / f"{key}.json")
        if (
            row["key"] != key
            or row["index"] != i
            or raw["data"]["key"] != key
            or digest(raw["data"]) != raw["sha"]
            or brief_salience.expectation(raw["data"]["answer"]) != row["score"]
        ):
            raise ValueError("Salience record mismatch")
        values.append(row["score"])
    return values


def value(code, answer):
    allow(answer)
    if code == "P05":
        return answer["yes"]
    if code == "P08":
        return answer["yes"] - max(answer["no"], answer["unclear"])
    raise ValueError("Bad code")


def transplant(code, rows, ranking):
    """Each field keeps its own empirical distribution; only assign ranks by a common signal."""
    roles = (
        tuple(p05_edit.TOPICS)
        if code == "P05"
        else tuple(k for k in p08_edit.questions() if k not in ("story", "playable"))
    )
    if not rows or len(rows) != len(ranking) or any(not math.isfinite(f) for f in ranking):
        raise ValueError("Incomplete ordering")
    ranks = sorted(range(len(rows)), key=lambda i: (-ranking[i], i))
    out = [dict(row, scores=dict(row["scores"])) for row in rows]
    sources = {}
    for role in roles:
        ordered = sorted(range(len(rows)), key=lambda i: (-value(code, rows[i]["scores"][role]), i))
        indices = [None] * len(rows)
        for target, src in zip(ranks, ordered, strict=True):
            out[target]["scores"][role] = rows[src]["scores"][role]
            indices[target] = src
        sources[role] = indices
    return out, sources


def run(code, cache):
    check_time()
    mod, source, obs, seal = load(code, cache)
    controls = salience(code, obs, cache)
    raw = (source.parent.parent.parent / "instruction.md").read_text().strip()
    qs = pilot.tasks(SINGLE)
    folder = DEST / code
    proof = dict(
        meta=seal["meta"],
        observations=digest(obs),
        question=qs,
        model=cache.model,
        raw=raw,
        protocol=file_digest(PROTOCOL),
        salience=digest(controls),
        prior={k: file_digest(p / code / "scores.json") for k, p in ORIGINS.items()},
    )
    save(folder / "inputs.json", proof)
    rows, traces = [], []
    for i, o in enumerate(obs):
        check_time()
        state = local.state({"goal": raw}, o["asr"], o["frames"])
        ans, tr = api.call(cache, state, o["frames"], qs)
        traces.append(tr)
        rows.append(dict(index=i, key=tr["key"], probabilities=pilot.combine(ans, SINGLE)["keep"]))
        if i % 50 == 0:
            print(code, i + 1, cache.added, flush=True)
    cost = trace_summary(traces)
    save(folder / "direct.json", dict(inputs=digest(proof), rows=rows, cost=cost))
    print(code, cost, flush=True)
    recipes = {k: read(p / code / "plan.json")["plan"] for k, p in ORIGINS.items()}
    old = read(pilot.ROOT / code / "scores.json")["rows"]
    permutations = {}
    for label, ranking in (
        ("salience", controls),
        ("single", [value(code, r["probabilities"]) for r in rows]),
    ):
        mapped, permutations[label] = transplant(code, old, ranking)
        recipes[label] = mod.pick(mapped)
    save(
        folder / "plans.json",
        dict(
            inputs=digest(proof),
            direct=digest(rows),
            permutations=permutations,
            plans=recipes,
            note="Counterfactual role margins are permuted for ranking only, not predictions.",
        ),
    )
    for k, p in recipes.items():
        print(code, k, len(p["cuts"]), round(sum(b - a for a, b in p["cuts"]), 3), flush=True)
    return source, recipes


def export(code, source, plans, folder, *, reuse=()):
    """Physical cut-list equivalence also requires identical interview chapter cards and chapter boundaries."""
    check_time()
    refs = {key: root / code for key, root in ORIGINS.items()}
    archived = {}
    for previous in reuse:
        records = read(previous / "movies.json")
        for key, original in read(previous / "plans.json")["plans"].items():
            archived[digest(original)] = Path(records[key]["path"])
    seen, receipts = {}, {}
    for name, plan in plans.items():
        check_time()
        h = digest(
            [
                plan["cuts"],
                [(ch["id"], ch["title"], ch["cuts"]) for ch in plan.get("chapters", [])],
                plan.get("card_seconds"),
            ]
        )
        owner = seen.setdefault(h, name)
        if owner != name:
            receipts[name] = receipts[owner]
            continue
        movie = archived.get(digest(plan), refs.get(name, folder / "movies" / name) / "submission/result.mp4")
        if (name in refs or digest(plan) in archived) and not movie.is_file():
            raise FileNotFoundError(movie)
        if code == "P05":
            result = p05_edit.export(source, plan, movie)
        else:
            result = render.render(source, plan["cuts"], movie)
        receipts[name] = dict(
            owner=owner, path=str(movie), duration=result["duration"], sha256=result["output_sha256"]
        )
        print("verified", code, name, result["duration"], flush=True)
    save(folder / "movies.json", receipts)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("measure", "replay", "export"))
    p.add_argument("--tasks", nargs="+", choices=TASKS, default=list(TASKS))
    args = p.parse_args()
    cache = Cache(args.mode == "measure")
    for code in args.tasks:
        source, plans = run(code, cache)
        if args.mode == "export":
            export(code, source, plans, DEST / code)
