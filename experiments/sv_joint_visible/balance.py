"""Counterbalance two nonoverlapping question layouts without any further inference."""

from collections import Counter
from copy import deepcopy
from statistics import mean

from svh_montage32_evaluate import runs

from highlightjev.campaign import read
from highlightjev.contracts import digest
from highlightjev.joint_edit.e1 import games
from highlightjev.joint_edit.planner import review_order

from .base import FOLDER, MANIFEST, RUN, cached
from .objective import measurements, truth_inputs
from .replay import plan, save, versions
from .reviews import frozen_inputs
from .rotation import direction


def combine(rows):
    result = deepcopy(rows[0])
    if any(
        i["event"] != result["event"] or i["t"] != result["t"] or i["cuts"].keys() != result["cuts"].keys()
        for i in rows
    ):
        raise ValueError("Mismatched references")
    for k in ("retain", "unknown", "value"):
        result[k] = mean(e[k] for e in rows)
    result.pop("value_mode", None)
    for name, c in result["cuts"].items():
        for k in ("complete", "unknown"):
            c[k] = mean(e["cuts"][name][k] for e in rows)
        c.pop("mode", None)
        c["eligible"] = result["retain"] > 0.5 and c["complete"] >= 0.5
    return result


def balance(initial, variants, start, policy, forward):
    rows = {e["event"]: e if e["event"] not in variants else variants[e["event"]][0][start] for e in initial}
    logs = {k: [start] for k in rows if k in variants}
    if policy == "targeted":
        used = []
        for _ in range(2):
            ranked = review_order(list(rows.values()), 30, used)
            event = next((r["event"] for r in ranked if r["event"] in logs), None)
            if event is None:
                break
            used.append(event)
            logs[event].append((start + 2) % 4)
            rows[event] = combine([variants[event][0][i] for i in logs[event]])
    elif policy in ["pair", "four"]:
        for key in logs:
            logs[key] = [start, (start + 2) % 4] if policy == "pair" else list(range(4))
            rows[key] = combine([variants[key][0][i] for i in logs[key]])
    elif policy != "once":
        raise ValueError(policy)
    cost = sum(forward[k][i] for k, slots in logs.items() for i in slots[1:])
    return dict(
        plan=plan(list(rows.values())),
        extra_calls=sum(len(z) - 1 for z in logs.values()),
        extra_s=cost,
        placements=logs,
        accepted={k: {name: c["complete"] >= 0.5 for name, c in rows[k]["cuts"].items()} for k in logs},
        direction={k: direction(rows[k]["cuts"]) for k in logs},
    )


def run():
    first = frozen_inputs()
    alt = read(RUN / "orientations.json")
    assert digest(alt) == read(FOLDER / "rotation_stats.json")["sha256"]
    results = {}
    policies = ["once", "targeted", "pair", "four"]
    matches = games(MANIFEST)
    for g in matches:
        v = g["vid"]
        orig = first[v]["original"]
        costs = {}
        for e in g["events"]:
            eid = e["id"]
            if eid not in alt:
                continue
            costs[eid] = [read(RUN / cached(g, e))["cost"]["forward_s"]] + [
                read(RUN / "positions" / v / eid / f"rotate_{n}.json")["forward_s"] for n in range(1, 4)
            ]
        results[v] = {p: [balance(orig["events"], alt, n, p, costs) for n in range(4)] for p in policies}
        assert results[v]["once"][0]["plan"] == orig["plan"]
        assert results[v]["pair"][0]["plan"] == results[v]["pair"][2]["plan"]
        assert results[v]["pair"][1]["plan"] == results[v]["pair"][3]["plan"]
    save(RUN / "balanced.json", results)
    ends, labels = truth_inputs()
    summaries = {}
    for p in policies:
        order_stats = []
        for n in range(4):
            st = Counter()
            for g in matches:
                v = g["vid"]
                rec = results[v][p][n]
                metrics = measurements(g, rec["plan"]["clips"], runs(labels[v], ends[v]), ends[v])
                for k in ["seconds", "selected", "hit_seconds", "nonempty", "hit", "top_s", "same_s"]:
                    st[k] += metrics[k]
                st["calls"] += rec["extra_calls"]
                st["extra_s"] += rec["extra_s"]
                st["early"] += list(rec["direction"].values()).count("early")
                st["forced_hits"] = st.get("forced_hits", 0)
                gt = runs(labels[v], ends[v])
                for e in g["events"]:
                    if e["id"] not in rec["direction"]:
                        continue
                    a = e["core_start"]
                    h = [sum(max(0, min(s + 10, y) - max(s, x)) for x, y in gt) for s in (a - 8, a - 4)]
                    st["forced_hits"] += dict(early=h[0], late=h[1], tie=mean(h))[rec["direction"][e["id"]]]
            order_stats.append(dict(st))
        comparisons = []
        for a, b in [(0, 1), (1, 2), (2, 3), (3, 0)]:
            c = Counter()
            for group in results.values():
                x, y = group[p][a], group[p][b]
                c["playlists"] += versions(x["plan"]) != versions(y["plan"])
                for k in x["direction"]:
                    c["direction"] += x["direction"][k] != y["direction"][k]
                    c["gates"] += sum(t != y["accepted"][k][j] for j, t in x["accepted"][k].items())
            comparisons.append(dict(c))
        avgs = {k: mean(r[k] for r in comparisons) for k in comparisons[0]}
        summaries[p] = dict(starts=order_stats, disagreement=comparisons, average_disagreement=avgs)
        print(
            p,
            avgs,
            {
                k: round(order_stats[0][k], 2)
                for k in [
                    "nonempty",
                    "seconds",
                    "hit_seconds",
                    "top_s",
                    "same_s",
                    "hit",
                    "forced_hits",
                    "calls",
                    "extra_s",
                ]
            },
        )
    save(FOLDER / "balance_stats.json", dict(sha256=digest(results), arms=summaries))


if __name__ == "__main__":
    run()
