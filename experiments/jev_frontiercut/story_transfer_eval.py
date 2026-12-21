"""Score frozen edits, then verify that the same timeline plays in each local export."""

import argparse

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_context_eval as metrics
from . import story_transfer_plan as grid

base, ctx = grid.base, grid.ctx


def comparisons(scores, previous):
    if set(previous) != {"long", "short"}:
        raise ValueError("Both control conditions are required")
    contrasts = {k: metrics.advance(scores, v) for k, v in previous.items()}
    return dict(vs=contrasts, qualifies=all(x["qualifies"] for x in contrasts.values()))


def responses(job, code):
    previous = grid.plan.sealed_answers(code)
    now = read(job.ROOT / code / "answers.json")["runs"]
    changes = {}
    for family, report in now.items():
        for condition in ("short", "long"):
            before = previous[family + "_" + condition]["rows"]
            for q in before[0]["scores"]:
                lhs = [x["scores"][q] for x in before]
                rhs = [x["scores"][q] for x in report["rows"]]
                changes["/".join((family, q, condition))] = metrics.movements(lhs, rhs)
    return changes


def review(name, code):
    locked = grid.locked(name)
    job = grid.JOBS[name]
    center = str(base.BUDGET[code])
    controls = grid.plan.frozen(code)
    previous = read(ctx.ROOT / code / "comparison.json")
    anchors = metrics.old.story_evidence.examples(code)
    pairs = metrics.old.pairs.pairs(code)
    if (
        previous["proof"]["references"] != digest(anchors)
        or previous["proof"]["witnesses"] != digest(pairs)
        or previous["proof"]["protocol"] != digest({c: grid.plan.frozen(c) for c in base.CODES})
    ):
        raise ValueError("Changed comparison")
    results, timeline, tests = {}, {}, {}
    for tag, p in locked[code][center]["plans"].items():
        use = tag.removeprefix(name + "_")
        rows = [metrics.old.assess(code, g["plans"][tag], anchors, pairs) for g in locked[code].values()]
        score = [metrics.condition(x, code) for x in rows]
        timeline[tag] = dict(assessments=rows, score=score)
        refs = {}
        results[tag] = dict(rows[2])
        for mode in ("short", "long"):
            arm = "ctx_" + use + "_" + mode
            ctrl = [metrics.old.assess(code, g["plans"][arm], anchors, pairs) for g in controls.values()]
            if ctrl != previous["timeline"][arm]["assessments"]:
                raise ValueError("Control did not reproduce")
            refs[mode] = [metrics.condition(x, code) for x in ctrl]
            results[tag]["vs_" + mode] = metrics.old.overlap(controls[center]["plans"][arm], p)
        tests[use] = comparisons(score, refs)
        print(code, use, [refs[mode][2] for mode in ("short", "long")], score, tests[use]["qualifies"])
    report = dict(
        official=False,
        development=True,
        code=code,
        proof=dict(
            protocol=digest(locked),
            baseline=digest(previous),
            references=digest(anchors),
            witnesses=digest(pairs),
        ),
        tests=tests,
        timeline=timeline,
        results=results,
        changes=responses(job, code),
    )
    save(job.ROOT / code / "comparison.json", report)
    return report


def delivery(name, code):
    job = grid.JOBS[name]
    locked = grid.locked(name)
    plans = locked[code][str(base.BUDGET[code])]["plans"]
    folder = job.ROOT / code / "delivery"
    save(folder / "plans.json", dict(plans=plans, seal=digest(locked)))
    return folder, plans


def export(name, code):
    folder, plans = delivery(name, code)
    src = base.pilot.inputs(code)[0]
    if file_digest(src) != base.frozen(code)["inputs"]["source"]:
        raise ValueError("Different source")
    index, prior = metrics.media.archive(code, folder, plans, skip=grid.JOBS[name].ROOT)
    actual = {k: prior.get(metrics.link.physical(v), v) for k, v in plans.items()}
    print(code, len(set(map(metrics.link.physical, plans.values())) - prior.keys()), "new", flush=True)
    base.choice.export(code, src, actual, folder, reuse=[index])


def audit(name, code):
    folder, plans = delivery(name, code)
    rec = read(folder / "movies.json")
    out = read(folder.parent / "comparison.json")
    return metrics.old.audit_playback(code, folder, plans, rec, out)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", choices=grid.JOBS)
    parser.add_argument("command", choices=["review", "export", "audit"])
    parser.add_argument("code", choices=base.CODES, nargs="?")
    arg = parser.parse_args()
    for code in (arg.code,) if arg.code else base.CODES:
        ctx.check_resource()
        {"review": review, "export": export, "audit": audit}[arg.command](arg.job, code)
