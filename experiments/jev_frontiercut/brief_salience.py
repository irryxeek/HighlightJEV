"""Task-blind Valen salience control on the original frozen excerpts, without official references."""

import argparse
import math
import time

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest
from highlightjev.valen_highlight_score import ANCHORS

from . import local, pilot
from .brief_run import OUT, prepare

GOAL = "Select the most worthwhile highlights of this video for a general audience."
QUERY = {
    "highlight": {
        "type": "score",
        "instructions": "How strongly does this interval qualify as a highlight worth retaining? "
        "Judge its overall highlight value directly. Select one level.",
        "criteria": [f"{i}: {s}" for i, s in enumerate(ANCHORS)],
    }
}


def expectation(answer):
    p = answer["probabilities"]
    if (
        set(p) != set(map(str, range(6)))
        or any(not 0 <= x <= 1 for x in p.values())
        or not math.isclose(sum(p.values()), 1)
    ):
        raise ValueError("Invalid salience probabilities")
    value = sum(int(k) * v for k, v in p.items())
    if not math.isclose(value, answer["score"], abs_tol=1e-8):
        raise ValueError("Wrong expected score")
    return value / 5


def run(code, cache):
    _, _, _, obs, seal, _ = prepare(code, cache)
    dest = OUT / "salience" / code
    rows, trace = [], []
    for i, item in enumerate(obs):
        # Single question per forward. No task-specific text in state, question or other branches.
        frames = item["frames"]
        req = {"state": local.state({"goal": GOAL}, item["asr"], frames), "questions": QUERY}
        key = digest([cache.tag, req, [f["sha256"] for f in frames]])
        path = dest / "raw" / f"{key}.json"
        if not path.exists():
            if not cache.measure:
                raise FileNotFoundError(path)
            model = cache.load()
            started = time.perf_counter()
            answers, cost = model.predict(req, frames)
            cost["elapsed_s"] = time.perf_counter() - started
            expectation(answers["highlight"])
            data = dict(key=key, answer=answers["highlight"], cost=cost)
            save(path, dict(data=data, sha=digest(data)))
            cache.added += 1
        entry = read(path)
        data = entry["data"]
        if entry["sha"] != digest(data) or data["key"] != key:
            raise ValueError("Mismatched generic replay")
        rows.append(dict(index=i, key=key, score=expectation(data["answer"])))
        trace.append(dict(key=key, cost=data["cost"], n=1))
        if i % 100 == 0:
            print(code, i + 1, cache.added, flush=True)
    costs = trace_summary(trace)
    save(
        dest / "scores.json",
        dict(
            model=seal["model"],
            observations=seal["observations"],
            goal=GOAL,
            query=QUERY,
            rows=rows,
            cost=costs,
        ),
    )
    print(code, "done", costs, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--measure", action="store_true")
    p.add_argument("codes", choices=pilot.CODES, nargs="+")
    args = p.parse_args()
    engine = Cache(args.measure)
    for code in args.codes:
        run(code, engine)
