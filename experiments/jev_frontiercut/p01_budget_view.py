"""Inspect identical source instants across a fixed-cost set of real P01 edits."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_budget as job
from . import p01_watch as watch
from .p01_budget_eval import ARMS

LABELS = {
    "uncut": "未裁短",
    "locator": "原定位",
    "one": "每端最多一块",
    "two": "每端最多两块",
    "uniform": "均匀裁短",
    "locator_shift": "原定位错位",
    "one_shift": "一块错位",
    "two_shift": "两块错位",
}


def prepare():
    job.check_time()
    doc = read(job.ROOT / "comparison.json")
    grid = job.build()
    if doc["source"] != digest(grid) or doc["official"]:
        raise ValueError("Unverified cut assessment")
    source, _, _, meta = job.pilot.inputs("P01")
    subjects = list(watch.events("P01"))
    refs = {r["id"]: r for r in read(watch.BASE / "reference/strict.json")["events"]}
    unique = {}

    def frame(path, sha, t):
        if t is None:
            return None
        k = digest([sha, t])[:24]
        val = (path, sha, t)
        if unique.setdefault(k, val) != val:
            raise ValueError("Source collision")
        return dict(t=t, img=k)

    for sub in subjects:
        sub["side"] = refs[sub["key"]]["side"]
        sub["frames"] = [frame(source, meta["source"], t) for t in watch.probes(sub)]
    banks = {}
    for bank, cohort in doc["methods"].items():
        edits = {}
        for method, info in cohort["arms"].items():
            folder, suffix = ARMS[method]
            tag = bank + suffix
            cuts, scores, events, movie, sha, uri = watch.records(folder, tag)
            if (
                sha != info["sha"]
                or scores != info["results"]["strict"]
                or events != info["strict_events"]
                or cuts != info["edl"]
            ):
                raise ValueError("Unexpected data")
            line = watch.timeline(cuts)
            entries = {}
            for sub in subjects:
                key = sub["key"]
                x = events[key]
                if x["source_window"] != [sub["a"], sub["center"], sub["b"]]:
                    raise ValueError("Time drift")
                entries[key] = dict(
                    ok=key in scores["passed"],
                    coverage=x["phase_coverage"],
                    match=x["source_span"],
                    spans=watch.sections(line, sub["a"], sub["b"]),
                    frames=[frame(movie, sha, watch.point(line, t)) for t in watch.probes(sub)],
                )
            edits[method] = dict(
                label=LABELS[method],
                file=uri,
                seconds=info["seconds"],
                passed=len(scores["passed"]),
                score=scores["score"],
                info=entries,
                cuts=cuts,
            )
        banks[bank] = dict(label=watch.BANKS[bank], edits=edits, allocation=grid["details"][bank]["versions"])
    print("Distinct previews", len(unique), flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        images = dict(zip(unique, pool.map(lambda v: watch.preview(*v), unique.values()), strict=True))
    return dict(banks=banks, events=subjects, source=source.as_uri(), images=images)


def main():
    data = json.dumps(prepare(), ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    template = Path(__file__).with_suffix(".html").read_text()
    common = Path(watch.__file__).with_suffix(".html").read_text()
    theme = common.split("<style>", 1)[1].split("</style>", 1)[0]
    js = common[common.index("const data=JSON.parse") : common.index("const label={trim")]
    out = watch.DEST / "p01_budget.html"
    text = template.replace("__THEME__", theme).replace("__HELPERS__", js).replace("__REPORT__", data)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(text)
    tmp.chmod(0o600)
    tmp.replace(out)
    print(out, file_digest(out), len(text))


if __name__ == "__main__":
    main()
