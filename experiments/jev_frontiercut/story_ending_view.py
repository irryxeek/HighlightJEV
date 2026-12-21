"""Assemble an offline, private edit inspector. Shows actual frame sets and checked playback."""
import argparse
import math
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from .story_keep_eval import CODE, DELIVERY, FOLDER, job, keep, assess
from .story_watch import thumbnail
from .p01_restart_view import emit

DEST = job.ROOT.parent / "viewer" / "story_ending.html"
TEMPLATE = Path(__file__).with_name("story_ending_view.html")
SHORTHAND = {"protected": "guard", "slack": "slack", "stable": "both"}


def get_scores(mode):
    if mode in ("short", "long"):
        data = read(job.ctx.ROOT / CODE / ("manual_" + mode + ".json"))
    else:
        repo = job.scope.grid.JOBS[mode].ROOT
        data = read(repo / CODE / "answers.json")["runs"]["manual"]
    return [row["scores"]["ending"] for row in data["rows"]]


def receipts(folder, report):
    summary = read(folder / "summary.json")
    reels = read(folder / "movies.json")
    if summary["report"] != digest(report) or summary["delivery"] != digest(reels):
        raise ValueError("Review not produced from this export")
    for key, receipt in reels.items():
        if key == receipt["owner"]:
            job.ctx.check_resource()
            if file_digest(Path(receipt["path"])) != receipt["sha256"]:
                raise ValueError("Exported film is different")
    return reels


def present(edit, row, clip, probability):
    last = edit["beats"][-1]["index"]
    if last != row["which"] or abs(edit["duration"] - clip["duration"]) > .08:
        raise ValueError("Wrong ending or playback time")
    if not math.isclose(sum(probability.values()), 1, abs_tol=1e-5):
        raise ValueError("Unnormalized probabilities")
    return dict(beats=[b["index"] for b in edit["beats"]], cuts=edit["cuts"], last=last,
                seen=row["plot"], shared=row["overlap"]["seconds"], duration=clip["duration"],
                probability=probability, movie=Path(clip["path"]).as_uri(),
                position=round(edit["duration"] - edit["cuts"][-1][1] + edit["cuts"][-1][0], 4))


def assemble(with_variants):
    old = job.frozen()
    prior = read(job.ROOT / CODE / "comparison.json")
    reels = receipts(job.ROOT / CODE / "delivery", prior)
    if prior["proof"]["protocol"] != digest(old):
        raise ValueError("Changed input")
    if with_variants:
        new = keep.frozen()
        next_report = read(FOLDER / "comparison.json")
        if next_report["proof"] != dict(protocol=digest(new), prior=digest(prior)):
            raise ValueError("Changed retained edits")
        variants = receipts(DELIVERY, next_report)

    witnesses = assess.story_evidence.examples(CODE)
    if prior["proof"]["references"] != digest(witnesses):
        raise ValueError("Changed evidence")
    _, observations, _, _ = job.ctx.prepare(CODE)
    rows = read(job.ctx.ROOT / CODE / "inputs.json")["rows"]
    frames = read(job.ctx.pilot.ROOT / CODE / "frames.json")["sets"]
    if not len(frames) == len(rows) == len(observations) == 186:
        raise ValueError("Incompatible candidate sources")

    records = {}
    ids = set()
    for mode, grid in old.items():
        entry = grid["240"]
        probabilities = get_scores(mode)
        films = {}
        for policy, edit in entry["plans"].items():
            tag = mode + "_" + policy
            film = prior["results"][tag]
            films[policy] = present(edit, film, reels[tag], probabilities[film["which"]])
        if with_variants:
            for rule in keep.POLICIES:
                for sub, tag in SHORTHAND.items():
                    plan = new[mode]["240"][rule][sub]["edit"]
                    key = "_".join([mode, rule, sub])
                    film = next_report["results"][key]
                    films[rule + "_" + tag] = present(
                        plan, film, variants[key], probabilities[film["which"]]
                    )
        for rec in films.values():
            ids.update(rec["beats"])
        options = {}
        for s, x in entry["options"].items():
            idx = int(s)
            options[s] = dict(rank=x["rank"], yes=probabilities[idx]["yes"],
                              before=x["earlier"], final=x["closing"], total=x["objective"])
            ids.add(idx)
        if len(options) != 46:
            raise ValueError("Expected central budget")
        records[mode] = dict(films=films, options=options)

    source = {}
    for num, idx in enumerate(sorted(ids)):
        if num % 15 == 0:
            job.ctx.check_resource()
        obs = observations[idx]
        pictures = []
        for frame in frames[idx]:
            if file_digest(Path(frame["path"])) != frame["sha256"]:
                raise ValueError("Changed official-pilot frame")
            pictures.append([frame["pts"], thumbnail(frame)])
        source[idx] = dict(begin=obs["start"], end=obs["end"], pictures=pictures,
                           quote=rows[idx]["quoted"]["short"]["inside"])
    return dict(records=records, sources=source, references=witnesses, modes=list(records),
                length=observations[-1]["end"], roles=job.base.slots(CODE),
                source=job.ctx.pilot.inputs(CODE)[0].as_uri())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--initial", action="store_true")
    args = p.parse_args()
    data = assemble(not args.initial)
    print(len(data["sources"]), "clips", len(data["records"]["brief"]["films"]), "strategies")
    if TEMPLATE.is_file():
        emit(TEMPLATE, DEST, data)
    else:
        from sv_joint_visible.replay import save
        save(DEST.parent / "data" / "story_end_base.json", data)
