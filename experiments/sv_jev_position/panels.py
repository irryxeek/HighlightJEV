"""Manipulate the image slots separately from the choice aliases; raw replies stay content-addressed."""

import os
import argparse
from itertools import combinations
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import BASE as PRIOR
from sv_jev_direct.run import ROOT as OLD
from sv_jev_direct.run import Cache, media
from sv_jev_direct.slate import first, roster
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit import reel

BASE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/jev_position_20261219_v1")
IDS = reel.IDS
COMBOS = tuple("".join(c) for c in combinations(IDS, 3))


def shift(n):
    return IDS[n:] + IDS[:n]


def present(g, images, offset, rename):
    by_id, state, frames = reel.panel(g, images)
    if offset not in range(6) or rename not in (0, 3):
        raise ValueError("Unexpected arrangement")
    content = state["messages"][0]["content"]
    content[0]["text"] = content[0]["text"].replace("in match order", "with match timestamps")
    if "with match timestamps" not in content[0]["text"]:
        raise ValueError("Changed instructions")
    order = shift(offset)
    tags = shift(rename)
    out = content[:1]
    picture_list = []
    for identity, tag in zip(order, tags, strict=True):
        event = by_id[identity]
        out.append(dict(type="text", text=f"Excerpt {tag}. Target play near {event['core_start']} seconds."))
        for j, f in enumerate(images[event["id"]], 1):
            out.extend(
                [dict(type="text", text=f"{tag}{j}"), dict(type="image_url", image_url={"url": f["path"]})]
            )
            picture_list.append(f)
    state["messages"][0]["content"] = out
    if len(out) != len(content) or len(frames) != len(picture_list) or len(frames) != 84:
        raise ValueError("Panel size changed")
    return state, picture_list, dict(zip(tags, order, strict=True))


def decode(answers, mapping):
    if set(mapping) != set(IDS) or set(mapping.values()) != set(IDS):
        raise ValueError("Missing event")

    def convert(s):
        return "".join(sorted(mapping[k] for k in s))

    def convert_scores(q):
        return {convert(k): v for k, v in answers[q]["probabilities"].items()}

    firsts = convert_scores("next")
    slates = convert_scores("slate")
    if set(slates) != set(COMBOS) or set(firsts) != set(IDS):
        raise ValueError("Incomplete responses")
    for p in (firsts, slates):
        if not all(0 <= v <= 1 for v in p.values()) or abs(sum(p.values()) - 1) > 1e-5:
            raise ValueError("Invalid probability")
    inclusion = {k: sum(v for t, v in slates.items() if k in t) for k in IDS}
    return dict(
        first=firsts,
        slate=slates,
        marginal=inclusion,
        choice=convert(answers["slate"]["choice"]),
        top=convert(answers["next"]["choice"]),
    )


def names():
    return [(0, 0), (3, 0), (0, 3), (3, 3), (1, 0), (2, 0), (4, 0), (5, 0)]


def run(measure):
    cache = Cache(measure)
    history = read(OLD / "rotation_trace.json")
    if digest(history) != read(PRIOR / "rotation_summary.json")["raw"]:
        raise ValueError("Prior trace changed")
    games = roster("pilot")
    output = {}
    for g in games:
        imgs = {e["id"]: media(g, e) for e in g["events"]}
        v = g["vid"]
        output[v] = {}
        for offset, rename in names():
            state, pics, mp = present(g, imgs, offset, rename)
            old = rename == 0 and offset in (0, 3)
            res, tr = first(Cache(False) if old else cache, state, pics)
            if old and history[v]["results"][offset // 3]["trace"][0] != tr:
                raise ValueError("Failed to reuse raw panel")
            output[v][f"{offset}{rename}"] = dict(answer=decode(res, mp), trace=tr, old=old)
        print(v, [r["answer"]["choice"] for r in output[v].values()], flush=True)
    save(ROOT / "panels.json", output)
    stats = {
        tag: trace_summary([z["trace"] for x in output.values() for z in x.values() if z["old"] == old])
        for tag, old in [("reuse", True), ("fresh", False)]
    }
    save(
        BASE / "panels_seal.json",
        dict(
            labels=False,
            inputs=digest(games),
            model=cache.model,
            raw=digest(output),
            code=file_digest(__file__),
            protocol=file_digest(BASE / "position.md"),
            cost=stats,
        ),
    )
    print(stats)


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--measure", action="store_true")
    run(cli.parse_args().measure)
