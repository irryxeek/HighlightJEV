"""After both edit grids are frozen, measure evidence, bottlenecks and actual deliveries."""

import argparse
import math
from collections import defaultdict
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_bridge as job
from . import story_bridge_decide as decide
from . import story_bridge_pairs as pairs
from . import story_evidence, story_sense_facts
from .local_p01_arms import check_time


def measure(code, plan, marks, witnesses):
    counts = story_sense_facts.record(code, plan, marks)
    same = counts.get("chapter", {})
    items = counts["plot"] if code == "P08" else same["examples"]
    return dict(
        whole=items,
        counts=same.get("counts", [len(items)]),
        seconds=round(job.duration(plan), 6),
        pairs=pairs.presence(plan, witnesses),
        parts=same.get("parts", []),
        points=same.get("pairs", []),
    )


def diff(orig, new):
    delta = {}
    for k in ("whole", "parts", "points"):
        a, b = map(set, (orig[k], new[k]))
        if not a <= b:
            raise ValueError("Lost prior evidence")
        delta[k] = sorted(b - a)
    return dict(
        **delta,
        **pairs.changes(orig["pairs"], new["pairs"]),
        seconds=round(new["seconds"] - orig["seconds"], 6),
    )


def summarize(rows):
    return dict(
        n=len(rows),
        **{
            name: dict(
                n=sum(bool(row["diff"][name]) for row in rows),
                by_gap=sorted({row["gap"] for row in rows if row["diff"][name]}),
                unique=sorted({v for row in rows for v in row["diff"][name]}),
                by_source=sorted({row["option"] for row in rows if row["diff"][name]}, key=int),
            )
            for name in ("whole", "parts", "points", "restored", "added_tail", "new_pair")
        },
    )


def sensitivity(decisions):
    groups = defaultdict(list)
    for item in decisions.values():
        groups[item["option"]].append(item)
    out = {}
    for option, items in groups.items():
        if len(items) < 2:
            continue
        out[option] = dict(
            uses=len(items),
            spans={
                m: max(row["score"][m] for row in items) - min(row["score"][m] for row in items)
                for m in ("lift", "add", "value")
            },
            changes=[m for m in ("lift", "add", "value") if len({r["accept"][m] for r in items}) > 1],
        )
    return out


def review(code):
    check_time()
    doc, g = decide.frozen(code)
    marks = story_evidence.examples(code)
    witnesses = pairs.pairs(code)
    old = read(job.story_sense.ROOT / "edits" / code / "impact.json")
    if old["marks"] != digest(marks) or old["official"]:
        raise ValueError("Not the previously used evidence")
    results = {k: measure(code, p, marks, witnesses) for k, p in g["plans"].items()}
    for base, start in doc["starts"].items():
        if old["groups"][base] != story_sense_facts.record(code, start, marks):
            raise ValueError("Old baseline changed")
    options = {}
    for name, gap in doc["gaps"].items():
        base = gap["base"]
        for k in gap["pool"]:
            key = name + "@" + k
            plan = decide.insert(code, doc["starts"][base], gap, k, doc["legal"])
            after = measure(code, plan, marks, witnesses)
            options[key] = dict(
                gap=name,
                option=k,
                identity=job.story_replace.base.physical(plan),
                spoken=gap["spoken"],
                short=k in gap["short"],
                diff=diff(results[base], after),
            )
    if {k for k, item in options.items() if item["short"]} != set(g["decisions"]):
        raise ValueError("Mismatch between analytical and viewed edits")
    funnel = {
        k: summarize([v for v in options.values() if condition(v)])
        for k, condition in (
            ("all", lambda r: True),
            ("spoken", lambda r: r["spoken"]),
            ("short", lambda r: r["short"]),
        )
    }
    observed = {}
    for tag, key in g["choices"].items():
        base = next(b for b in doc["starts"] if tag.startswith(b + "_"))
        method = tag[len(base) + 1 :]
        change = diff(results[base], results[tag])
        if key is None:
            if results[tag] != results[base]:
                raise ValueError("Modified a direct cut")
        elif (
            options[key]["identity"] != job.story_replace.base.physical(g["plans"][tag])
            or change != options[key]["diff"]
        ):
            raise ValueError("Measured wrong footage")
        observed[tag] = dict(base=base, method=method, pick=key, diff=change)
    methods = {}
    for method in dict.fromkeys(v["method"] for v in observed.values()):
        subset = {k: v for k, v in observed.items() if v["method"] == method}
        accepted = [options[k] for k, v in g["decisions"].items() if v["accept"][method.removesuffix("_cap")]]
        if method.endswith("_cap"):
            accepted = [
                r
                for r in accepted
                if r["diff"]["seconds"]
                <= observed[doc["gaps"][r["gap"]]["base"] + "_lift"]["diff"]["seconds"] + 1e-6
            ]
        picks = [options[r["pick"]] for r in subset.values() if r["pick"]]
        methods[method] = dict(
            changed=len(picks),
            counts=[results[t]["counts"] for t in subset],
            seconds=round(sum(v["diff"]["seconds"] for v in subset.values()), 5),
            accepted=summarize(accepted),
            final=summarize(picks),
        )
    shifts = sensitivity(g["decisions"])
    out = dict(
        code=code,
        official=False,
        development=True,
        selection=digest(g),
        prior=digest(old),
        program=file_digest(__file__),
        references=[digest(marks), digest(witnesses)],
        cost=read(job.ROOT / code / "outputs.json")["cost"],
        results=results,
        observed=observed,
        options=options,
        stages=funnel,
        methods=methods,
        repeat=shifts,
    )
    save(job.ROOT / code / "review.json", out)
    print(
        code, "opportunities", [(k, v["n"], v["whole"]["n"], v["restored"]["n"]) for k, v in funnel.items()]
    )
    for m, row in methods.items():
        print(
            code,
            m,
            row["changed"],
            row["counts"],
            row["seconds"],
            row["final"]["whole"]["unique"],
            row["final"]["restored"]["unique"],
        )
    return out


def audit(code):
    folder, plans = decide.delivery(code)
    rec = read(folder / "movies.json")
    doc, g = decide.frozen(code)
    result = read(job.ROOT / code / "review.json")
    if result["selection"] != digest(g) or set(plans) != set(rec):
        raise ValueError("Selection changed")
    unique = {}
    for tag, p in plans.items():
        key = job.story_replace.base.physical(p)
        owner = unique.setdefault(key, tag)
        movie = rec[tag]
        if (
            movie["owner"] != owner
            or rec[owner] != movie
            or owner == tag
            and file_digest(movie["path"]) != movie["sha256"]
        ):
            raise ValueError("Delivery mismatch")
    target = folder / "unique"
    chosen = {k: plans[k] for k in unique.values()}
    save(target / "plans.json", dict(plans=chosen))
    save(target / "movies.json", {k: rec[k] for k in chosen})
    story_evidence.audit(target, code)
    evidence = read(target / "evidence.json")
    if evidence["plan"] != digest(chosen) or set(evidence["results"]) != set(chosen):
        raise ValueError("Changed plans")
    vids = []
    for tag, e in evidence["results"].items():
        info = e["physical"]
        ratio = info["video"]
        if not math.isclose(ratio["width"] / ratio["height"], 16 / 9, abs_tol=1e-4):
            raise ValueError("Wrong delivery ratio")
        if info["sha256"] != rec[tag]["sha256"] or info["word_intersections"]:
            raise ValueError("New spoken-word cut or different rendered file")
        if code == "P08" and e["evidence"]["complete"] != result["results"][tag]["whole"]:
            raise ValueError("Source coverage drift")
        if code == "P05" and info["card_max"] > 1e-2:
            raise ValueError("Sound on cards")
        vids.append(info)
    if len({r["sha256"] for r in vids}) != len(vids):
        raise ValueError("Duplicate file")
    checks = [t for item in vids for t in item["patches"]]
    valid = [t for t in checks if t["ncc"] is not None]
    stats = dict(
        settings=len(plans),
        different=len(vids),
        generated=sum(folder in Path(rec[t]["path"]).parents for t in chosen),
        checked=len(checks),
        valid=len(valid),
        min_ncc=min(t["ncc"] for t in valid),
        max_lag_ms=max(abs(t["lag_ms"]) for t in valid),
        words=0,
    )
    out = dict(
        code=code, summary=stats, report=digest(result), delivery=digest(rec), evidence=digest(evidence)
    )
    save(folder / "summary.json", out)
    print(code, stats)
    return out


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("mode", choices=("review", "audit"))
    cli.add_argument("--code", choices=job.CODES)
    args = cli.parse_args()
    for code in [args.code] if args.code else job.CODES:
        if args.mode == "review":
            review(code)
        else:
            audit(code)
