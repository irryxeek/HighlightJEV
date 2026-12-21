"""Trace each possible recovery through proposal, acceptance and selection. Read-only, no re-ranking for delivery."""

from collections import Counter, defaultdict
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_bridge as job
from . import story_bridge_decide as decide

PROTOCOL = Path(__file__).with_name("story_bridge_rank_1221.md")
SEQUENCE = ("unspoken", "not_sent", "not_supported", "no_gain", "another", "kept")


def reason(key, r, scored, pick):
    if not r["spoken"]:
        return "unspoken"
    if not r["short"]:
        return "not_sent"
    d = scored[key]
    if d["after"] <= 0:
        return "not_supported"
    if d["after"] <= d["before"]:
        return "no_gain"
    return "kept" if key == pick else "another"


def trace(candidates, decisions, pick, kind):
    paths = defaultdict(dict)
    for k, r in candidates.items():
        for label in r["diff"][kind]:
            paths[label][k] = reason(k, r, decisions, pick)
    return {
        name: dict(ways=values, last=max(values.values(), key=SEQUENCE.index))
        for name, values in paths.items()
    }


def best(cases, score):
    return max(cases, key=lambda k: (score(cases[k]), -int(cases[k]["option"])), default=None)


def diagnostics(local, pick):
    positive = {k: v for k, v in local.items() if v["after"] > 0}
    out = dict(post=best(positive, lambda v: v["after"]), next=best(local, lambda v: -v["distance"]))
    if pick is None:
        return out
    per_gap = {k: v for k, v in local.items() if v["gap"] == local[pick]["gap"]}
    post = best(per_gap, lambda v: v["after"])
    if post != pick and abs(local[post]["after"] - local[pick]["after"]) > 1e-10:
        raise ValueError("Inconsistent subtraction inside a gap")
    out.update(
        gap_post=post,
        gap_highlight=best(per_gap, lambda v: v["score"]["highlight"]),
        gap_next=best(per_gap, lambda v: -v["distance"]),
    )
    return out


def run(code):
    header, g = decide.frozen(code)
    review = read(job.ROOT / code / "review.json")
    if review["selection"] != digest(g) or review["official"]:
        raise ValueError("Wrong analysis")
    kinds = ["whole", "restored"] + (["parts", "points"] if code == "P05" else [])
    summaries = {kind: Counter() for kind in kinds}
    result = {}
    for base in header["starts"]:
        candidates = {k: r for k, r in review["options"].items() if header["gaps"][r["gap"]]["base"] == base}
        yes = {
            k: dict(
                g["decisions"][k],
                distance=header["gaps"][r["gap"]]["right"][0] - header["legal"][r["option"]]["interval"][1],
            )
            for k, r in candidates.items()
            if r["short"]
        }
        chosen = g["choices"][base + "_lift"]
        picks = diagnostics(yes, chosen)
        picks.update({k[len(base) + 1 :]: v for k, v in g["choices"].items() if k.startswith(base + "_")})
        bound = candidates[chosen]["diff"]["seconds"] if chosen else 0
        matches = [k for k in yes if candidates[k]["diff"]["seconds"] <= bound + 1e-7]
        steps = {kind: trace(candidates, yes, chosen, kind) for kind in kinds}
        for kind in kinds:
            summaries[kind].update(v["last"] for v in steps[kind].values())
            if sorted(k for k, v in steps[kind].items() if v["last"] == "kept") != sorted(
                review["observed"][base + "_lift"]["diff"][kind]
            ):
                raise ValueError("No agreement with actual edit")
        cap = {kind: dict(Counter(str(len(candidates[k]["diff"][kind])) for k in matches)) for kind in kinds}
        result[base] = dict(
            picks=picks,
            paths=steps,
            bounded=cap,
            seconds=bound,
            cap_count=len(matches),
            selected={
                m: dict(
                    counts={kind: len(candidates[key]["diff"][kind]) for kind in kinds},
                    distance=yes[key]["distance"],
                    diff=candidates[key]["diff"],
                )
                if key
                else None
                for m, key in picks.items()
            },
        )
    out = dict(
        records=result,
        steps={k: dict(v) for k, v in summaries.items()},
        program=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        reference=digest(review),
        development=True,
        official=False,
    )
    save(job.ROOT / code / "progression.json", out)
    print(code, out["steps"])
    for k, v in result.items():
        print(k, [(key, v["picks"].get(key)) for key in ("lift", "post", "add", "highlight", "gap_next")])
    return out


if __name__ == "__main__":
    for code in job.CODES:
        run(code)
