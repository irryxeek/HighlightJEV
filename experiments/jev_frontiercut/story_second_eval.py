"""Post-lock P08 diagnosis. Neither alternatives nor accepted edits can depend on the plot marks."""

import argparse
from collections import Counter
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_evidence
from . import story_factors_eval as evaluation
from . import story_replace as task
from . import story_replace_eval as first
from . import story_second as job
from . import story_second_decide as decide
from . import story_sense_decide as make


def evaluate(g):
    if read(job.ROOT / "plans.json") != g or digest(g) != read(decide.DELIVERY / "plans.json")["grid"]:
        raise ValueError("Lock edits first")
    marks = story_evidence.examples(job.CODE)
    original = task.locked(job.CODE)
    prior = read(job.PREVIOUS / "impact.json")
    if prior["marks"] != digest(marks) or prior["seal"] != g["previous"]:
        raise ValueError("Baseline or marks changed")
    rows = task.base.sources(job.CODE)[0]
    baseline = {k: evaluation.metrics(job.CODE, p, marks) for k, p in original["starts"].items()}
    result = {key: evaluation.metrics(job.CODE, p, marks) for key, p in g["plans"].items()}
    obs = read(job.ROOT / "observed.json")
    old = read(job.PREVIOUS / "observed.json")
    combined = {**old["traces"], **obs["traces"]}
    costs = job.trace_summary(list(combined.values()))
    proposed = {}
    for key, x in g["proposals"].items():
        r = original["slots"][x["slot"]]
        clips = rows[r["arm"]]
        name = r["base"]
        plan = task.replace(clips, original["starts"][name], x["index"], x["alternative"])
        score = evaluation.metrics(job.CODE, plan, marks)
        effect = first.diff(baseline[name], score)
        if x["rank"] == 1 and effect != prior["available"][x["slot"]]["difference"]:
            raise ValueError("Drift in original effect")
        proposed[key] = dict(
            position=x["index"] + 1,
            rank=x["rank"],
            base=name,
            before=task.interval(clips, r["original"]),
            after=task.interval(clips, x["alternative"]),
            summary=score,
            effect=effect,
        )
    effects = {}
    for key, v in result.items():
        prefix = key.rsplit("_", 2)[0]
        k = g["changes"][key]
        effects[key] = first.diff(baseline[prefix], v)
        if k is not None and effects[key] != proposed[k]["effect"]:
            raise ValueError("Mismatched switch")
        if k is None and v != baseline[prefix]:
            raise ValueError("Unexpected change")
    stats = {}
    for policy in decide.POLICIES:
        proposals = {
            k: v
            for k, v in g["proposals"].items()
            if v["rank"] in decide.include(policy, v["slot"] + "@2" in proposed)
        }
        methods = {}
        for m in make.METHODS:
            tags = [b + "_" + m + "_" + policy for b in baseline]
            accepted = {k: y["responses"][m]["decision"] for k, y in proposals.items()}
            wins = {}
            for k, r in proposals.items():
                if proposed[k]["effect"]["change"] != "improved":
                    continue
                pick = g["changes"][r["base"] + "_" + m + "_" + policy]
                wins[k] = (
                    "applied" if k == pick else "priority" if accepted[k] == "alternate" else accepted[k]
                )
            picks = [g["changes"][t] for t in tags]
            methods[m] = dict(
                counts=dict(Counter(accepted.values())),
                edits=picks,
                affected=dict(Counter(effects[t]["change"] for t in tags if g["changes"][t])),
                coverage=[result[t]["whole"] for t in tags],
                wins=wins,
            )
        potential = len({g["proposals"][k]["slot"] for k in methods["gain"]["wins"]})
        expected = read(job.PREVIOUS / "opportunity.json")["depths"]
        if (
            policy != "second"
            and potential != expected["first" if policy == "first" else "two"]["plot"]["positions"]
        ):
            raise ValueError("Lost a previously identified opportunity")
        stats[policy] = dict(pairs=len(proposals), positions=potential, methods=methods)
        print(policy, "comparisons", len(proposals), "potential", potential)
        for m, r in methods.items():
            print(m, r["counts"], r["edits"], r["coverage"], dict(Counter(r["wins"].values())))
    out = dict(
        development=True,
        official=False,
        program=file_digest(__file__),
        seal=digest(g),
        reference=digest(marks),
        proposals=proposed,
        effects=effects,
        summary=stats,
        starting=baseline,
        results=result,
        cost=dict(first=old["cost"], second=obs["cost"], combined=costs),
    )
    save(job.ROOT / "review.json", out)
    return out


def audit(g, result):
    delivery = decide.DELIVERY
    movies = read(delivery / "movies.json")
    if movies.keys() != g["plans"].keys() or result["seal"] != digest(g):
        raise ValueError("Render set mismatch")
    variants = {}
    summary = {}
    for tag, plan in g["plans"].items():
        key = task.base.physical(plan)
        movie = movies[tag]
        if variants.setdefault(key, tag) != movie["owner"] or movie != movies[movie["owner"]]:
            raise ValueError("Changed ownership")
        if movie["owner"] == tag and file_digest(movie["path"]) != movie["sha256"]:
            raise ValueError("Changed file")
        summary[tag] = dict(
            path=movie["path"], edit=g["changes"][tag], points=result["results"][tag]["whole"]
        )
    audited = delivery / "unique"
    chosen = {k: g["plans"][k] for k in variants.values()}
    save(audited / "plans.json", dict(plans=chosen))
    save(audited / "movies.json", {k: movies[k] for k in chosen})
    story_evidence.audit(audited, job.CODE)
    evidence = read(audited / "evidence.json")
    if digest(chosen) != evidence["plan"] or {m["sha256"] for m in movies.values()} != {
        r["physical"]["sha256"] for r in evidence["results"].values()
    }:
        raise ValueError("Changed evidence")
    for tag in chosen:
        if result["results"][tag]["hits"] != evidence["results"][tag]["evidence"]["complete"]:
            raise ValueError("Changed coverage")
    clips = [r["physical"] for r in evidence["results"].values()]
    patches = [p for clip in clips for p in clip["patches"]]
    valid = [p for p in patches if p["ncc"] is not None]
    info = dict(
        verified=len(chosen),
        variants=len(movies),
        new=sum(delivery in Path(movies[k]["path"]).parents for k in chosen),
        matched=len(valid),
        checked=len(patches),
        min_correlation=min(p["ncc"] for p in valid),
        lag_ms=max(abs(p["lag_ms"]) for p in valid),
        words=sum(len(p["word_intersections"]) for p in clips),
    )
    print(info)
    save(
        delivery / "summary.json",
        dict(stats=info, results=digest(result), evidence=digest(evidence), variants=summary),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("review", "render", "audit"))
    args = cli.parse_args()
    g = decide.grid()
    results = evaluate(g)
    if args.mode == "render":
        decide.export(g)
    if args.mode != "review":
        audit(g, results)
