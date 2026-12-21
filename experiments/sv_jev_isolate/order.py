"""Hold text and token budget fixed while moving the real edit instruction by one slot."""

import argparse
from collections import defaultdict

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api, common
from sv_jev_position.evidence import broadcast, prep
from sv_jev_position.panels import BASE
from sv_jev_position.witness import context
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit import stakes
from highlightjev.joint_edit.witness import packet

from . import run

MODES = ("original", "moved", "masked", "masked_moved")


class BlockCache(Cache):
    def __init__(self, measure):
        super().__init__(measure)
        self.tag = digest([self.tag, "override_full_attention", "question_blocks"])

    def load(self):
        runner = super().load()
        runner.model.full_attention_mask = "question_blocks"
        return runner


def rearrange(questions):
    return {
        name + str(i): questions[name + str(i)]
        for i in range(2)
        for name in ("stakes", "action", "generic", "decision")
    }


def compare(table, plans, base, changed):
    rows = [(r[base], r[changed]) for g in table.values() for r in g.values()]
    return dict(
        changed_commands=sum(a["decision"] != b["decision"] for a, b in rows),
        changed_promotions=sum(a["promote"] != b["promote"] for a, b in rows),
        changed_plans=sum(p[base] != p[changed] for p in plans.values()),
    )


def proof():
    return dict(
        prior=run.pin(),
        script=file_digest(__file__),
        method=file_digest(run.HERE / "order_protocol.md"),
    )


def signature(trace):
    return tuple(trace["cost"][k] for k in ("logical_tokens", "visual_tokens"))


def experiment(stage, measure):
    if stage == "56":
        pilot = read(run.HERE / "order_pilot_summary.json")
        if pilot["proof"] != proof() or not any(r["changed_commands"] for r in pilot["effects"].values()):
            raise ValueError("Pilot did not pass")
    old = read(run.HERE / f"{stage}_summary.json")
    refs = read(run.HERE / f"{stage}_commands.json")
    games = common.roster(stage)
    parent = read(BASE / f"isolate_{stage}_seal.json")
    if (
        parent["proof"] != old
        or old["proof"] != run.pin()
        or digest(refs) != old["answers"]
        or digest(games) != parent["inputs"]
        or parent["labels"]
    ):
        raise ValueError("Parent drift")
    shared = Cache(measure)
    masked = BlockCache(measure)
    frozen = Cache(False)
    qs = stakes.questions()
    traces = defaultdict(list)
    table, plans = {}, {}
    initial = proof()
    for g in games:
        v = g["vid"]
        table[v] = {}
        text = broadcast(g)
        ranks = {k: e["rank"] for k, e in common.ordered(g).items()}
        for k, c in prep(g).items():
            state = packet(g["sport"], c, context(text, c), True)
            row = {"keys": {}}
            for tag in MODES:
                cache = masked if tag.startswith("masked") else (frozen if tag == "original" else shared)
                mode = "question_blocks" if cache is masked else "bbox_blocks"
                if cache.engine:
                    cache.engine.model.full_attention_mask = mode
                answers, tr = api.call(
                    cache, state, c["frames"], rearrange(qs) if tag.endswith("moved") else qs
                )
                if cache.engine is not None:
                    if cache.engine.model.full_attention_mask != mode:
                        raise ValueError("Unexpected attention setting")
                    # Both modes reuse one read-only checkpoint, never an answer cache tag.
                    masked.engine = shared.engine = cache.engine
                traces[tag].append(tr)
                row[tag] = run.concise(run.subsets(answers, "together"))
                row["keys"][tag] = tr["key"]
                if signature(tr) != signature(traces["original"][-1]):
                    raise ValueError("Changed token length")
            if (
                row["original"] != refs[v][k]["original"]
                or [row["keys"]["original"]] != refs[v][k]["keys"]["original"]
            ):
                raise ValueError("Changed legacy result")
            table[v][k] = row
        plans[v] = {
            tag: "".join(sorted(stakes.issue(ranks, {k: r[tag] for k, r in table[v].items()}, "promote")))
            for tag in MODES
        }
        print(v, shared.added + masked.added, flush=True)
    if proof() != initial:
        raise ValueError("Source drift")
    pairs = [
        ("original", "moved"),
        ("masked", "masked_moved"),
        ("original", "masked"),
        ("moved", "masked_moved"),
    ]
    report = dict(
        proof=initial,
        stage=stage,
        parent=digest(parent),
        records=digest(table),
        model=shared.model,
        effects={a + "_to_" + b: compare(table, plans, a, b) for a, b in pairs},
        summaries={tag: run.describe(table, tag) for tag in MODES},
        cost={tag: trace_summary(tr) for tag, tr in traces.items()},
    )
    save(run.HERE / f"order_{stage}_commands.json", table)
    save(run.HERE / f"order_{stage}_summary.json", report)
    common.freeze("order_" + stage, stage, plans, __file__, report)
    print(report["effects"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("stage", choices=["pilot", "56"])
    group = p.add_mutually_exclusive_group()
    group.add_argument("--measure", action="store_true")
    group.add_argument("--evaluate", action="store_true")
    args = p.parse_args()
    if args.evaluate:
        m = read(run.HERE / "order_56_summary.json")
        if (
            args.stage != "56"
            or m["proof"] != proof()
            or m["records"] != digest(read(run.HERE / "order_56_commands.json"))
            or m != read(BASE / "order_56_seal.json")["proof"]
        ):
            raise ValueError("Not sealed for evaluation")
        common.assess(
            "order_56",
            __file__,
            [
                ("masked", "original"),
                ("moved", "original"),
                ("masked_moved", "masked"),
                ("masked_moved", "moved"),
            ],
        )
    else:
        experiment(args.stage, args.measure)
