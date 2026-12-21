"""Local A/B playback inspector. Show the actual options and the sole edit executed per film."""

import json
from pathlib import Path

from sv_jev_direct.run import Cache

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_replace as trial
from . import story_replace_ask as ask
from . import story_watch as watch
from .local_p01_arms import check_time


def pack(code):
    check_time()
    doc = trial.locked(code)
    folder = trial.ROOT / code
    study = read(folder / "impact.json")
    plots = read(folder / "plans.json")
    rec = read(folder / "record.json")
    if (
        study["official"]
        or study["seal"] != digest(plots)
        or plots["record"] != rec["seal"]
        or rec["proof"]["proposals"] != digest(doc)
    ):
        raise ValueError("Mismatched edit report")
    _, _, obs, _ = trial.base.story_choice.load(code, Cache(False))
    if rec["proof"]["observations"] != digest(obs):
        raise ValueError("Different source")
    media = watch.images(code, obs)
    all_images = {
        frame["path"]: shown
        for item, clip in zip(obs, media, strict=True)
        for frame, shown in zip(item["frames"], clip["images"], strict=True)
    }
    used = {}
    blocks = {}
    slots = {}
    for key, item in doc["slots"].items():
        if not item["alternate"]:
            continue
        parts = {}
        for name in ("before", "after", "original", "alternate"):
            ids = item[name]
            if not ids:
                continue
            ref = "-".join(map(str, ids))
            parts[name] = ref
            if ref not in blocks:
                speech, frames = ask.block(obs, ids)
                links = []
                for f in frames:
                    used[f["path"]] = all_images[f["path"]]
                    links.append([f["path"], round(f["pts"], 3)])
                blocks[ref] = dict(speech=speech, frames=links, interval=trial.interval(obs, ids))
        decisions = {kind: plots["decisions"][f"{item['base']}_{kind}"][key] for kind in ask.QUESTIONS}
        slots[key] = dict(
            base=item["base"],
            index=item["index"],
            goal=item["goal"],
            parts=parts,
            decisions=decisions,
            evidence=study["available"][key],
            raw=rec["records"][key],
        )
    movies = read(folder / "movies.json")
    if read(folder / "evidence.json")["plan"] != digest(plots["plans"]):
        raise ValueError("Mismatched inspection report")
    refs = {}
    for tag, m in movies.items():
        if file_digest(m["path"]) != m["sha256"]:
            raise ValueError("Changed media")
        refs[tag] = dict(
            uri=Path(m["path"]).as_uri(),
            seconds=m["duration"],
            whole=study["results"][tag]["whole"],
            change=plots["changed"].get(tag),
        )
    return dict(
        starts=list(doc["starts"]),
        media=used,
        blocks=blocks,
        slots=slots,
        clips=refs,
        notes={
            k: dict(decisions=v["decisions"], directions=v["directions"]) for k, v in study["stats"].items()
        },
    )


def main():
    info = {code: pack(code) for code in trial.prev.CODES}
    info["questions"] = ask.QUESTIONS
    html = Path(__file__).with_suffix(".html").read_text()
    theme = (
        Path(__file__)
        .with_name("story_link_view.html")
        .read_text()
        .split("<style>", 1)[1]
        .split("</style>", 1)[0]
    )
    data = json.dumps(info, ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    page = html.replace("__THEME__", theme).replace("__DATA__", data)
    dest = watch.DEST / "story_exchange.html"
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(page)
    tmp.replace(dest)
    print(dest, file_digest(dest), len(page))


if __name__ == "__main__":
    main()
