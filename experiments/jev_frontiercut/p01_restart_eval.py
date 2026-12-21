"""Verify actual P01 movies and the four local scoring receipts after restart edits are sealed."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_equal_eval as eqeval
from . import p01_restart as job
from . import story_context_eval as shifts

eq = job.eq


def inspect(data, tag, obs, events):
    curve, k = tag.rsplit("_", 1)
    scores = data["scores"][curve]
    recipe, diag = eq.choose(obs, scores, int(k))
    if data["details"][tag] != dict(signature=digest(recipe["cuts"]), **diag):
        raise ValueError("Different selected timeline")
    record = dict(
        plan=recipe,
        forced=diag["nonpositive"],
        positions={e["id"]: eqeval.slot(e, obs, recipe["cuts"], diag, scores) for e in events},
    )
    return eqeval.inspect(tag, record, folder_name=job.ROOT.name)


def compare(x, y):
    effect = eqeval.summarize_pair(x, y)

    def details(s):
        passed = s["scores"]["strict"]["passed"]
        return {k: [e for e in passed if s["positions"][e]["status"] == k] for k in ("core", "margin")}

    return dict(**effect, before=details(x), after=details(y))


def strict_improvement(target, controls):
    def pair(r):
        return len(r["passed"]), r["score"]

    x, y = pair(target)
    return bool(controls) and all(x > a and y > b for a, b in map(pair, controls))


def assess():
    job.check_resource()
    grid = read(job.ROOT / "plans.json")
    answers = read(job.ROOT / "answers.json")
    lock = read(job.ROOT / "inputs.json")
    original = read(eq.ROOT / "comparison.json")
    frozen = read(eq.ROOT / "plans.json")
    if (
        grid["answers"] != digest(answers)
        or answers["inputs"] != digest(lock)
        or lock["protocol"] != file_digest(job.PROTOCOL)
        or lock["implementation"] != file_digest(job.__file__)
        or original["source"] != digest(frozen)
        or original["official"]
        or lock["base"] != digest(frozen)
    ):
        raise ValueError("Changed experiment")
    anchors = read(eqeval.BASE / "reference/strict.json")
    if anchors["input_sha256"] != lock["source"] or len(anchors["events"]) != 20:
        raise ValueError("Source or reference mismatch")
    obs = read(eq.rev.ROOTS["manual"] / "scores.json")["rows"]
    systems = {k: inspect(grid, k, obs, anchors["events"]) for k in grid["details"]}
    checks = {}
    for group, candidates in lock["groups"].items():
        for k in eq.BUDGETS:
            name = group + "_" + str(k)
            arms = {q: systems[f"{group}_{q}_{k}"] for q in answers["runs"]}
            baseline = original["systems"][f"{group}_three_{k}"]
            for x in [*arms.values(), baseline]:
                if len(x["plan"]["cuts"]) != k or x["plan"]["seconds"] != 9.5 * k:
                    raise ValueError("Length or count changed")
            answer = arms["restart_trail"]
            ctrl = dict(three=baseline, **{n: r for n, r in arms.items() if n != "restart_trail"})
            vals = {n: compare(x, answer) for n, x in ctrl.items()}
            flag = strict_improvement(
                answer["scores"]["strict"],
                [ctrl[key]["scores"]["strict"] for key in ("three", "result_trail", "restart_away")],
            )
            shifts_ = {}
            for family in job.QUESTIONS:
                table = {
                    v: [answers["runs"][family + "_" + v]["table"][str(i)]["p"] for i in candidates]
                    for v in job.VIEWS
                }
                for v in ("core", "away"):
                    shifts_[family + "_" + v] = shifts.movements(table[v], table["trail"])
            checks[name] = dict(changes=vals, meets=flag, responses=shifts_)
            print(name, flag, flush=True)
            for key, row in dict(three=baseline, **arms).items():
                s = row["scores"]["strict"]
                print(key, len(s["passed"]), s["score"], len(row["forced"]), s["passed"])
    report = dict(
        known_source=True,
        official=False,
        seal=digest(grid),
        previous=digest(original),
        systems=systems,
        checks=checks,
    )
    save(job.ROOT / "comparison.json", report)
    return report


if __name__ == "__main__":
    assess()
