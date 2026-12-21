"""Build a self-contained local viewer with separate removal decisions and identical-pair checks."""

import json
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_axes_view as before
from . import story_delta as job
from . import story_delta_decide as decide


def pack(code):
    data = before.pack(code)
    _, raw = decide.prepared(code)
    folder = job.ROOT / code
    grid = read(folder / "plans.json")
    impact = read(folder / "impact.json")
    delivery = folder / "delivery"
    movies = read(delivery / "movies.json")
    proof = read(delivery / "summary.json")
    if (
        impact["official"]
        or impact["previous"] != digest(read(before.job.ROOT / code / "impact.json"))
        or impact["seal"] != digest(grid)
        or grid["record"] != digest(raw)
        or read(delivery / "plans.json")["grid"] != digest(grid)
        or proof["manifest"] != digest(movies)
        or proof["audit"] != digest(read(delivery / "evidence.json"))
    ):
        raise ValueError("Unverified viewer inputs")
    for tag, r in movies.items():
        if file_digest(r["path"]) != r["sha256"]:
            raise ValueError("Changed file")
        data["clips"][tag] = dict(
            uri=Path(r["path"]).as_uri(),
            seconds=r["duration"],
            whole=impact["results"][tag]["whole"],
            change=grid["changed"][tag],
        )
    changes = []
    for key, slot in data["slots"].items():
        slot["raw"] = raw["records"][key]
        slot["decisions"] = {
            m: grid["decisions"][slot["base"] + "_" + m][key]["decision"] for m in decide.METHODS
        }
        if key in grid["changed"].values():
            changes.append(key)
    data.update(changes=changes, checks=impact["checks"])
    return data


def main():
    info = {code: pack(code) for code in job.task.prev.CODES}
    info["questions"] = job.STEMS
    out = before.prev.watch.DEST / "story_delta.html"
    template = Path(__file__).with_suffix(".html").read_text()
    css = (
        Path(__file__)
        .with_name("story_link_view.html")
        .read_text()
        .split("<style>", 1)[1]
        .split("</style>", 1)[0]
    )
    shared = Path(before.prev.__file__).with_suffix(".html").read_text()
    names = shared[shared.index("const arms=") : shared.index("const labels=")]
    functions = shared[shared.index("function block(") : shared.index("function scores(")]
    raw = json.dumps(info, ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    page = (
        template.replace("__THEME__", css).replace("__COMMON__", names + functions).replace("__DATA__", raw)
    )
    temp = out.with_suffix(".tmp")
    temp.write_text(page)
    temp.replace(out)
    print(out, file_digest(out), len(page))


if __name__ == "__main__":
    main()
