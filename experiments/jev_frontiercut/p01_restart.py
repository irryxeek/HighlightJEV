"""Evaluate one visible possession decision on the same native five-second basketball candidates."""

import argparse
import time
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_equal as eq
from . import p01_lead as flank
from . import pilot
from .story_context import check_resource, verify_device

ROOT = eq.ROOT.parent / "restart"
PROTOCOL = Path(__file__).with_name("p01_restart_1221.md")
QUESTIONS = {
    "result": eq.rev.SPEC,
    "restart": {
        "outcome": (
            "Follow the particular live field-goal release in TARGET through the next possession. How does that attempt end? Do not credit a later putback to an earlier miss. An inbound by itself also occurs after a stoppage.",
            dict(
                yes="The ball goes in for a valid goal, or play clearly restarts with an opponent's end-line throw-in after this made basket.",
                no="The attempt misses, leads to a contested rebound or another shot, is waved off, or there is no live field-goal release in TARGET.",
                unclear="The ball or the reason for the restart cannot be followed reliably for this attempt.",
            ),
        )
    },
}
VIEWS = ("core", "trail", "away")


def union_groups(banks):
    groups = {
        name: [i for i, r in enumerate(rows) if min(eq.margin(r[q]) for q in ("live", "rim")) > 0]
        for name, rows in banks.items()
    }
    ids = sorted(set().union(*groups.values()))
    if len(ids) < 2:
        raise ValueError("Need at least two different possessions")
    partners = {str(n): ids[(i + len(ids) // 2) % len(ids)] for i, n in enumerate(ids)}
    if any(abs(int(i) - j) < 3 for i, j in partners.items()):
        raise ValueError("Near donor may depict the same possession")
    return groups, partners


def present(obs, i, view, donor):
    if view in {"core", "trail"}:
        return flank.observe(obs, i, view)
    if view != "away" or abs(i - donor) < 3 or not 0 < donor < len(obs) - 1:
        raise ValueError("Invalid foreign restart")
    state, frames = flank.observe(obs, i, "trail")
    fields = [c for c in state["messages"][0]["content"] if c["type"] == "image_url"]
    if len(fields) != 15 or frames[:10] != obs[i]["frames"]:
        raise ValueError("Changed target sequence")
    tail = obs[donor + 1]["frames"][:5]
    if len(tail) != 5:
        raise ValueError("Wrong after-frame budget")
    for cell, frame in zip(fields[10:], tail, strict=True):
        cell["image_url"]["url"] = frame["path"]
    return state, frames[:10] + tail


def prepare():
    check_resource()
    source, obs, scores, seal = eq.replay()
    master = read(eq.ROOT / "plans.json")
    if master["scores"] != scores or master["source"] != seal:
        raise ValueError("Old baseline drift")
    banks = {k: [r["scores"] for r in read(path / "scores.json")["rows"]] for k, path in eq.rev.ROOTS.items()}
    groups, donors = union_groups(banks)
    if len(obs) != 726 or {k: len(v) for k, v in groups.items()} != {"manual": 111, "auto": 23}:
        raise ValueError("Different candidate set")
    tasks = {key: pilot.tasks(q) for key, q in QUESTIONS.items()}
    prior = read(flank.ROOT / "answers.json")
    meta = dict(
        source=file_digest(source),
        base=digest(master),
        obs=digest(obs),
        banks=digest(banks),
        protocol=file_digest(PROTOCOL),
        implementation=file_digest(__file__),
        groups=groups,
        donors=donors,
        tasks=tasks,
        cache=digest(prior),
        model=Cache(False).model,
    )
    save(ROOT / "inputs.json", meta)
    print(
        "budgets",
        {k: len(v) for k, v in groups.items()},
        "distinct",
        len(donors),
        "prior",
        len(prior["table"]),
        flush=True,
    )
    return source, obs, banks, meta, prior


def collect(obs, meta, prior, measure):
    check_resource()
    if measure:
        verify_device()
    cache = Cache(measure)
    runs = {}
    last = time.monotonic()
    for family, spec in QUESTIONS.items():
        for view in VIEWS:
            key = family + "_" + view
            traces = []
            table = {}
            reuse = 0
            for n, (idx, donor) in enumerate(meta["donors"].items()):
                eq.arms.check_time()
                if time.monotonic() - last > 6:
                    check_resource()
                    last = time.monotonic()
                state, frames = present(obs, int(idx), view, donor)
                qs = meta["tasks"][family]
                ans, stamp = api.call(cache, state, frames, qs)
                probs = pilot.combine(ans, spec)["outcome"]
                eq.margin(probs)
                if family == "result" and view != "away" and idx in prior["table"]:
                    saved = prior["table"][idx][view]
                    if saved["key"] != stamp["key"] or saved["p"] != probs:
                        raise ValueError("Unexpected previous outcome")
                    reuse += 1
                traces.append(stamp)
                table[idx] = dict(key=stamp["key"], p=probs)
                if n % 50 == 0:
                    print(key, n + 1, len(meta["donors"]), "added", cache.added, flush=True)
            runs[key] = dict(table=table, cost=trace_summary(traces), prior=reuse)
    if cache.added > 804 or not measure and cache.added:
        raise ValueError("Budget violation")
    data = dict(inputs=digest(meta), runs=runs)
    save(ROOT / "answers.json", data)
    print("new forwards", cache.added, flush=True)
    return data


def rescore(rows, active, table):
    active = set(active)
    if not active <= set(map(int, table)):
        raise ValueError("Missing outcomes")
    scores = []
    for i, row in enumerate(rows):
        made = table[str(i)]["p"] if i in active else row["made"]
        scores.append(min(eq.margin(made), eq.margin(row["rim"]), eq.margin(row["live"])))
    return scores


def select(obs, banks, meta, answers):
    check_resource()
    if answers["inputs"] != digest(meta):
        raise ValueError("Stale replay")
    known = eq.p01_budget.previous()
    for root in (eq.p01_budget.ROOT, eq.ROOT):
        for tag, p in read(root / "plans.json")["plans"].items():
            known.setdefault(digest(p["cuts"]), [root.name, tag])
    master = read(eq.ROOT / "plans.json")
    scores = {}
    plans = {}
    details = {}
    aliases = {}
    for source, bank in banks.items():
        if rescore(bank, [], {}) != master["scores"][source + "_three"]:
            raise ValueError("Wrong starting margin")
        for arm, r in answers["runs"].items():
            kind = source + "_" + arm
            scores[kind] = rescore(bank, meta["groups"][source], r["table"])
            for k in eq.BUDGETS:
                tag = kind + "_" + str(k)
                recipe, diag = eq.choose(obs, scores[kind], k)
                h = digest(recipe["cuts"])
                if h in known:
                    aliases[tag] = known[h]
                else:
                    plans[tag] = recipe
                    known[h] = [ROOT.name, tag]
                details[tag] = dict(signature=h, **diag)
    output = dict(answers=digest(answers), scores=scores, plans=plans, aliases=aliases, details=details)
    save(ROOT / "plans.json", output)
    print("new movies", len(plans), "reused", len(aliases), flush=True)
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "measure", "replay", "export"])
    opt = parser.parse_args()
    source, obs, banks, meta, prior = prepare()
    if opt.action != "prepare":
        if opt.action == "export":
            answers = read(ROOT / "answers.json")
        else:
            answers = collect(obs, meta, prior, opt.action == "measure")
        picked = select(obs, banks, meta, answers)
        if opt.action == "export" and picked["plans"]:
            eq.rev.export(source, picked["plans"], ROOT, workers=2)
