"""Read four nonnumerical edit policies and a symmetric distribution over keep, discard and uncertain."""

import argparse
from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_remove as trial

prior = trial.prior
job = trial.job
ROOT = trial.ROOT


def reconcile(keep, remove):
    choice = prior.old.decision
    a, b = choice(keep), choice(remove)
    combined = dict(
        yes=(keep["yes"] + remove["no"]) / 2,
        no=(keep["no"] + remove["yes"]) / 2,
        unclear=(keep["unclear"] + remove["unclear"]) / 2,
    )
    decision = dict(
        ready=a == "yes",
        allow=b == "no",
        veto=b != "yes",
        both=a != "no" or b != "yes",
        mean=choice(combined) == "yes",
    )
    scores = dict(
        ready=keep["yes"] - keep["no"],
        allow=remove["no"] - remove["yes"],
        mean=combined["yes"] - combined["no"],
    )
    return dict(slots=a + "_" + b, combined=combined, decision=decision, scores=scores)


def freeze():
    data, meta, original, old = trial.locked()
    _, obs = prior.old.locked()
    rule = {
        k: reconcile(original["both"]["ready"]["rows"][k]["p"], v["p"]) for k, v in data["answers"].items()
    }
    stats = dict(Counter(x["slots"] for x in rule.values()))
    print("votes", stats)
    stock = prior.old.inputs()[-1]
    for base in (prior.old.ROOT, prior.ROOT):
        for k, p in read(base / "plans.json")["plans"].items():
            stock.setdefault(digest(p["cuts"]), [base.name, k])
    schedules, plans, aliases, empty = {}, {}, {}, []
    for seed, group in meta["piles"].items():
        orders = {}
        for k in group:
            present = original["both"]["present"]["rows"][k]["p"]
            orders[k] = dict(
                **rule[k]["scores"],
                prior=old["prior_scores"][seed][k],
                present=present["yes"] - present["no"],
                early=-meta["table"][k]["start"],
            )
        choices = {}
        for mode in ("ready", "allow", "veto", "both", "mean"):
            ids = [k for k in group if rule[k]["decision"][mode]]
            kept = sorted(i for k in ids for i in group[k])
            p = trial.eq.arms.plan(obs, kept)
            if (
                p["cuts"] != [[meta["table"][k][field] for field in ("start", "end")] for k in ids]
                or mode == "ready"
                and p != old["details"][seed + "_ready"]["plan"]
            ):
                raise ValueError("Different playback than intended")
            h = digest(p["cuts"])
            choices[mode] = dict(keys=ids, plan=p, kept=kept, signature=h, extra=[])
            if mode == "mean":
                name = seed + "_combined"
                if not kept:
                    empty.append(name)
                elif h in stock:
                    aliases[name] = stock[h]
                else:
                    plans[name] = p
                    stock[h] = [ROOT.name, name]
            print(seed, mode, len(ids), p["seconds"])
        schedules[seed] = dict(choices=choices, orders=orders)
    doc = dict(
        code=file_digest(__file__),
        data=digest(data),
        rule=rule,
        stats=stats,
        schedules=schedules,
        plans=plans,
        aliases=aliases,
        empty=empty,
    )
    save(ROOT / "plans.json", doc)
    save(ROOT / "lock.json", dict(plans=digest(doc)))


def locked():
    data, meta, _, _ = trial.locked()
    doc = read(ROOT / "plans.json")
    if (
        doc["data"] != digest(data)
        or doc["code"] != file_digest(__file__)
        or read(ROOT / "lock.json") != dict(plans=digest(doc))
    ):
        raise ValueError("Changed disposition")
    return meta, doc


def export():
    meta, doc = locked()
    if doc["plans"]:
        src = trial.eq.pilot.inputs("P01")[0]
        if file_digest(src) != meta["source"]:
            raise ValueError("Source drift")
        trial.eq.rev.export(src, doc["plans"], ROOT, workers=2)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("plan", "export"))
    if p.parse_args().mode == "plan":
        freeze()
    else:
        export()
