"""Audit repeated, reversed and single-picture controls after the same local evaluation."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_restart_eval as previous
from . import p01_tail as job

eq = previous.eq
audit = previous.eqeval
CONTROLS = ("core", "trail", "away")


def load_reel(grid, name, obs, events):
    curve, k = name.rsplit("_", 1)
    scores = grid["scores"][curve]
    recipe, log = eq.choose(obs, scores, int(k))
    if grid["details"][name] != dict(signature=digest(recipe["cuts"]), **log):
        raise ValueError("Stale timeline")
    row = dict(
        plan=recipe,
        forced=log["nonpositive"],
        positions={e["id"]: audit.slot(e, obs, recipe["cuts"], log, scores) for e in events},
    )
    return audit.inspect(name, row, folder_name=job.ROOT.name)


def by_target(row):
    scored = row["scores"]["strict"]
    core = [q for q in scored["passed"] if row["positions"][q]["status"] == "core"]
    edge = [q for q in scored["passed"] if row["positions"][q]["status"] == "margin"]
    if len(core) + len(edge) != len(scored["passed"]):
        raise ValueError("Credited action not in the actual edit")
    return dict(core=core, margin=edge, passed=scored["passed"], score=scored["score"])


def rules(rows):
    def both(x, y, strict):
        values = [(len(x["core"]), len(y["core"])), (x["score"], y["score"])]
        return all(a > b if strict else a >= b for a, b in values)

    return dict(
        order=all(
            both(rows[k]["trail"], rows[k][ctrl], k == "17")
            for ctrl in ("reverse", "first", "last")
            for k in ("8", "17")
        ),
        single=all(both(rows[k]["single"], rows[k]["trail"], False) for k in ("8", "17")),
    )


def main():
    job.old.check_resource()
    inputs = read(job.ROOT / "inputs.json")
    grid = read(job.ROOT / "plans.json")
    prior = read(job.old.ROOT / "comparison.json")
    reference = read(audit.BASE / "reference/strict.json")
    old = read(job.old.ROOT / "answers.json")
    new = read(job.ROOT / "answers.json")
    if (
        digest(inputs) != new["inputs"]
        or grid["answers"] != digest(new)
        or inputs["original"] != digest(old)
        or inputs["inputs"] != old["inputs"]
        or inputs["source"] != reference["input_sha256"]
        or prior["official"]
        or prior["seal"] != digest(read(job.old.ROOT / "plans.json"))
        or inputs["protocol"] != file_digest(job.PROTOCOL)
        or inputs["implementation"] != file_digest(job.__file__)
    ):
        raise ValueError("Changed media, questions or outcomes")
    obs = read(eq.rev.ROOTS["manual"] / "scores.json")["rows"]
    systems = {k: load_reel(grid, k, obs, reference["events"]) for k in grid["details"]}
    by_group = {}
    evidence = {k: old["runs"]["result_" + k] for k in CONTROLS}
    evidence.update(new["runs"])
    for group, ids in inputs["groups"].items():
        table = {}
        for k in ("8", "17"):
            versions = {arm: prior["systems"][group + "_result_" + arm + "_" + k] for arm in CONTROLS}
            versions.update({q: systems[group + "_" + q + "_" + k] for q in job.MODES})
            if not all(abs(d["seconds"] - int(k) * 9.5) < 0.06 for d in versions.values()):
                raise ValueError("Duration drift")
            table[k] = {name: by_target(x) for name, x in versions.items()}
            for name, x in table[k].items():
                print(group, k, name, len(x["core"]), len(x["margin"]), x["score"], flush=True)
        arm = {k: [v["table"][str(i)]["p"] for i in ids] for k, v in evidence.items()}
        changes = {k: previous.shifts.movements(arm["trail"], v) for k, v in arm.items()}
        by_group[group] = dict(table=table, criteria=rules(table), changes=changes)
        print(group, rules(table), flush=True)
    result = dict(
        official=False,
        known_source=True,
        seal=digest(grid),
        previous=digest(prior),
        reference=digest(reference),
        systems=systems,
        checks=by_group,
        costs={k: x["cost"] for k, x in evidence.items()},
    )
    save(job.ROOT / "comparison.json", result)
    return result


if __name__ == "__main__":
    main()
