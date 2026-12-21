"""Balanced continuation check. No stage reads or overwrites movie selection outputs."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_joint_visible.probes import check_answers
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p05_edit
from . import story_bridge as job
from . import story_bridge_pairs as audit
from .local_p01_arms import check_time

ROOT = job.ROOT / "contrast"
PROTOCOL = Path(__file__).with_name("story_bridge_contrast_1221.md")
PREVIOUS = "[Opening. No earlier speech.]"


def permutation(witnesses, width):
    ids = sorted(witnesses, key=lambda k: (len(witnesses[k]["early"]["text"].split()), k))
    if width < 2 or len(ids) % width:
        raise ValueError("All prompts need a distinct foil")
    return {ids[i]: ids[(i // width) * width + (i + 1) % width] for i in range(len(ids))}


def prepare(code):
    pairs = audit.pairs(code)
    brief = (job.pilot.DATA / f"tasks/en/{code}-0001/instruction.md").read_text().strip()
    perm = permutation(pairs, 3 if code == "P08" else 2)
    items = {}
    reqs = {}
    for k, w in pairs.items():
        t = p05_edit.TOPICS[w["group"]][0] if code == "P05" else ""
        entry = {}
        for name, s in (("none", None), ("own", k), ("other", perm[k])):
            msg = job.request(
                brief, t, PREVIOUS, w["late"]["text"], None if s is None else pairs[s]["early"]["text"]
            )
            key = digest(msg)
            if key in reqs:
                raise ValueError("Duplicate control")
            reqs[key] = msg
            entry[name] = key
        items[k] = entry
    doc = dict(
        code=code,
        requests=items,
        foil=perm,
        witnesses=digest(pairs),
        protocol=file_digest(PROTOCOL),
        engine=job.story_copy.CpuCache(False).tag,
        implementation=file_digest(__file__),
        base=file_digest(job.__file__),
        predict=file_digest(job.story_sense.__file__),
        questions=job.questions(),
    )
    save(ROOT / code / "input.json", doc)
    return doc, reqs


def run(code, mode):
    header, reqs = prepare(code)
    print(code, len(reqs), "diagnostic only", flush=True)
    if mode == "prepare":
        return
    reader = job.story_copy.CpuCache(mode == "measure")
    records = {}
    traces = {}
    for k, r in sorted(reqs.items()):
        check_time()
        path = ROOT / code / "raw" / f"{k}.json"
        if not path.exists():
            if not reader.measure:
                raise FileNotFoundError(path)
            ans, cost = job.story_sense.predict(reader.load(), r)
            data = dict(seal=digest(header), key=k, answers=ans, cost=cost)
            save(path, dict(data=data, sha=digest(data)))
            reader.added += 1
        raw = read(path)
        data = raw["data"]
        if (
            raw["sha"] != digest(data)
            or data["key"] != k
            or data["seal"] != digest(header)
            or data["cost"]["device"] != "cpu"
        ):
            raise ValueError("Changed prompt or device")
        check_answers(r, data["answers"])
        records[k] = job.combine(data["answers"])
        traces[k] = dict(key=k, cost=data["cost"], n=len(r["questions"]))
        if mode == "measure":
            print(code, len(records), reader.added, round(data["cost"]["forward_s"], 2), flush=True)
    cost = trace_summary(list(traces.values()))
    out = dict(inputs=digest(header), answers=records, cost=cost, traces=traces)
    if cost["calls"] != len(reqs) or cost["questions"] != 9 * len(reqs) or cost["visual_tokens"]:
        raise ValueError("Control budget")
    save(ROOT / code / "outputs.json", out)
    print(cost, flush=True)
    return header, out


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("mode", choices=("prepare", "measure", "replay"))
    cli.add_argument("code", choices=job.CODES)
    args = cli.parse_args()
    run(args.code, args.mode)
