"""Build the 40 transcript-only exchange plans before scoring either development task."""

import argparse
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_replace as task
from . import story_replace_decide as original
from . import story_sense as job
from . import story_sense_cut as cut
from .local_p01_arms import check_time

METHODS = (*job.STEMS, "distinct", "longer")
CANDIDATES = ("original", "alternate")
# Only those receipt sets already present before this study. Match physical edits, not arm names.
ARCHIVES = (
    "story_delta/{}/delivery",
    "story_delta/{}/delivery/reuse",
    "story_link/verified/{}/delivery",
    "story_link/release/{}/delivery",
    "story/{}",
    "allocation/{}",
    "join/{}",
    "boundary/{}",
)


def rules(parts):
    ctx = [parts[k] for k in ("before", "after") if k in parts]
    texts = [parts[k] for k in CANDIDATES]
    if not ctx or any(not job.tokens(t) for t in ctx + texts):
        raise ValueError("Missing text must retain original")
    picked = job.baseline(ctx, texts)
    vocab = set(job.tokens(" ".join(ctx)))
    words = [job.tokens(t) for t in texts]
    scores = {
        "distinct": [-len(set(w) & vocab) / len(set(w) | vocab) for w in words],
        "longer": [len(w) for w in words],
    }
    return {k: dict(pick=picked[k], margin=abs(a - b), values=[a, b]) for k, (a, b) in scores.items()}


def decide(item, pair, method):
    if method not in METHODS:
        raise ValueError("Unknown method")
    missing = [k for k, t in item["parts"].items() if not job.tokens(t)]
    if sorted(missing) != sorted(item["missing"]):
        raise ValueError("Bad transcript guard")
    if missing:
        return dict(decision="missing", margin=0, missing=missing)
    if len(pair) != 2 or pair[0]["key"] == pair[1]["key"]:
        raise ValueError("Need both distinct candidate orders")
    if method in job.STEMS:
        answers = [a["answers"] for a in pair]
        record = job.verdict(answers, method)
        record["relative"] = job.verdict(answers, method, True)
    else:
        record = rules(item["parts"])[method]
    choice = record["pick"]
    return dict(decision=CANDIDATES[choice] if type(choice) is int else choice, **record)


def select(code):
    check_time()
    doc = task.locked(code)
    obs = cut.verified(code)
    folder = cut.ROOT / code
    header = read(folder / "input.json")
    if (
        header["prior"] != digest(doc)
        or obs["inputs"] != digest(header)
        or obs["records"].keys() != header["slots"].keys()
    ):
        raise ValueError("Changed alternatives")
    rows = task.base.sources(code)[0]
    plans = dict(doc["starts"])
    changed, decisions = {}, {}
    for base, start in doc["starts"].items():
        for method in METHODS:
            tag = base + "_" + method
            local = {
                k: dict(index=doc["slots"][k]["index"], **decide(header["slots"][k], pair, method))
                for k, pair in obs["records"].items()
                if doc["slots"][k]["base"] == base
            }
            pick = original.strongest(local)
            if pick is None:
                plans[tag] = start
            else:
                slot = doc["slots"][pick]
                plans[tag] = task.replace(rows[slot["arm"]], start, slot["index"], slot["alternate"])
            changed[tag] = pick
            decisions[tag] = local
    if len(plans) != 24 or sum(map(len, decisions.values())) != len(obs["records"]) * len(METHODS):
        raise ValueError("Missing substitutions")
    result = dict(
        code=code,
        implementation=file_digest(__file__),
        record=digest(obs),
        plans=plans,
        changed=changed,
        decisions=decisions,
    )
    save(folder / "plans.json", result)
    print(code, len(changed), "variants", sum(v is not None for v in changed.values()), "applied")
    return result


def lock_both():
    grids = {code: select(code) for code in cut.CODES}
    save(cut.ROOT / "locked.json", {code: digest(grid) for code, grid in grids.items()})
    return grids


def delivery(code, grid):
    if read(cut.ROOT / "locked.json")[code] != digest(grid):
        raise ValueError("Only locked plans can be rendered")
    folder = cut.ROOT / code / "delivery"
    subset = {k: v for k, v in grid["plans"].items() if k in grid["changed"]}
    save(folder / "plans.json", dict(code=code, grid=digest(grid), plans=subset))
    return folder, subset


def archive(code, folder, requested):
    plans, movies = {}, {}
    wanted = {task.base.physical(p) for p in requested.values()}
    sources = ARCHIVES + (("beats/{}", "panel/{}", "cues/{}") if code == "P05" else ())
    for source in sources:
        root = job.ROOT.parent / source.format(code)
        for info in read(root / "movies.json").values():
            if not info:
                continue
            path = Path(info["path"])
            meta = read(path.with_suffix(".mp4.json"))
            prior = meta["plan"] if code == "P05" else dict(cuts=meta["cuts"])
            key = task.base.physical(prior)
            if key not in wanted or key in movies:
                continue
            if not (info["sha256"] == meta["output_sha256"] == file_digest(path)):
                raise ValueError("Archived video changed")
            plans[key] = prior
            movies[key] = info
    index = folder / "reuse"
    save(index / "plans.json", dict(plans=plans))
    save(index / "movies.json", movies)
    return index, plans


def export(code, grid):
    folder, plans = delivery(code, grid)
    index, prior = archive(code, folder, plans)
    requested = {k: prior.get(task.base.physical(p), p) for k, p in plans.items()}
    print(code, len(set(map(task.base.physical, plans.values())) - prior.keys()), "new movies", flush=True)
    task.base.story_choice.export(code, task.base.pilot.inputs(code)[0], requested, folder, reuse=[index])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=("select", "export"))
    args = cli.parse_args()
    locked = lock_both()
    if args.mode == "export":
        for code, grid in locked.items():
            export(code, grid)
