"""Post-seal evaluation and receipt generation. Shared by P05 decision input controls."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import interview_grid as grid
from . import story_safe_delivery as delivery
from . import story_topic_eval as prior

CODE = grid.CODE
assess = prior.assess


def review(module):
    grid.ctx.check_resource()
    plans = grid.frozen(module)
    previous = read(prior.ROOT / "comparison.json")
    if previous["proof"]["protocol"] != digest(grid.task.frozen()):
        raise ValueError("Changed topic comparison")
    marks = assess.story_evidence.examples(CODE)
    pairs = assess.pairs.pairs(CODE)
    original = read(prior.prior.ROOT / "comparison.json")["proof"]
    if original["references"] != digest(marks) or original["witnesses"] != digest(pairs):
        raise ValueError("Different reference set")
    timeline = {}
    for t, states in plans["timelines"].items():
        result = {}
        for name, row in states.items():
            signature = assess.assess(CODE, row["plan"], marks, pairs)
            result[name] = dict(**signature, indices=row["trace"]["path"])
        for tag, old in plans["controls"].items():
            if any(previous["timeline"][t][old][k] != v for k, v in result[tag].items()):
                raise ValueError("Changed control result")
        timeline[t] = result
    results = timeline["330"]
    scores = {
        n: [prior.prior.tests.condition(timeline[str(t)][n], CODE) for t in grid.source.BUDGETS]
        for n in results
    }
    for name, row in scores.items():
        print(name, row, flush=True)
    decision = module.compare(plans, scores)
    report = dict(
        official=False,
        development=True,
        proof=dict(protocol=digest(plans), prior=digest(previous)),
        timeline=timeline,
        results=results,
        scores=scores,
        decision=decision,
    )
    save(module.ROOT / CODE / "comparison.json", report)
    return report


def exports(module, export):
    grid.ctx.check_resource()
    data = grid.frozen(module)
    plans = {k: v["plan"] for k, v in data["timelines"]["330"].items()}
    out = module.ROOT / CODE
    folder = out / "delivery"
    save(folder / "plans.json", dict(plans=plans, seal=digest(data)))
    if not export:
        return assess.audit_playback(
            CODE, folder, plans, read(folder / "movies.json"), read(out / "comparison.json")
        )
    source = grid.ctx.pilot.inputs(CODE)[0]
    if file_digest(source) != grid.ctx.base.frozen(CODE)["inputs"]["source"]:
        raise ValueError("Changed interview")
    index, existing = assess.media.archive(CODE, folder, plans, skip=module.ROOT)
    signature = assess.media.plan.physical
    if any(signature(plans[k]) not in existing for k in data["controls"]):
        raise ValueError("Missing control media")
    print("new", len({signature(p) for p in plans.values()} - existing.keys()), flush=True)
    delivery.interview(source, folder, plans, index)


def run(module, step):
    if step == "plan":
        grid.freeze(module)
        grid.frozen(module)
    elif step == "review":
        review(module)
    elif step in ("export", "audit"):
        exports(module, step == "export")
    else:
        raise ValueError("Missing step")
