"""Ask for deletion instead of retention on the same evidence. Keep model outputs separate."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_playback_plan as prior

job = prior.job
study = prior.study
eq = prior.eq
ROOT = prior.ROOT.parent / "ready_reversed"
PROTOCOL = Path(__file__).with_name("p01_remove_1221.md")
choices = study.SPECS["ready"][1]
SPEC = {
    "choice": (
        "Should this cut be removed because it does not show a complete qualifying basket? Judge only what the viewer can see and hear within these boundaries.",
        dict(
            yes="Yes. " + choices["no"].removeprefix("No. "),
            no="No. " + choices["yes"].removeprefix("Yes. "),
            unclear=choices["unclear"],
        ),
    )
}


def prepare():
    doc, meta, original = prior.locked()
    q = eq.pilot.tasks(SPEC)
    cache = Cache(False)
    keys = {k: api.request_key(cache.tag, *study.request(r, q)) for k, r in meta["table"].items()}
    if len(set(keys.values())) != 65 or set(keys.values()) & set(meta["keys"]["ready"].values()):
        raise ValueError("Question collision")
    inputs = dict(
        code=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        prior=digest(doc),
        questions=q,
        keys=keys,
        model=cache.tag,
    )
    return inputs, meta, original, doc


def verify():
    spec, meta, original, doc = prepare()
    if read(ROOT / "inputs.json") != spec:
        raise ValueError("Inputs changed")
    return spec, meta, original, doc


def run(measure):
    spec, meta, _, _ = verify()
    if measure:
        job.old.verify_device()
    cache = Cache(measure)
    answers = {}
    for i, (k, r) in enumerate(meta["table"].items()):
        if i % 4 == 0:
            job.old.check_resource()
        ans, info = api.call(cache, *study.request(r, spec["questions"]))
        if spec["keys"][k] != info["key"] or list(ans) != list(spec["questions"]):
            raise ValueError("Unregistered input")
        answers[k] = dict(p=eq.pilot.combine(ans, SPEC)["choice"], stamp=info)
        if i % 15 == 0:
            print(i + 1, "/65", cache.added, flush=True)
    if not measure and cache.added:
        raise ValueError("New requests during replay")
    save(
        ROOT / "answers.json",
        dict(
            inputs=digest(spec), answers=answers, cost=trace_summary([a["stamp"] for a in answers.values()])
        ),
    )
    print("new", cache.added, flush=True)


def locked():
    spec, meta, original, doc = verify()
    data = read(ROOT / "answers.json")
    if (
        data["inputs"] != digest(spec)
        or {k: v["stamp"]["key"] for k, v in data["answers"].items()} != spec["keys"]
    ):
        raise ValueError("Different observations")
    return data, meta, original, doc


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("prepare", "measure", "replay"))
    mode = p.parse_args().mode
    if mode == "prepare":
        record, *_ = prepare()
        save(ROOT / "inputs.json", record)
        print("verified", len(record["keys"]))
    else:
        run(mode == "measure")
