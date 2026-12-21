"""Give one JEV follow-up the inclusion decision with no clip count or duration target."""

import argparse
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_shortlist_plan as prior

job = prior.job
eq = job.eq
ROOT = job.ROOT.parent / "release"
PROTOCOL = Path(__file__).with_name("p01_release_1221.md")
ARMS = ("four", "three", "confirm", "open", "rim", "complete")


def decision(probs):
    eq.arms.allow(probs)
    high = max(probs.values())
    best = [v for v in probs if probs[v] == high]
    return best[0] if len(best) == 1 else "unclear"


def rule(votes, method):
    live, rim = votes["live"], votes["rim"]
    sure = live == rim == "yes"
    if method in ("four", "three"):
        return sure and votes["made"] == "yes" and (method == "three" or votes["edit"] == "yes"), None
    if method not in ARMS:
        raise ValueError("Unknown follow-up policy")
    trigger = live != "no" and rim != "no" if method == "open" else rim == "yes" if method == "rim" else sure
    if not trigger:
        return False, None
    return None, "complete" if method == "complete" else "outcome"


def select(bank, follow, method):
    kept = []
    questions = []
    for i in range(1, len(bank) - 1):
        use, q = rule({k: decision(v) for k, v in bank[i].items()}, method)
        if q is not None:
            questions.append(i)
            use = decision(follow[q]["table"][str(i)]["p"]) == "yes"
        if use:
            kept.append(i)
    return dict(kept=kept, extra=questions)


def inputs():
    job.old.check_resource()
    seal, answers = job.locked()
    _, gates, _ = job.base.locked()
    earlier = prior.frozen()
    stock = job.prior.previous.prior()
    for root in (eq.rev.DEST, job.prior.previous.ROOT, job.prior.ROOT, job.ROOT):
        for tag, row in read(root / "plans.json")["plans"].items():
            stock.setdefault(digest(row["cuts"]), [root.name, tag])
    obs = read(eq.rev.ROOTS["manual"] / "scores.json")["rows"]
    return (
        dict(
            source=seal["source"],
            program=file_digest(__file__),
            protocol=file_digest(PROTOCOL),
            old=digest(earlier),
            gates=digest(gates),
            answers=digest(answers),
            stock=digest(stock),
            obs=digest(obs),
            cutter=file_digest(eq.arms.__file__),
        ),
        obs,
        gates["banks"],
        answers["runs"],
        stock,
    )


def freeze():
    seal, obs, banks, runs, stock = inputs()
    plans, aliases, details, empty = {}, {}, {}, []
    for k in job.prior.SEEDS:
        for method in ARMS:
            details[k + "_" + method] = select(banks[k], runs, method)
    details["outcome_only"] = dict(
        kept=[i for i in range(1, len(obs) - 1) if decision(runs["outcome"]["table"][str(i)]["p"]) == "yes"],
        extra=list(range(1, len(obs) - 1)),
    )
    for name, row in details.items():
        if not row["kept"]:
            empty.append(name)
            continue
        rec = eq.arms.plan(obs, row["kept"])
        if name.endswith("_four"):
            old = read(eq.rev.DEST / "plans.json")["plans"][name[:-5] + "_base"]
            if rec != old:
                raise ValueError("Old choice not reproduced")
        token = digest(rec["cuts"])
        if token in stock:
            aliases[name] = stock[token]
        else:
            plans[name] = rec
            stock[token] = [ROOT.name, name]
        row["signature"] = token
        print(
            name,
            len(row["extra"]),
            len(row["kept"]),
            len(rec["cuts"]),
            rec["seconds"],
            aliases.get(name, "fresh"),
        )
    data = dict(seal=seal, details=details, plans=plans, aliases=aliases, empty=empty)
    save(ROOT / "plans.json", data)
    save(ROOT / "lock.json", dict(plans=digest(data)))


def locked():
    existing = read(ROOT / "plans.json")
    provenance, obs, *_ = inputs()
    if (
        provenance != existing["seal"]
        or read(ROOT / "lock.json") != dict(plans=digest(existing))
        or set(existing["details"])
        != set(existing["plans"]) | set(existing["aliases"]) | set(existing["empty"])
    ):
        raise ValueError("Changed records")
    return existing, obs


def export():
    data, _ = locked()
    source = eq.pilot.inputs("P01")[0]
    if file_digest(source) != data["seal"]["source"]:
        raise ValueError("Different material")
    if data["plans"]:
        eq.rev.export(source, data["plans"], ROOT, workers=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("plan", "export"))
    if parser.parse_args().mode == "plan":
        freeze()
    else:
        export()
