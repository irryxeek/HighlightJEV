"""Paired response test from archival P05 statements. No feature or label may be used to edit a film."""

import argparse
import itertools
import re

from sv_jev_direct.measure import trace_summary
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_evidence
from . import story_sense as job

ROOT = job.ROOT / "control"


def quartet(parts):
    left, right = [p["evidence"] for p in parts]
    for x, y in itertools.product(itertools.combinations(left, 2), itertools.combinations(right, 2)):
        if len({s["quote"].strip().casefold() for s in x + y}) != 4:
            continue
        if all(
            a["seconds"][1] <= b["seconds"][0] or b["seconds"][1] <= a["seconds"][0]
            for a, b in itertools.combinations(x + y, 2)
        ):
            return [list(x), list(y)]
    return None


def material():
    story_evidence.examples("P05")
    raw = read(story_evidence.BASE / "p05/reference.json")
    brief = (story_evidence.pilot.DATA / "tasks/en/P05-0001/instruction.md").read_text()
    goals = re.findall(r"^\d+\. (.+)$", brief, re.M)
    if len(goals) != 3:
        raise ValueError("Expected three original task questions")
    sets = {}
    for point in raw["points"]:
        pair = quartet(point["parts"])
        if pair:
            key = point["id"]
            sets[key] = dict(goal=goals["ABC".index(key[0])], pair=pair)
    if list(sets) != ["A1", "B2", "B3", "C2"]:
        raise ValueError("Control population changed")
    return sets


def records(groups):
    for name, d in groups.items():
        for swap in range(2):
            candidates = [part[swap]["quote"] for part in d["pair"]]
            for side in range(2):
                retained = [d["pair"][side][1 - swap]["quote"]]
                if retained[0] in candidates:
                    raise ValueError("Identical excerpt")
                yield f"{name}-{swap}-{side}", dict(goal=d["goal"], retained=retained, choices=candidates)


def run(mode):
    cache = job.Reader(mode == "measure")
    data = material()
    inputs = dict(records(data))
    setup = dict(
        protocol=file_digest(job.PROTOCOL),
        implementation=file_digest(__file__),
        tag=cache.tag,
        source=digest(data),
        anonymous=digest(inputs),
        questions=job.questions(),
    )
    save(ROOT / "inputs.json", setup)
    results = {}
    calls = {}
    for k, packet in inputs.items():
        records_for_slot = []
        for order in job.ORDERS:
            text = job.packet(**packet, order=order)
            ans, trace = cache.read_turn(text)
            records_for_slot.append(dict(key=trace["key"], answers=ans))
            calls[trace["key"]] = trace
            print(
                k,
                order[0],
                round(trace["cost"]["forward_s"], 3),
                trace["cost"]["logical_tokens"],
                len(calls),
                cache.added,
                flush=True,
            )
        results[k] = dict(
            entries=records_for_slot, baselines=job.baseline(packet["retained"], packet["choices"])
        )
    cost = trace_summary(list(calls.values()))
    if cost["calls"] != 32 or cost["questions"] != 288 or cost["visual_tokens"] != 0:
        raise ValueError("Unexpected budget")
    doc = dict(inputs=digest(setup), rows=results, traces=calls, cost=cost, development=True, official=False)
    save(ROOT / "answers.json", doc)
    print("done", cost)
    return doc


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("mode", choices=["measure", "replay", "prepare"])
    args = cli.parse_args()
    if args.mode == "prepare":
        print(len(dict(records(material()))))
    else:
        run(args.mode)
