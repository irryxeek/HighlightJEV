"""Freeze P01 full-source and filtered edits before comparing local references."""

import argparse
import math

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_shortlist as job

ROOT = job.ROOT
eq = job.eq
COST = ("calls", "questions", "preprocess_s", "forward_s", "elapsed_s", "logical_tokens", "visual_tokens")


def prior_costs():
    locations = {"generic": eq.story_choice.brief_parse.OUT / "salience" / "P01"}
    for k, d in eq.rev.ROOTS.items():
        locations[k] = d
        locations[k + "_single"] = eq.arms.BASE / "arms" / (k + "_single")
    out = {"all": {k: 0 for k in COST}}
    for name, d in locations.items():
        item = read(d / "scores.json")
        cost = item["cost"]
        if (
            cost["calls"] != 726
            or len(item["rows"]) != 726
            or any(not math.isfinite(cost[c]) or cost[c] < 0 for c in COST)
        ):
            raise ValueError("Bad first pass accounting")
        out[name] = {k: cost[k] for k in COST}
    return out


def mask(total, table, selected):
    if not selected or len(set(selected)) != len(selected) or not set(selected) <= set(range(1, total - 1)):
        raise ValueError("Invalid candidate pool")
    out = [-2.0] * total
    for j in selected:
        out[j] = eq.margin(table[str(j)]["p"])
    return out


def freeze():
    job.old.check_resource()
    seal, answers = job.locked()
    prior = job.edits.frozen()
    upstream = job.prior.previous.frozen()
    receipts = job.prior.previous.prior()
    for jobdir, grid in [(job.prior.previous.ROOT, upstream), (job.prior.ROOT, prior)]:
        for label, row in grid["plans"].items():
            receipts.setdefault(digest(row["cuts"]), [jobdir.name, label])
    obs = read(eq.rev.ROOTS["manual"] / "scores.json")["rows"]
    prices = prior_costs()
    plans, details, aliases, scores, costs = {}, {}, {}, {}, {}
    for pool, ids in seal["selected"].items():
        for question, run in answers["runs"].items():
            prefix = pool + "_" + question
            line = mask(len(obs), run["table"], ids)
            scores[prefix] = line
            if run["cost"][pool]["calls"] != len(ids):
                raise ValueError("Mismatched request prices")
            costs[prefix] = {k: prices[pool][k] + run["cost"][pool][k] for k in COST}
            for n in eq.BUDGETS:
                name = f"{prefix}_{n}"
                recipe, log = eq.choose(obs, line, n)
                if not set(recipe["kept"]) <= set(ids):
                    raise ValueError("Out-of-pool fill")
                h = digest(recipe["cuts"])
                details[name] = dict(signature=h, **log)
                if pool in job.prior.SEEDS and (
                    details[name] != prior["details"][name] or line != prior["scores"][prefix]
                ):
                    raise ValueError("Different shortlist observation")
                if h in receipts:
                    aliases[name] = receipts[h]
                else:
                    plans[name] = recipe
                    receipts[h] = [ROOT.name, name]
    data = dict(
        code=file_digest(__file__),
        answers=digest(answers),
        source=seal["source"],
        plans=plans,
        details=details,
        aliases=aliases,
        scores=scores,
        costs=costs,
        first_pass=prices,
    )
    save(ROOT / "plans.json", data)
    print("fresh", len(plans), "reused", len(aliases), flush=True)


def frozen():
    seal, answers = job.locked()
    data = read(ROOT / "plans.json")
    if (
        data["code"] != file_digest(__file__)
        or data["answers"] != digest(answers)
        or data["source"] != seal["source"]
        or data["first_pass"] != prior_costs()
        or set(data["details"]) != set(data["aliases"]) | set(data["plans"])
        or len(data["details"]) != len(job.SPECS) * len(job.ALL) * len(eq.BUDGETS)
    ):
        raise ValueError("Inconsistent pricing or edited plans")
    return data


def export():
    job.old.check_resource()
    data = frozen()
    source = eq.pilot.inputs("P01")[0]
    if file_digest(source) != data["source"]:
        raise ValueError("Source mismatch")
    if data["plans"]:
        eq.rev.export(source, data["plans"], ROOT, workers=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("plan", "export"))
    if parser.parse_args().step == "plan":
        freeze()
    else:
        export()
