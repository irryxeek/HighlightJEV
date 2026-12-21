"""Local P08 decision sheet. Show positions not selected as well as the cuts that reached the movie."""

import json
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_replace_view as previous
from . import story_second as job
from . import story_second_decide as decide
from . import story_sense_decide as make


def collect():
    change = read(job.ROOT / "plans.json")
    results = read(job.ROOT / "review.json")
    info = read(decide.DELIVERY / "summary.json")
    start = make.task.locked(job.CODE)
    inputs = [read(p / "input.json")["slots"] for p in (job.PREVIOUS, job.ROOT)]
    obs = [read(p / "observed.json") for p in (job.PREVIOUS, job.ROOT)]
    prior = read(job.PREVIOUS / "plans.json")
    if (
        digest(change) != results["seal"]
        or results["official"]
        or digest(results) != info["results"]
        or change["previous"] != digest(prior)
        or prior["record"] != digest(obs[0])
        or change["record"] != digest(obs[1])
    ):
        raise ValueError("Unsealed inputs")
    assigned = read(decide.DELIVERY / "movies.json")
    baseline = read(make.task.ROOT / job.CODE / "movies.json")
    movies = {}
    verified = {}
    for name, m in {**assigned, **{k: baseline[k] for k in start["starts"]}}.items():
        path = Path(m["path"])
        if path not in verified:
            verified[path] = file_digest(path)
        if m["sha256"] != verified[path]:
            raise ValueError("Changed media")
        if name in baseline:
            value = results["starting"][name]
        else:
            value = results["results"][name]
        movies[name] = dict(
            uri=path.as_uri(),
            duration=m["duration"],
            change=change["changes"].get(name),
            score=value["whole"],
        )
    slots = {}
    for k, v in inputs[0].items():
        x = start["slots"][k]
        slots[k] = dict(
            base=x["base"],
            position=x["index"] + 1,
            goal=x["goal"],
            context={name: v["parts"][name] for name in ("before", "after", "original")},
            alternatives=[],
        )
        for rank in decide.include("both", k in inputs[1]):
            tag = k + "@" + str(rank)
            data = inputs[rank - 1][k]
            if any(data["parts"][name] != s for name, s in slots[k]["context"].items()):
                raise ValueError("Not a matched position")
            slots[k]["alternatives"].append(
                dict(
                    id=tag,
                    excerpt=data["parts"]["alternate"],
                    missing=data["missing"],
                    proposal=results["proposals"][tag],
                    responses=change["proposals"][tag]["responses"],
                    answers=[r["answers"] for r in obs[rank - 1]["records"][k]],
                )
            )
    if len(movies) != 64 or len(slots) != 31 or sum(len(x["alternatives"]) for x in slots.values()) != 58:
        raise ValueError("Partial page")
    return dict(
        movies=movies,
        slots=slots,
        starts=list(start["starts"]),
        methods=list(make.METHODS),
        questions=job.job.STEMS,
    )


def main():
    job.check_time()
    folder = Path(__file__).parent
    tpl = Path(__file__).with_suffix(".html").read_text()
    css = (folder / "story_link_view.html").read_text().split("<style>", 1)[1].split("</style>", 1)[0]
    source = (folder / "story_replace_view.html").read_text()
    common = (
        source[source.index("const $=id") : source.index("const names=")]
        + source[source.index("const arms=") : source.index("const labels=")]
    )
    js = json.dumps(collect(), ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    page = tpl.replace("__THEME__", css).replace("__COMMON__", common).replace("__DATA__", js)
    out = previous.watch.DEST / "story_second.html"
    tmp = out.with_suffix(".tmp")
    tmp.write_text(page)
    tmp.replace(out)
    print(out, out.stat().st_size, file_digest(out))


if __name__ == "__main__":
    main()
