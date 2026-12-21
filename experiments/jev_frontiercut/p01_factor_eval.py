"""Diagnose gate coverage, live-basket score bottlenecks, and actual local P01 receipts."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import edit_limits as upper
from . import p01_factor_plan as frozen
from . import p01_tail_eval as previous

job = frozen.job
audit = previous.audit
ROOT = job.ROOT


def eligible(ids, rows, events):
    full = []
    hits = {}
    for event in events:
        t = event["action_s"]
        for i in ids:
            a, b = rows[i]["start"], rows[i]["end"]
            if a <= t < b:
                hits[event["id"]] = i
            if upper.cover(event, a - 3, b + 1.5, True):
                full.append(event["id"])
    return dict(core=hits, whole=sorted(set(full)))


def review(observations, gates, answers, events):
    report = {}
    for k in job.ALL:
        scores = gates["banks"][k]
        values = [{f: job.eq.margin(z) for f, z in item.items()} for item in scores]
        native = [i for i, r in enumerate(values) if min(r["live"], r["rim"]) > 0]
        data = dict(initial=len(native), original=eligible(native, observations, events), groups={})
        for n in job.BUDGETS:
            ids = gates["selected"][k][str(n)]
            seen = eligible(ids, observations, events)
            windows = []
            for i in ids:
                initial = values[i]
                weak = min(("rim", "live"), key=initial.get)
                trail = job.eq.margin(answers["runs"]["trail"]["table"][str(i)]["p"])
                issued = min(initial[weak], trail)
                windows.append(
                    dict(
                        index=i,
                        margin=initial[weak],
                        weakest=weak,
                        old_made=initial["made"],
                        new_made=trail,
                        after=issued,
                        blocked=initial[weak] <= 0 < trail,
                        core=sorted(e for e, j in seen["core"].items() if i == j),
                    )
                )
            data["groups"][str(n)] = dict(**seen, decisions=windows)
            print(
                k,
                len(native),
                n,
                len(seen["core"]),
                len(seen["whole"]),
                sum(x["blocked"] for x in windows),
                sum(int(x["blocked"]) for x in windows if x["core"]),
                flush=True,
            )
        report[k] = data
    return report


def reel(grid, name, obs, events):
    curve, k = name.rsplit("_", 1)
    values = grid["scores"][curve]
    recipe, log = job.eq.choose(obs, values, int(k))
    if grid["details"][name] != dict(signature=digest(recipe["cuts"]), **log):
        raise ValueError("Stale clip trace")
    record = dict(
        plan=recipe,
        forced=log["nonpositive"],
        positions={e["id"]: audit.slot(e, obs, recipe["cuts"], log, values) for e in events},
    )
    return audit.inspect(name, record, folder_name=ROOT.name)


def meets(prior, new):
    if len(prior) != 4 or len(new) != 4:
        raise ValueError("Need both budgets and counts")

    def check(a, b, strict):
        x, y = len(a["passed"]), len(b["passed"])
        return y > x and b["score"] > a["score"] if strict else y >= x and b["score"] >= a["score"]

    return all(check(prior[key], new[key], key == "23_17") for key in ("23_8", "23_17", "111_8", "111_17"))


def compare(systems, counts):
    before = {}
    base = {}
    for k in job.ALL:
        table = {}
        comp = {}
        active = {}
        for n in job.BUDGETS:
            for m in job.eq.BUDGETS:
                key = f"{n}_{m}"
                a, b = (systems[f"{k}_{n}_{v}_{m}"] for v in job.VIEWS)
                initial = systems[f"{k}_initial_{m}"]
                x = previous.by_target(b)
                table[key] = x
                comp[key] = dict(
                    vs_core=audit.summarize_pair(a, b),
                    vs_initial=audit.summarize_pair(initial, b),
                    vs_auto=audit.summarize_pair(systems[f"auto_{n}_trail_{m}"], b),
                )
                active[key] = sorted(
                    set(b["plan"]["kept"]) & {v["index"] for v in counts[k]["groups"][str(n)]["decisions"]}
                )
                print(
                    k,
                    key,
                    "initial/core/trail",
                    *[
                        f"{len(r['scores']['strict']['passed'])}/{r['scores']['strict']['score']:.2f}"
                        for r in (initial, a, b)
                    ],
                    "active",
                    len(active[key]),
                    flush=True,
                )
        if k == "auto":
            base = table
        before[k] = dict(
            table=table,
            impact=comp,
            selected_active=active,
            wider={
                str(m): audit.summarize_pair(systems[f"{k}_23_trail_{m}"], systems[f"{k}_111_trail_{m}"])
                for m in job.eq.BUDGETS
            },
            supported=(
                len(counts[k]["groups"]["23"]["core"]) > len(counts["auto"]["groups"]["23"]["core"])
                and meets(base, table)
            ),
        )
    return before


def main():
    job.old.check_resource()
    seal, gate, results = job.locked()
    grid = frozen.frozen()
    ref = read(audit.BASE / "reference/strict.json")
    if ref["input_sha256"] != seal["source"] or len(ref["events"]) != 20:
        raise ValueError("Reference mismatch")
    obs = read(job.eq.rev.ROOTS["manual"] / "scores.json")["rows"]
    info = review(obs, gate, results, ref["events"])
    systems = {k: reel(grid, k, obs, ref["events"]) for k in grid["details"]}
    prior = read(job.old.ROOT / "comparison.json")
    for k, n in [("auto", 23), ("manual", 111)]:
        for m in job.eq.BUDGETS:
            for v in job.VIEWS:
                if systems[f"{k}_{n}_{v}_{m}"] != prior["systems"][f"{k}_result_{v}_{m}"]:
                    raise ValueError("Reproduced example differs")
    checks = compare(systems, info)
    print("criteria", {k: v["supported"] for k, v in checks.items()})
    save(
        ROOT / "comparison.json",
        dict(
            official=False,
            known_source=True,
            protocol=digest(grid),
            reference=digest(ref),
            prior=digest(prior),
            systems=systems,
            gates=info,
            checks=checks,
        ),
    )


if __name__ == "__main__":
    main()
