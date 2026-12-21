"""Freeze P01 score application separately from source scoring and local scoring receipts."""

import argparse

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_handoff as task

eq = task.eq
ROOT = task.ROOT


def rank(earlier, indices, outcome, complete, attempt):
    pool = set(indices)
    if len(indices) != len(pool) or not pool or not pool <= set(range(len(earlier))):
        raise ValueError("Invalid candidate set")
    if not all(-1 <= v <= 1 for v in earlier):
        raise ValueError("Unknown prior score scale")
    scores = {name: [-2.0] * len(earlier) for name in task.ARMS}
    scores["original"] = list(earlier)
    for i in indices:
        scores["same_pool"][i] = earlier[i]
        scores["outcome"][i] = eq.margin(outcome[str(i)]["p"])
        scores["complete"][i] = eq.margin(complete[str(i)]["p"])
        scores["split"][i] = min(eq.margin(attempt[str(i)]["p"]), scores["outcome"][i])
    return scores


def freeze():
    task.old.check_resource()
    seal, batch = task.locked()
    prev = task.previous.frozen()
    known = task.previous.prior()
    for tag, rec in prev["plans"].items():
        known.setdefault(digest(rec["cuts"]), [task.previous.ROOT.name, tag])
    obs = read(eq.rev.ROOTS["manual"] / "scores.json")["rows"]
    cache = task.job.locked()[2]["runs"]["trail"]["table"]
    outputs = batch["runs"]
    lines, details, plans, aliases = {}, {}, {}, {}
    for name, indices in seal["selected"].items():
        reference = prev["scores"][f"{name}_111_trail"]
        values = rank(reference, indices, cache, outputs["complete"]["table"], outputs["attempt"]["table"])
        for key, line in values.items():
            prefix = name + "_" + key
            lines[prefix] = line
            for amount in eq.BUDGETS:
                label = prefix + "_" + str(amount)
                plan, diag = eq.choose(obs, line, amount)
                if key != "original" and not set(plan["kept"]) <= set(indices):
                    raise ValueError("No legal fixed count in admitted pool")
                h = digest(plan["cuts"])
                details[label] = dict(signature=h, **diag)
                if key == "original" and details[label] != prev["details"][f"{name}_111_trail_{amount}"]:
                    raise ValueError("Different control")
                if h in known:
                    aliases[label] = known[h]
                else:
                    plans[label] = plan
                    known[h] = [ROOT.name, label]
    record = dict(
        answers=digest(batch),
        code=file_digest(__file__),
        details=details,
        scores=lines,
        plans=plans,
        aliases=aliases,
        source=seal["source"],
    )
    save(ROOT / "plans.json", record)
    print(len(plans), "new", len(aliases), "reused", flush=True)


def frozen():
    record = read(ROOT / "plans.json")
    if (
        record["answers"] != digest(task.locked()[1])
        or record["code"] != file_digest(__file__)
        or set(record["details"]) != set(record["plans"]) | set(record["aliases"])
    ):
        raise ValueError("Different records")
    return record


def export():
    task.old.check_resource()
    grid = frozen()
    src = eq.pilot.inputs("P01")[0]
    if file_digest(src) != grid["source"]:
        raise ValueError("Different source")
    if grid["plans"]:
        eq.rev.export(src, grid["plans"], ROOT, workers=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "export"))
    if parser.parse_args().mode == "plan":
        freeze()
    else:
        export()
