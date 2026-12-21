"""Present both contexts and the exact selected options, with source times shown only for review."""

import json
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_restore as job
from . import story_watch


def pack(code):
    folder = job.ROOT / code
    choices = read(folder / "choices.json")
    audit = read(folder / "audit.json")
    raw = job.axes.unseal(folder / "record.json")
    obs = job.inputs(code)
    if (
        audit["official"]
        or choices["source"] != digest(raw)
        or audit["grid"] != digest(choices)
        or raw["proof"]["observations"] != digest(obs)
        or raw["costs"] != audit["costs"]
    ):
        raise ValueError("Unverified ordering experiment")
    media = story_watch.images(code, obs[: len(choices["decisions"]) * 3])
    blocks = [
        dict(start=b["start"], end=b["end"], words=b["asr"]["inside"], images=b["images"]) for b in media
    ]
    return dict(
        blocks=blocks,
        choices=choices["decisions"],
        raw=raw["records"],
        actual=audit["targets"],
        methods=audit["methods"],
    )


def main():
    bundle = {code: pack(code) for code in job.axes.task.prev.CODES}
    bundle["questions"] = job.QUESTIONS
    html = Path(__file__).with_suffix(".html").read_text()
    theme = (
        Path(__file__)
        .with_name("story_link_view.html")
        .read_text()
        .split("<style>", 1)[1]
        .split("</style>", 1)[0]
    )
    data = json.dumps(bundle, ensure_ascii=True, separators=(",", ":"), allow_nan=False).replace(
        "<", "\\u003c"
    )
    page = html.replace("__THEME__", theme).replace("__DATA__", data)
    dest = story_watch.DEST / "story_restore.html"
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(page)
    tmp.replace(dest)
    print(dest, file_digest(dest), len(page))


if __name__ == "__main__":
    main()
