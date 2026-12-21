"""Remove the coarse edit veto without changing a single request in the existing dense branch."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import pilot
from . import recheck_p01 as re
from .local_p01_arms import allow, check_time

ROOT = re.DEST.parent / "veto"
PROTOCOL = Path(__file__).with_name("p01_veto_1220.md")


def groups(rows):
    confirmed = []
    uncertain = []
    for i, r in enumerate(rows):
        s = r["scores"]
        if set(s) != {"made", "live", "rim", "edit"}:
            raise ValueError("Different question set")
        y = {k: allow(v) for k, v in s.items()}
        if not (y["rim"] and y["live"]):
            continue
        p = s["made"]
        if y["made"]:
            confirmed.append(i)
        elif p["unclear"] > max(p["yes"], p["no"]):
            uncertain.append(i)
    return confirmed, uncertain


def decide(rows, answers):
    confirmed, uncertain = groups(rows)
    prior = [i for i, row in enumerate(rows) if re.eligible(row["scores"])]
    old = re.selected(rows)
    if not set(old) <= set(confirmed) or not set(prior) <= set(uncertain):
        raise ValueError("Not a superset")
    before = sorted(uncertain, key=lambda i: (-rows[i]["scores"]["made"]["yes"], i))
    after = sorted((i for i in uncertain if allow(answers[i])), key=lambda i: (-answers[i]["yes"], i))
    retained = [i for i in prior if i in after]
    n = len(retained)
    return dict(
        old=sorted(old + retained),
        confirmed=sorted(confirmed + retained),
        expanded=sorted(old + after),
        both=sorted(confirmed + after),
        budget=sorted(old + [i for i in before[: len(prior)] if i in after]),
        quota=sorted(old + after[:n]),
        no_review=sorted(old + before[:n]),
    )


def run(measure):
    check_time()
    cache = Cache(measure)
    src, obs, obsid, *_ = re.prepare(cache)
    old = read(re.DEST / "inputs.json")
    historical = read(re.DEST / "plans.json")
    banks = {k: read(folder / "scores.json")["rows"] for k, folder in re.ROOTS.items()}
    proposal = {k: dict(zip(("confirmed", "uncertain"), groups(v), strict=True)) for k, v in banks.items()}
    tasks = pilot.tasks(re.SPEC)
    if (
        old["observations"] != obsid
        or old["questions"] != tasks
        or old["source"] != file_digest(src)
        or old["model"] != cache.model
        or old["banks"] != {k: digest(v) for k, v in banks.items()}
        or historical["seal"] != digest(old)
    ):
        raise ValueError("Frozen experiment changed")
    inputs = dict(previous=digest(old), groups=proposal, protocol=file_digest(PROTOCOL))
    save(ROOT / "inputs.json", inputs)
    ids = sorted({i for p in proposal.values() for i in p["uncertain"]})
    reuse = set().union(*map(set, old["eligible"].values()))
    if not reuse <= set(ids):
        raise ValueError("Missing previous candidates")
    print(len(ids), len(reuse), len(ids) - len(reuse), flush=True)
    answers = {}
    traces = []
    new = []
    for i in ids:
        check_time()
        dense = re.get_dense(src, i, obs[i])
        state, frames = re.message(obs[i], ([], dense, []))
        raw, tr = api.call(cache, state, frames, tasks)
        probs = pilot.combine(raw, re.SPEC)["outcome"]
        if i in reuse:
            prior = read(re.DEST / f"responses/dense_{i}.json")
            if (
                prior["request"] != tr["key"]
                or prior["probabilities"] != probs
                or prior["frames"] != frames
                or prior["state"] != state
            ):
                raise ValueError("Response drift")
        else:
            new.append(tr)
        traces.append(tr)
        answers[i] = probs
        if len(answers) % 20 == 0:
            print(len(answers), cache.added, flush=True)
    report = dict(
        seal=digest(inputs),
        answers={str(i): v for i, v in answers.items()},
        keys=[x["key"] for x in traces],
        all_cost=trace_summary(traces),
        added_cost=trace_summary(new),
    )
    save(ROOT / "answers.json", report)
    known = {}
    for d in ["p01", "negative", "cut", "adaptive"]:
        for k, v in read(ROOT.parent / d / "plans.json")["plans"].items():
            known[digest(v["cuts"])] = [d, k]
    arms = {}
    aliases = {}
    for name, records in banks.items():
        for arm, kept in decide(records, answers).items():
            key = f"{name}_{arm}"
            plan = re.plan(obs, kept)
            if arm == "old" and plan != historical["plans"][name + "_dense"]:
                raise ValueError("Original selection changed")
            h = digest(plan["cuts"])
            if h in known:
                aliases[key] = known[h]
            else:
                arms[key] = plan
                known[h] = [ROOT.name, key]
            print(key, len(kept), plan["seconds"], aliases.get(key, "new"), flush=True)
    save(ROOT / "plans.json", dict(seal=digest(report), plans=arms, aliases=aliases))
    print("requests", cache.added, report["added_cost"], flush=True)
    return src, arms


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["measure", "replay", "export"])
    args = p.parse_args()
    source, plans = run(args.mode == "measure")
    if args.mode == "export":
        re.export(source, plans, ROOT, workers=2)
