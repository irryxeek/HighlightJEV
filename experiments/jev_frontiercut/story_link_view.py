"""Build a private, offline inspection page from the verified frames and sealed probabilities."""

import json
from pathlib import Path

from sv_jev_direct.run import Cache

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_link as trial
from . import story_link_plan as policy
from . import story_watch as watch
from .local_p01_arms import allow, check_time


def pack(code, report):
    grid, deliver = policy.grid(code)
    if report["official"] or report["grid"] != digest(grid):
        raise ValueError("Invalid local record")
    _, _, observations, _ = trial.story_choice.load(code, Cache(False))
    data = policy.sources(code)[0]
    media = watch.images(code, observations)
    pairs = {k: data[k] for k in trial.PAIRS}
    for group in data.values():
        for row in group:
            for probability in row["scores"].values():
                allow(probability)
    joins = report["matched"]["gate"]
    if any(sum(policy.active(r) for r in pairs[k]) != joins[k] for k in trial.PAIRS):
        raise ValueError("Pair mismatch")
    selected = {}
    receipts = read(trial.ROOT / code / "delivery/movies.json")
    for arm, rows in data.items():
        if arm in trial.PAIRS:
            continue
        name = arm + ("_fixed_always" if code == "P08" else "_full_always")
        if arm in trial.EVIDENCE:
            src = trial.ROOT / code / arm
        else:
            src = trial.story_blocks.ROOT / code / "joint" / trial.ORIGINS[arm]
        questions = read(src / "record.json")["proof"]["prompt"]["questions"]
        r = receipts[name]
        if file_digest(r["path"]) != r["sha256"]:
            raise ValueError("Movie digest changed")
        selected[arm] = dict(
            questions={k: questions[k + "0"] for k in watch.WORDS[code]},
            scores=[item["scores"] for item in rows],
            roles=watch.assign(deliver[name], code, observations),
            summary=report["metrics"][name],
            path=Path(r["path"]).as_uri(),
            duration=r["duration"],
        )
    return dict(media=media, pairs=pairs, selected=selected, labels=watch.WORDS[code], joins=joins)


def main():
    check_time()
    result = read(trial.ROOT / "diagnostic.json")
    docs = {code: pack(code, case) for code, case in result.items()}
    docs["joint"] = {k: {"instructions": q, "criteria": a} for k, (q, a) in trial.JOINT.items()}
    payload = json.dumps(docs, allow_nan=False, ensure_ascii=True, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    html = Path(__file__).with_suffix(".html").read_text()
    if html.count("__DATA__") != 1:
        raise ValueError("Page payload mismatch")
    output = watch.DEST / "story_links.html"
    text = html.replace("__DATA__", payload)
    temp = output.with_suffix(".tmp")
    temp.write_text(text)
    temp.replace(output)
    print(output, file_digest(output), len(text), flush=True)


if __name__ == "__main__":
    main()
