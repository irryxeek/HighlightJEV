"""Complete three-choice permutations using cached reversals when available."""

import argparse
from itertools import permutations
from statistics import mean

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position.api import request_key
from sv_joint_visible.probes import check_answers
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.direct import question

from . import briefs, local, roles

ORDERS = {"no": ("ynu", "uny"), "yes": ("nyu", "uyn"), "unclear": ("yun", "nuy")}
LABEL = dict(y="yes", n="no", u="unclear")


def targets(name):
    if name == "ride":
        qs = briefs.tasks(briefs.BRIEFS[name])
        return {k: qs[k + "_0"] for k in ["part0", "original"]}
    return {"part" + str(roles.ATTRIBUTION[name][0]): roles.queries(name)["target_0"]}


def additions(name):
    q = {}
    for k, orig in targets(name).items():
        for middle in ["yes", "unclear"] if name == "ride" else ["unclear"]:
            for i, order in enumerate(ORDERS[middle]):
                opts = {LABEL[a]: orig["criteria"][LABEL[a]] for a in order}
                q[f"{k}{middle}_{i}"] = question(orig["instructions"], opts)
    return q


def vote(p):
    return dict(p=p, supported=p["yes"] > max(p["no"], p["unclear"]))


def combine(scores):
    if set(scores) != set(ORDERS):
        raise ValueError("Three distinct middle options required")
    return vote({k: mean(x["p"][k] for x in scores.values()) for k in ORDERS})


def verify(name, req):
    previous = [briefs.tasks(briefs.BRIEFS[name])] if name == "ride" else [roles.queries(name)]
    for ref in targets(name).values():
        presentations = []
        for group in [*previous, req]:
            for q in group.values():
                if q["instructions"] == ref["instructions"]:
                    presentations.append(tuple(q["criteria"].values()))
        if sorted(presentations) != sorted(permutations(ref["criteria"].values())):
            raise ValueError("Did not cover six distinct presentations")


def prior(name, cache, state, images, signature):
    qs = briefs.tasks(briefs.BRIEFS[name]) if name == "ride" else roles.queries(name)
    if signature != request_key(cache.tag, state, images, qs):
        raise ValueError("Wrong cache identity")
    raw = read(local.ROOT / "raw" / (signature + ".json"))
    data = raw["output"]
    if digest(data) != raw["sha256"] or data["signature"] != signature or data["questions"] != qs:
        raise ValueError("Corrupt")
    check_answers({"state": state, "questions": qs}, data["answers"])
    return briefs.combine(data["answers"])


def run(cache, name):
    base = local.ROOT / name
    brief = briefs.BRIEFS[name]
    clips, inputs = local.observations(local.DATA / (brief["source"] + ".mp4"), brief, base)
    old = read(base / "decisions.json")
    seal = read(local.HERE / (name + "_local_v2.json"))
    if digest(old) != seal["decisions"] or inputs != seal["inputs"]:
        raise ValueError("Changed inputs")
    refs = old if name == "ride" else read(base / "attribution.json")
    if name != "ride" and digest(refs) != read(local.HERE / (name + "_attributed.json"))["control"]:
        raise ValueError("Wrong control")
    qs = additions(name)
    verify(name, qs)
    records = []
    traces = []
    layouts = {k: [] for k in [*ORDERS, "all"]}
    for x, r, c in zip(clips, old, refs, strict=True):
        obs = local.state(brief, x["asr"], x["frames"])
        before = prior(name, cache, obs, x["frames"], c["key"])
        ans, tr = local.ask(cache, obs, x["frames"], qs)
        traces.append(tr)
        scores = {}
        for k in targets(name):
            if name == "ride":
                p = before[k]
                y = ans[k + "yes"]
            else:
                p = before["target"]
                other = before["other"]["p"]
                y = dict(p=dict(yes=other["no"], no=other["yes"], unclear=other["unclear"]))
            mid = {"no": vote(p["p"]), "yes": vote(y["p"]), "unclear": vote(ans[k + "unclear"]["p"])}
            scores[k] = {**mid, "all": combine(mid)}
        for cond, lst in layouts.items():
            lst.append(dict(r, verdict={**r["verdict"], **{k: s[cond] for k, s in scores.items()}}))
        records.append(dict(scores=scores, key=tr["key"], parent=c["key"]))
    plans = {k: briefs.plan(rows, brief) for k, rows in layouts.items()}
    original = (
        seal["arms"]["structured"]
        if name == "ride"
        else read(local.HERE / (name + "_attributed.json"))["plan"]
    )
    if plans["no"]["cuts"] != original["cuts"]:
        raise ValueError("Reference edit mismatch")
    summary = {}
    for k in targets(name):
        scores = [x["scores"][k] for x in records]
        diffs = [
            max(x[t]["p"]["yes"] for t in ORDERS) - min(x[t]["p"]["yes"] for t in ORDERS) for x in scores
        ]
        summary[k] = dict(
            n=len(scores),
            flips=sum(len({x[t]["supported"] for t in ORDERS}) > 1 for x in scores),
            max_span=max(diffs),
            mean_span=mean(diffs),
            positive={t: sum(x[t]["supported"] for x in scores) for t in layouts},
        )
    save(base / "permutations.json", records)
    save(
        local.HERE / (name + "_permutation.json"),
        dict(
            local_only=True,
            code=file_digest(__file__),
            protocol=file_digest(local.HERE / "permute.md"),
            parent=digest(refs),
            data=digest(records),
            summary=summary,
            plans=plans,
            cost=trace_summary(traces),
        ),
    )
    print(name, summary, "new", cache.added, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--measure", action="store_true")
    a = p.parse_args()
    cache = Cache(a.measure)
    for name in ["interview", "ceremony", "ride"]:
        run(cache, name)
