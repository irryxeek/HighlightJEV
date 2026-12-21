"""Local inspection only. Match each timestamp, thumbnail and transcript to the CPU probe."""

import json
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_copy as probe
from . import story_copy_eval as audit
from . import story_replace_view as base


def pack(code):
    root = probe.ROOT / code
    raw = probe.delta.story_axes.unseal(root / "record.json")
    result = read(root / "check.json")
    original = probe.delta.task.locked(code)
    if (
        result != audit.review(raw)
        or raw["proof"]["prior"] != digest(original)
        or raw["proof"]["positions"] != probe.samples(code, original)
    ):
        raise ValueError("Changed review or control position")
    data = base.pack(code)
    slots = {}
    refs = set()
    for side, entry in result["groups"].items():
        key = entry["key"]
        item = data["slots"][key]
        parts = item["parts"]
        versions = {}
        for v, doc in raw["records"][side].items():
            shown = dict(parts)
            if v != "actual":
                shown[side] = parts[v]
            observed = {}
            for name, ref in shown.items():
                block = data["blocks"][ref]
                refs.add(ref)
                observed[name] = dict(
                    words=digest(block["speech"]), frames=[file_digest(p) for p, _ in block["frames"]]
                )
            if observed != doc["material"]:
                raise ValueError("Displayed media differs from original request")
            versions[v] = dict(
                parts=shown, preference=entry["answers"][v], responses=[r["scores"] for r in doc["responses"]]
            )
        slots[side] = dict(base=item["base"], number=item["index"] + 1, goal=item["goal"], versions=versions)
    blocks = {k: data["blocks"][k] for k in sorted(refs)}
    frames = {p for row in blocks.values() for p, _ in row["frames"]}
    return dict(slots=slots, blocks=blocks, media={p: data["media"][p] for p in sorted(frames)})


def main():
    probe.check_time()
    info = {c: pack(c) for c in ("P05", "P08")}
    info["questions"] = probe.KINDS
    out = base.watch.DEST / "story_copy.html"
    template = Path(__file__).with_suffix(".html").read_text()
    shared = Path(base.__file__).with_suffix(".html").read_text()
    theme = (
        Path(__file__)
        .with_name("story_link_view.html")
        .read_text()
        .split("<style>", 1)[1]
        .split("</style>", 1)[0]
    )
    common = (
        shared[shared.index("const $=id") : shared.index("const labels=")]
        + shared[shared.index("function block(") : shared.index("function showOrder(")]
    )
    data = json.dumps(info, ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    page = template.replace("__THEME__", theme).replace("__COMMON__", common).replace("__DATA__", data)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(page)
    tmp.replace(out)
    print(out, file_digest(out), len(page))


if __name__ == "__main__":
    main()
