"""Read-only viewer for the sealed question-pair experiment, with embedded source thumbnails."""

import json
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_axes as job
from . import story_axes_decide as decide
from . import story_replace_view as prev


def pack(code):
    folder = job.ROOT / code
    delivery = folder / "delivery"
    data = prev.pack(code)
    grid = read(folder / "plans.json")
    report = read(folder / "impact.json")
    exports = read(delivery / "movies.json")
    proof = read(delivery / "summary.json")
    if (
        report["official"]
        or report["seal"] != digest(grid)
        or report["old_impact"] != digest(read(job.task.ROOT / code / "impact.json"))
        or read(delivery / "plans.json")["grid"] != digest(grid)
        or proof["manifest"] != digest(exports)
        or proof["audit"] != digest(read(delivery / "evidence.json"))
    ):
        raise ValueError("Viewer inputs changed")
    for tag, movie in exports.items():
        if file_digest(movie["path"]) != movie["sha256"]:
            raise ValueError("Missing or altered film")
        data["clips"][tag] = dict(
            uri=Path(movie["path"]).as_uri(),
            seconds=movie["duration"],
            whole=report["results"][tag]["whole"],
            change=grid["changed"][tag],
        )
    for key, slot in data["slots"].items():
        slot["raw"] = grid["votes"][key]
        slot["decisions"] = {
            kind: grid["decisions"][slot["base"] + "_" + kind][key]["decision"] for kind in decide.METHODS
        }
    data.update(changed=grid["changed"], disputed=report["disputed"])
    return data


def main():
    info = {code: pack(code) for code in job.task.prev.CODES}
    info["questions"] = {**job.ask.QUESTIONS, **job.STEMS}
    html = Path(__file__).with_suffix(".html").read_text()
    theme = (
        Path(__file__)
        .with_name("story_link_view.html")
        .read_text()
        .split("<style>", 1)[1]
        .split("</style>", 1)[0]
    )
    # Reuse the same block and score rendering logic for comparable option colors and order.
    template = Path(prev.__file__).with_suffix(".html").read_text()
    functions = template[template.index("function block(") : template.index("function display()")]
    names = template[template.index("const arms=") : template.index("const labels=")]
    raw = json.dumps(info, ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    page = html.replace("__THEME__", theme).replace("__COMMON__", names + functions).replace("__DATA__", raw)
    out = prev.watch.DEST / "story_axes.html"
    tmp = out.with_suffix(".tmp")
    tmp.write_text(page)
    tmp.replace(out)
    print(out, file_digest(out), len(page))


if __name__ == "__main__":
    main()
