"""Factorial paired replay of sentence count and the question about an exposed cut."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import pilot, story_choice
from . import story_boundary as edge
from .local_p01_arms import check_time

DEST = story_choice.DEST.parent / "join"
PROTOCOL = Path(__file__).with_name("join_protocol_1220.md")
LINK = {
    "attach": (
        "At the boundary between ADDITION and KEPT, imagine playing KEPT alone. Does the viewer lose a necessary subject, an unfinished expression, a condition or an immediate cause or result that ADDITION directly restores at this cut?",
        dict(
            yes="Yes. Without this neighboring speech the phrase or immediate connection is broken. Restore it.",
            no="No. The words on the kept side already stand on their own, or this addition fails to repair the cut within the brief.",
            unclear="The cut cannot be judged from this evidence.",
        ),
    )
}
ARMS = {"original": (2, edge.EDGE), "short": (1, edge.EDGE), "link": (2, LINK), "both": (1, LINK)}


def run(code, cache):
    check_time()
    _, source, obs, seal = story_choice.load(code, cache)
    previous = read(edge.DEST / code / "plans.json")
    original = previous["meta"]
    if (
        original["observations"] != digest(obs)
        or original["original"] != seal["meta"]
        or original["model"] != cache.model
        or original["protocol"] != file_digest(story_choice.PROTOCOL)
    ):
        raise ValueError("Old decision inputs changed")
    duration = min(float(x["duration"]) for x in story_choice.render._probe(source))
    words = read(pilot.ROOT / "words" / (code + ".json"))["words"]
    frames = [f for o in obs for f in o["frames"]]
    goal = (source.parent.parent.parent / "instruction.md").read_text().strip()
    if original["goal"] != goal:
        raise ValueError("Changed brief")
    costs = {}
    reviews = {}
    deliver = {}
    for version, root in story_choice.ORIGINS.items():
        plan = read(root / code / "plan.json")["plan"]
        rows = read(root / code / "scores.json")["rows"]
        baseline = previous["reviews"][version]
        reviews[version] = {}
        for name, (size, qs) in ARMS.items():
            cand = edge.proposals(code, plan, rows, words, duration, max_sentences=size)
            for r, old in zip(cand, baseline["candidates"], strict=True):
                check_time()
                if (r["cut"], r["core"], r["side"]) != (old["cut"], old["core"], old["side"]) or not (
                    old["interval"][0] <= r["interval"][0] < r["interval"][1] <= old["interval"][1]
                ):
                    raise ValueError("Different edit opportunity")
                state, imgs = edge.observation(goal, r, frames)
                ans, tr = api.call(cache, state, imgs, pilot.tasks(qs))
                if name == "original":
                    if tr["key"] != old["key"]:
                        raise ValueError("Different base request")
                else:
                    if tr["key"] != old["key"]:
                        costs[tr["key"]] = tr
                p = pilot.combine(ans, qs)["attach"]
                r.update(
                    probabilities=p,
                    key=tr["key"],
                    margin=p["yes"] - max(p["no"], p["unclear"]),
                    evidence=[f["pts"] for f in imgs],
                    rounds=[x["probabilities"] for x in ans.values()],
                )
            new, decisions = edge.apply_extensions(code, plan, cand, True)
            if name == "original" and (
                cand != baseline["candidates"]
                or new != previous["plans"][version + "_jev"]
                or decisions != baseline["jev"]
            ):
                raise ValueError("Baseline replay changed")
            if name == "both":
                deliver[version + "_both"] = new
            reviews[version][name] = dict(candidates=cand, plan=new, decisions=decisions)
            print(
                code,
                version,
                name,
                [x["proposal"] for x in decisions if x["reason"] == "added"],
                round(sum(b - a for a, b in new["cuts"]), 3),
                flush=True,
            )
    folder = DEST / code
    save(
        folder / "plans.json",
        dict(
            plans=deliver,
            original=digest(previous),
            protocol=file_digest(PROTOCOL),
            spec=pilot.tasks(LINK),
            reviews=reviews,
            cost=trace_summary(list(costs.values())),
        ),
    )
    print(code, trace_summary(list(costs.values())), cache.added, flush=True)
    return source, deliver


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("measure", "replay", "export"))
    p.add_argument("--tasks", nargs="+", choices=story_choice.TASKS, default=list(story_choice.TASKS))
    a = p.parse_args()
    cache = Cache(a.mode == "measure")
    for task in a.tasks:
        source, cuts = run(task, cache)
        if a.mode == "export":
            story_choice.export(
                task, source, cuts, DEST / task, reuse=(edge.DEST / task, story_choice.DEST / task)
            )
