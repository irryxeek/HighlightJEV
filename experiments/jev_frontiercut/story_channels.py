"""Counterfactual input-channel swaps on the locked prompt factorial. No reference in planning."""

import argparse
import math
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p08_edit, story_recheck
from . import story_factors as exp
from .local_p01_arms import check_time

ROOT = exp.ROOT.parent / "story_channels"
PROTOCOL = Path(__file__).with_name("story_channels_1220.md")
ROLES = exp.FIELDS["P08"]
PAIRS = {a: a[0] + "m" + a[2] for a in exp.ARMS if a[1] == "a"}
ALL = (1 << len(ROLES)) - 1
MAIN = (1 << 6) - 1


def inputs():
    from .story_factors_eval import rows_for

    sealed = rows_for("P08")
    data = {arm: read(exp.ROOT / "P08" / arm / "scores.json")["rows"] for arm in exp.ARMS}
    for k, v in PAIRS.items():
        for x, y in zip(data[k], data[v], strict=True):
            if (x["start"], x["end"], x["asr"]) != (y["start"], y["end"], y["asr"]) or any(
                tuple(r["scores"]) != ROLES for r in (x, y)
            ):
                raise ValueError("Misaligned cached responses")
    return data, digest(sealed)


def mixed(left, right, mask):
    if not 0 <= mask <= ALL:
        raise ValueError("Unexpected mask")
    return [
        dict(x, key=None, scores={k: (y if mask >> i & 1 else x)["scores"][k] for i, k in enumerate(ROLES)})
        for x, y in zip(left, right, strict=True)
    ]


def chunk(args):
    k, a, b, start = args
    group = []
    for mask in range(start, start + 16):
        check_time()
        selected = story_recheck.decide(p08_edit, mixed(a, b, mask))
        if mask in (0, ALL):
            label = k if not mask else PAIRS[k]
            base = read(exp.ROOT / "P08" / label / "plans.json")["plans"]["original"]
            if selected != base:
                raise ValueError("Cannot reconstruct the actual selection")
        group.append(selected["cuts"] if selected else None)
    return k, group


def plan(workers):
    data, seal = inputs()
    doc = dict(
        protocol=file_digest(PROTOCOL),
        base=seal,
        roles=ROLES,
        selector=file_digest(p08_edit.__file__),
        answers=digest(data),
    )
    save(ROOT / "inputs.json", doc)
    tables = {k: [] for k in PAIRS}
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for k, group in pool.map(
            chunk, ((k, data[k], data[v], j) for k, v in PAIRS.items() for j in range(0, ALL + 1, 16))
        ):
            tables[k].extend(group)
            if len(tables[k]) == ALL + 1:
                print(k, PAIRS[k], len(tables[k]), flush=True)
    if any(len(t) != ALL + 1 for t in tables.values()):
        raise ValueError("Missing table entry")
    save(ROOT / "edits.json", dict(seal=digest(doc), tables=tables))


def contributions(values, n):
    if n < 1 or len(values) != 1 << n:
        raise ValueError("All subsets required")
    result = []
    for j in range(n):
        bit = 1 << j
        buckets = [[] for _ in range(n)]
        for mask, x in enumerate(values):
            if not mask & bit:
                buckets[mask.bit_count()].append(values[mask | bit] - x)
        result.append(mean(mean(s) for s in buckets))
    if not math.isclose(sum(result), values[-1] - values[0], abs_tol=1e-8):
        raise ValueError("Endpoint mismatch")
    return result


def evaluate():
    from .story_evidence import examples, trace

    data, seal = inputs()
    proof = read(ROOT / "inputs.json")
    doc = read(ROOT / "edits.json")
    if (
        proof["protocol"] != file_digest(PROTOCOL)
        or proof["base"] != seal
        or proof["answers"] != digest(data)
        or doc["seal"] != digest(proof)
        or set(doc["tables"]) != set(PAIRS)
        or proof["roles"] != list(ROLES)
        or proof["selector"] != file_digest(p08_edit.__file__)
    ):
        raise ValueError("Changed replay")
    marks = examples("P08")
    original = read(exp.ROOT / "diagnosis.json")["results"]["P08_original"]["results"]
    output = {}
    for k, table in doc["tables"].items():
        hits = [trace(c, marks)["complete"] if c else [] for c in table]
        if hits[0] != original[k]["hits"] or hits[-1] != original[PAIRS[k]]["hits"]:
            raise ValueError("Changed anchor accounting")
        v = list(map(len, hits))
        score = contributions(v, len(ROLES))
        output[k] = dict(
            to=PAIRS[k],
            infeasible=sum(not c for c in table),
            groups=[v[x] for x in (0, MAIN, ALL ^ MAIN, ALL)],
            hits={str(x): hits[x] for x in (0, MAIN, ALL ^ MAIN, ALL)},
            fields={
                name: dict(mean=score[j], only=v[1 << j], without=v[ALL ^ (1 << j)])
                for j, name in enumerate(ROLES)
            },
        )
        print(k, output[k]["groups"], output[k]["infeasible"], [round(x, 3) for x in score])
    save(
        ROOT / "diagnosis.json",
        dict(official=False, scope="diagnostic only", marks=digest(marks), seal=digest(doc), results=output),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("stage", choices=("plan", "evaluate"))
    cli.add_argument("--workers", type=int, default=4, choices=range(1, 9))
    args = cli.parse_args()
    if args.stage == "plan":
        plan(args.workers)
    else:
        evaluate()
