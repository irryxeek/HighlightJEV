"""Apply the same temporal editor to every budget and score bank without seeing any ground truth."""

import argparse

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_factor as job
from . import p01_tail

ROOT = job.ROOT
eq = job.eq
old = job.old


def provenance():
    return dict(
        questions=file_digest(ROOT / "inputs.json"),
        answers=file_digest(ROOT / "answers.json"),
        decisions=file_digest(ROOT / "gates.json"),
        code=file_digest(__file__),
        upstream=file_digest(old.ROOT / "plans.json"),
        earlier=file_digest(eq.ROOT / "plans.json"),
        selector=file_digest(eq.__file__),
    )


def curves(bank, selected, data):
    lines = {"initial": old.rescore(bank, [], {})}
    for n in job.BUDGETS:
        for view in job.VIEWS:
            lines[f"{n}_{view}"] = old.rescore(bank, selected[str(n)], data[view]["table"])
    return lines


def prior():
    stock = eq.p01_budget.previous()
    for path in (eq.p01_budget.ROOT, eq.ROOT, old.ROOT, p01_tail.ROOT):
        for tag, recipe in read(path / "plans.json")["plans"].items():
            stock.setdefault(digest(recipe["cuts"]), [path.name, tag])
    return stock


def make():
    old.check_resource()
    seal, gates, answers = job.locked()
    controls = read(old.ROOT / "plans.json")
    base = read(eq.ROOT / "plans.json")
    obs = read(eq.rev.ROOTS["manual"] / "scores.json")["rows"]
    stock = prior()
    scores, plans, aliases, details = {}, {}, {}, {}
    for name in job.ALL:
        lines = curves(gates["banks"][name], gates["selected"][name], answers["runs"])
        if name in ("auto", "manual"):
            native = 23 if name == "auto" else 111
            if lines["initial"] != base["scores"][name + "_three"] or any(
                lines[f"{native}_{v}"] != controls["scores"][name + "_result_" + v] for v in job.VIEWS
            ):
                raise ValueError("Fixed-budget control not reproduced")
        for arm, line in lines.items():
            key = f"{name}_{arm}"
            scores[key] = line
            for n in eq.BUDGETS:
                tag = f"{key}_{n}"
                plan, trace = eq.choose(obs, line, n)
                h = digest(plan["cuts"])
                if h in stock:
                    aliases[tag] = stock[h]
                else:
                    plans[tag] = plan
                    stock[h] = [ROOT.name, tag]
                details[tag] = dict(signature=h, **trace)
    result = dict(
        source=seal["source"],
        proof=provenance(),
        scores=scores,
        aliases=aliases,
        plans=plans,
        details=details,
    )
    save(ROOT / "plans.json", result)
    print("fixed plans", len(plans), "reuse", len(aliases), flush=True)
    return result


def frozen():
    job.locked()
    result = read(ROOT / "plans.json")
    if provenance() != result["proof"] or set(result["aliases"]) | set(result["plans"]) != set(
        result["details"]
    ):
        raise ValueError("Changed plans")
    return result


def export():
    old.check_resource()
    result = frozen()
    source = eq.pilot.inputs("P01")[0]
    if file_digest(source) != result["source"]:
        raise ValueError("Different original game")
    if result["plans"]:
        eq.rev.export(source, result["plans"], ROOT, workers=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=("plan", "export"))
    if parser.parse_args().step == "plan":
        make()
    else:
        export()
