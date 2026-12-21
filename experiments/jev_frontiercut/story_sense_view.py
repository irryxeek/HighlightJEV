"""Offline review of the semantic control task and every proposed on-timeline exchange."""

import json
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_replace_view as base
from . import story_sense as job
from . import story_sense_control as control
from . import story_sense_cut as cut
from . import story_sense_decide as make


def controls():
    cases = read(control.ROOT / "results.json")
    movement = read(control.ROOT / "movement.json")
    source = control.material()
    if cases["answers"] != digest(read(control.ROOT / "answers.json")) or movement["source"] != digest(cases):
        raise ValueError("Control archive changed")
    groups = {}
    for k, j in source.items():
        for swap in range(2):
            tag = f"{k}-{swap}"
            a, b = (cases["rows"][tag + f"-{i}"] for i in range(2))
            if a["choices"] != b["choices"] or a["choices"] != [x[swap]["quote"] for x in j["pair"]]:
                raise ValueError("Displayed alternatives changed")
            if any(t["retained"] != [j["pair"][i][1 - swap]["quote"]] for i, t in enumerate([a, b])):
                raise ValueError("Displayed context changed")
            groups[tag] = dict(
                goal=j["goal"],
                rows=[a, b],
                times=[x[swap]["seconds"] for x in j["pair"]],
                context=[x[1 - swap]["seconds"] for x in j["pair"]],
                move={m: movement["methods"][m]["cases"][tag] for m in job.STEMS},
            )
    return dict(groups=groups, summary=cases["strict"])


def pack(code):
    folder = cut.ROOT / code
    grid = read(folder / "plans.json")
    impact = read(folder / "impact.json")
    data = read(folder / "observed.json")
    header = read(folder / "input.json")
    delivery, plans = make.delivery(code, grid)
    receipt = read(delivery / "movies.json")
    info = read(delivery / "summary.json")
    if (
        impact["official"]
        or impact["seal"] != digest(grid)
        or grid["record"] != digest(data)
        or data["inputs"] != digest(header)
        or header["model_questions"] != job.questions()
        or info["manifest"] != digest(receipt)
        or set(plans) != set(receipt)
    ):
        raise ValueError("Changed results")
    old = base.pack(code)
    slots = {}
    for key, x in old["slots"].items():
        texts = {name: old["blocks"][ref]["speech"] for name, ref in x["parts"].items()}
        if (
            texts != header["slots"][key]["parts"]
            or x["evidence"]["difference"] != impact["available"][key]["difference"]
        ):
            raise ValueError("Mismatch between displayed and submitted words or reference")
        base_key = x["base"]
        slots[key] = dict(
            base=base_key,
            index=x["index"],
            goal=x["goal"],
            parts=x["parts"],
            decisions={m: grid["decisions"][base_key + "_" + m][key] for m in make.METHODS},
            outcomes=impact["available"][key],
            probs=[e["answers"] for e in data["records"][key]],
        )
    clips = {}
    for tag, value in impact["groups"].items():
        if tag in receipt:
            movie = receipt[tag]
            if file_digest(movie["path"]) != movie["sha256"]:
                raise ValueError("Missing or changed video")
            url = Path(movie["path"]).as_uri()
            duration = movie["duration"]
        else:
            url = old["clips"][tag]["uri"]
            duration = old["clips"][tag]["seconds"]
        clips[tag] = dict(uri=url, seconds=duration, measured=value, change=grid["changed"].get(tag))
    return dict(
        starts=old["starts"],
        blocks=old["blocks"],
        media=old["media"],
        clips=clips,
        slots=slots,
        brief=(make.task.base.pilot.DATA / f"tasks/en/{code}-0001/instruction.md").read_text().strip(),
    )


def write(data):
    template = Path(__file__).with_suffix(".html").read_text()
    shared = Path(base.__file__).with_suffix(".html").read_text()
    css = (
        Path(base.__file__)
        .with_name("story_link_view.html")
        .read_text()
        .split("<style>", 1)[1]
        .split("</style>", 1)[0]
    )
    common = (
        shared[shared.index("const $=id") : shared.index("const names=")]
        + shared[shared.index("const arms=") : shared.index("const labels=")]
        + shared[shared.index("function block(") : shared.index("function showOrder(")]
    )
    payload = json.dumps(data, allow_nan=False, ensure_ascii=True, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    return template.replace("__THEME__", css).replace("__COMMON__", common).replace("__DATA__", payload)


def main():
    base.check_time()
    out = base.watch.DEST / "story_sense.html"
    data = dict(questions=job.STEMS, control=controls(), films={c: pack(c) for c in cut.CODES})
    tmp = out.with_suffix(".tmp")
    tmp.write_text(write(data))
    tmp.replace(out)
    print(out, out.stat().st_size, file_digest(out))


if __name__ == "__main__":
    main()
