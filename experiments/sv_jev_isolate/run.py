"""Replay the exact proposals and measure the effect of splitting questions into separate calls."""

import argparse
from pathlib import Path
from statistics import mean

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api, common
from sv_jev_position.evidence import broadcast, prep
from sv_jev_position.panels import BASE, ROOT
from sv_jev_position.witness import context
from sv_jev_removal.inspect_loss import verify
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit import stakes
from highlightjev.joint_edit.witness import packet

HERE = Path(__file__).resolve().parent
TOPICS = ("stakes", "action", "decision")


def pin():
    return dict(
        code=file_digest(__file__),
        policy=file_digest(stakes.__file__),
        protocol=file_digest(HERE / "protocol.md"),
    )


def subsets(qs, name):
    return {k: q for k, q in qs.items() if k[:-1] in (TOPICS if name == "together" else (name,))}


def ready(stage):
    if stage == "pilot":
        return
    x = read(HERE / "pilot_summary.json")
    if x["proof"] != pin() or not (x["together"]["command_flip"] or x["separate"]["command_flip"]):
        raise ValueError("No change or altered code")
    if stage == "211":
        m = read(BASE / "isolate_56_metrics.json")
        s = read(BASE / "isolate_56_seal.json")
        if digest(s) != m["seal"] or s["proof"]["proof"] != pin():
            raise ValueError("Earlier data changed")
        a = m["arms"]
        if not m["changes"]["separate-detector"]["moved"] or any(
            a["separate"]["hit_seconds"] <= a[b]["hit_seconds"]
            or a["separate"]["complete"] < a[b]["complete"]
            or a["separate"]["hit"] < a[b]["hit"]
            for b in ("detector", "original")
        ):
            raise ValueError("Stop: no expansion")


def concise(answers):
    if set(answers) != {f"{k}{i}" for k in TOPICS for i in range(2)}:
        raise ValueError("Incomplete formal questions")
    # The generic value is excluded from the policy. Supply a placeholder only for the legacy reader.
    record = stakes.votes(dict(answers, generic0=answers["decision0"], generic1=answers["decision1"]))
    return dict(
        **{k: record[k] for k in (*TOPICS, "promote", "score")},
        commands=[answers[f"decision{i}"]["choice"] for i in range(2)],
    )


def describe(records, name):
    rows = [r for g in records.values() for r in g.values()]
    return dict(
        n=len(rows),
        command_flip=sum(r[name]["decision"] != r["original"]["decision"] for r in rows),
        individual_flip=sum(
            sum(a != b for a, b in zip(r[name]["commands"], r["original"]["commands"], strict=True))
            for r in rows
        ),
        disagree=sum(r[name]["decision"] == "split" for r in rows),
        promoted=sum(r[name]["promote"] for r in rows),
        changed_priority=sum(r[name]["promote"] != r["original"]["promote"] for r in rows),
        probability_change=mean(abs(r[name]["score"] - r["original"]["score"]) for r in rows),
    )


def run(stage, measure):
    ready(stage)
    games, _, parent = verify(stage)
    cached = Cache(False)
    engine = Cache(measure)
    ref = read(ROOT / f"stakes_{stage}.json")
    code = pin()
    qs = stakes.questions()
    modes = ["original", "together", "separate"] + (["solo"] if stage == "pilot" else [])
    decisions = {}
    plans = {}
    traces = {tag: [] for tag in modes}
    for g in games:
        v = g["vid"]
        clips = prep(g)
        text = broadcast(g)
        ranks = {k: e["rank"] for k, e in common.ordered(g).items()}
        decisions[v] = {}
        for k, c in clips.items():
            state = packet(g["sport"], c, context(text, c), True)

            ids = {tag: [] for tag in modes}

            def ask(kind, questions, state=state, c=c, ids=ids):
                a, tr = api.call(cached if kind == "original" else engine, state, c["frames"], questions)
                traces[kind].append(tr)
                ids[kind].append(tr["key"])
                return a

            original = ask("original", qs)
            expected = ref[v]["aligned"][k]
            if ids["original"] != [expected["key"]] or any(
                expected[n] != val for n, val in stakes.votes(original).items()
            ):
                raise ValueError("Old proposal drift")
            formal = subsets(qs, "together")
            row = dict(
                original=concise({kk: original[kk] for kk in formal}),
                together=concise(ask("together", formal)),
            )
            separate = {}
            for tag in TOPICS:
                separate.update(ask("separate", subsets(qs, tag)))
            row["separate"] = concise(separate)
            if "solo" in modes:
                single = dict(separate)
                for name, q in subsets(qs, "decision").items():
                    single.update(ask("solo", {name: q}))
                row["solo"] = concise(single)
            decisions[v][k] = dict(row, keys=ids)
        plans[v] = {}
        for name in modes:
            vote = {k: r[name] for k, r in decisions[v].items()}
            plans[v][name] = "".join(sorted(stakes.issue(ranks, vote, "promote")))
        expected = "".join(sorted(stakes.issue(ranks, ref[v]["aligned"], "promote")))
        if plans[v]["original"] != expected:
            raise ValueError("Baseline differs")
        print(v, engine.added, flush=True)
    if pin() != code:
        raise ValueError("Source drift")
    report = dict(
        proof=code,
        model=engine.model,
        parent=parent,
        answers=digest(decisions),
        stage=stage,
        selected=digest(plans),
        cost={k: trace_summary(rows) for k, rows in traces.items()},
    )
    for tag in modes:
        report[tag] = dict(
            **describe(decisions, tag), changed_edits=sum(z[tag] != z["original"] for z in plans.values())
        )
    save(HERE / f"{stage}_summary.json", report)
    save(HERE / f"{stage}_commands.json", decisions)
    common.freeze("isolate_" + stage, stage, plans, __file__, report)
    print({tag: report[tag] for tag in modes}, flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["pilot", "56", "211"])
    grp = p.add_mutually_exclusive_group()
    grp.add_argument("--measure", action="store_true")
    grp.add_argument("--evaluate", action="store_true")
    args = p.parse_args()
    if args.evaluate:
        if args.stage == "pilot":
            p.error("Outcome evaluation is disabled on the pilot")
        meta = read(HERE / f"{args.stage}_summary.json")
        if (
            meta["answers"] != digest(read(HERE / f"{args.stage}_commands.json"))
            or meta["proof"] != pin()
            or meta != read(BASE / f"isolate_{args.stage}_seal.json")["proof"]
        ):
            raise ValueError("Sealed report changed")
        common.assess(
            "isolate_" + args.stage,
            __file__,
            [("separate", "original"), ("together", "original"), ("separate", "together")],
        )
    else:
        run(args.stage, args.measure)
