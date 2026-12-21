"""Counterbalance cut positions within every event, keep the value question first."""

from collections import Counter
from statistics import mean

from highlightjev.campaign import atomic, read
from highlightjev.contracts import digest
from highlightjev.joint_edit.e1 import pairs
from highlightjev.joint_edit.planner import explain

from .base import FOLDER, MANIFEST, RUN, payment_free_gpu
from .probes import check_answers, predict, processor, record, signature
from .replay import plan, save, versions


def cycle(req, n):
    q = req["questions"]
    first, *opts = q
    if first != "value" or len(opts) != 4 or n not in range(4):
        raise ValueError("Wrong set of versions")
    return dict(req, questions={k: q[k] for k in [first] + opts[n:] + opts[:n]})


def rotations(engine, g, e):
    row = record(g, e)
    dest = RUN / "positions" / g["vid"] / e["id"]
    dest.mkdir(parents=True, exist_ok=True)
    comp = None
    outputs = [row]
    for n in range(1, 4):
        req = cycle(row["request"], n)
        sig = digest([row["signature"], signature(req, row["frames"])])
        output = dest / f"rotate_{n}.json"
        if not output.exists():
            if comp is None:
                comp = processor(engine, req, row["frames"])
            p = predict(engine, req, comp)
            check_answers(req, p["answers"])
            atomic(output, dict(signature=sig, order=list(req["questions"]), **p))
        item = read(output)
        if item["signature"] != sig or item["order"] != list(req["questions"]):
            raise ValueError(output)
        check_answers(req, item["answers"])
        outputs.append(item)
    return (
        [explain(dict(row, answers=a["answers"]), g["duration"]) for a in outputs],
        [r["order"][1:] for r in outputs],
        sum(i["forward_s"] for i in outputs[1:]),
    )


def direction(c):
    a, b = c["early"]["complete"], c["late"]["complete"]
    return "early" if a > b else "late" if b > a else "tie"


def summarize(samples, all_games):
    p = {i: [] for i in range(4)}
    all_scores = []
    changed = Counter()
    changed_games = []
    for items, orders in samples.values():
        directions = [direction(i["cuts"]) for i in items]
        changed["swing"] += int(len(set(directions)) > 1)
        changed["strict_flip"] += int({"early", "late"} <= set(directions))
        changed["retain"] += int(len({i["retain"] > 0.5 for i in items}) > 1)
        unstable = False
        for name in orders[0]:
            scores = [i["cuts"][name]["complete"] for i in items]
            crosses = min(scores) < 0.5 <= max(scores)
            changed["cut"] += int(crosses)
            unstable |= crosses
            all_scores.append(max(scores) - min(scores))
            z = [o.index(name) for o in orders]
            assert sorted(z) == list(range(4))
            for pos, sc in zip(z, scores, strict=True):
                p[pos].append(sc)
        changed["any_cut"] += int(unstable)
    for vid, r in all_games.items():
        lists = []
        for n in range(4):
            # Keep the same full decision rule, including the value readout.
            events = [
                samples[e["event"]][0][n] if e["event"] in samples else e for e in r["original"]["events"]
            ]
            lists.append(versions(plan(events)))
        if any(seq != lists[0] for seq in lists[1:]):
            changed_games.append(vid)
    return dict(
        events=len(samples),
        tested_cuts=len(all_scores),
        cut_range_mean=mean(all_scores),
        variation=changed,
        by_slot=[
            dict(slot=i + 1, mean=mean(s), accepted=sum(x >= 0.5 for x in s), n=len(s)) for i, s in p.items()
        ],
        changed_lists=changed_games,
        matched_playlists=len(all_games) - len(changed_games),
    )


def main():
    from .reviews import frozen_inputs

    source = frozen_inputs()
    engine = payment_free_gpu()
    results = {}
    cost = 0
    for i, (g, e) in enumerate(pairs(MANIFEST)[0]):
        scores, orders, t = rotations(engine, g, e)
        results[e["id"]] = [scores, orders]
        cost += t
        print(i, g["vid"], e["id"], flush=True)
    stats = summarize(results, source)
    save(RUN / "orientations.json", results)
    save(FOLDER / "rotation_stats.json", dict(stats, sha256=digest(results), forward_s=cost))
    print(stats)


if __name__ == "__main__":
    main()
