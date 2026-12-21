"""Separate selection from playback padding over every prefix, using already sealed timelines."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import p01_restart_eval as report
from . import p01_restart as trial

TRIALS = ("result_core", "result_trail", "result_away", "restart_core", "restart_trail", "restart_away")


def prefix(groups, ids, centers):
    """A diagnostic of center coverage only. No estimation of the scorer from timestamps."""
    included = set(ids)
    if len(included) != len(ids):
        raise ValueError("Repeated candidate")
    left = [centers[i][0] for i in sorted(included)]
    right = [centers[i][1] for i in sorted(included)]
    if any(l <= r for l, r in zip(left[1:], right[:-1], strict=True)):
        raise ValueError("Overlapping or disordered cuts")
    primary, extra = [], []
    for event, (idx, t) in groups.items():
        if idx in included:
            if not centers[idx][0] <= t < centers[idx][1]:
                raise ValueError("Target does not contain its action")
            primary.append(event)
        elif any(a <= t < b for a, b in zip(left, right, strict=True)):
            extra.append(event)
    return dict(core=primary, margin=extra, count=len(primary) + len(extra))


def summarize(positions, recipe, prio, events):
    if sorted(prio) != recipe["kept"] or len(prio) != 17:
        raise ValueError("Wrong prefix")
    centers = dict(zip(sorted(prio), recipe["cuts"], strict=True))
    groups = {e["id"]: (positions[e["id"]]["core"], e["action_s"]) for e in events}
    result = []
    for k in range(1, len(prio) + 1):
        result.append(prefix(groups, prio[:k], centers))
    return result


def check(events, g, record):
    for k in ("core", "margin"):
        ids = [e for e in events if record["positions"][e]["status"] == k]
        if ids != g[k]:
            raise ValueError("Wrong owner")
    return {k: [e for e in g[k] if e in record["scores"]["strict"]["passed"]] for k in ("core", "margin")}


def main():
    trial.check_resource()
    controls = read(trial.eq.ROOT / "comparison.json")
    current = read(trial.ROOT / "comparison.json")
    oldgrid = read(trial.eq.ROOT / "plans.json")
    newgrid = read(trial.ROOT / "plans.json")
    inputs = read(trial.ROOT / "inputs.json")
    answers = read(trial.ROOT / "answers.json")
    marks = read(report.eqeval.BASE / "reference" / "strict.json")
    if (
        current["previous"] != digest(controls)
        or current["seal"] != digest(newgrid)
        or controls["source"] != digest(oldgrid)
        or newgrid["answers"] != digest(answers)
        or answers["inputs"] != digest(inputs)
        or inputs["source"] != marks["input_sha256"]
    ):
        raise ValueError("Unverified inputs")
    events = marks["events"]
    level = {}
    changes = {}
    for source in ("manual", "auto"):
        cache = {}
        for name in ("three", *TRIALS):
            run = source + "_" + name
            grid, meta = (oldgrid, controls) if name == "three" else (newgrid, current)
            ranking, plan = grid["details"][run + "_17"], meta["systems"][run + "_17"]["plan"]
            positions = meta["systems"][run + "_17"]["positions"]
            curve = summarize(positions, plan, ranking["priority"], events)
            actual = {}
            for k in (8, 17):
                tag = run + "_" + str(k)
                item = meta["systems"][tag]
                if grid["details"][tag]["priority"] != ranking["priority"][:k]:
                    raise ValueError("8-clip reel is not the prefix of its 17-clip counterpart")
                actual[str(k)] = check([e["id"] for e in events], curve[k - 1], item)
            cache[name] = dict(prefix=curve, passed=actual, priority=ranking["priority"])
        for name in ("three", "result_core", "result_away", "restart_trail"):

            def counts(key):
                return [len(v["core"]) for v in cache[key]["prefix"]]

            diff = [y - x for x, y in zip(counts(name), counts("result_trail"), strict=True)]
            changes[source + "_" + name] = dict(
                net=diff,
                wins=sum(x > 0 for x in diff),
                ties=diff.count(0),
                losses=sum(x < 0 for x in diff),
            )
        level[source] = cache
    table = {}
    rows = read(trial.eq.rev.ROOTS["manual"] / "scores.json")["rows"]
    for e in events:
        key = e["id"]
        idx = controls["systems"]["manual_three_17"]["positions"][key]["core"]
        table[key] = dict(index=idx, timestamp=e["action_s"], offset=e["action_s"] - rows[idx]["start"])
        if str(idx) in inputs["donors"]:
            table[key]["follow"] = {
                name: data["table"][str(idx)]["p"] for name, data in answers["runs"].items()
            }
    report_ = dict(
        official=False,
        local=digest(marks),
        evidence=digest(current),
        curves=level,
        diagnostic_only=changes,
        targets=table,
    )
    save(trial.ROOT / "prefix.json", report_)
    for n, value in changes.items():
        print(n, value["wins"], value["ties"], value["losses"], value["net"])
    return report_


if __name__ == "__main__":
    main()
