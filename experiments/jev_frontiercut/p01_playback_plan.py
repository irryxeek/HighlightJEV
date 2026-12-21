"""Choose actual basketball edits before loading local event annotations."""

import argparse
from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_playback as study

ROOT = study.ROOT
old = study.old
job = study.job
eq = study.eq
MOVIE = ("ready", "ready_score")


def length(r):
    return r["end"] - r["start"]


def matched(table, keys, chosen, rank):
    if not set(chosen) <= set(keys) or len(set(chosen)) != len(chosen) or len(keys) != len(set(keys)):
        raise ValueError("Invalid choices")
    need = Counter(length(table[k]) for k in chosen)
    selected = []
    for k in sorted(keys, key=lambda i: (-rank[i], table[i]["start"])):
        size = length(table[k])
        if need[size] > 0:
            need[size] -= 1
            selected.append(k)
    if any(need.values()):
        raise ValueError("No equal-length control")
    return sorted(selected, key=lambda i: table[i]["start"])


def choices(groups, rows, table, prior):
    rank = {k: max(eq.margin(prior[str(i)]["p"]) for i in ids) for k, ids in groups.items()}
    out = {"before": list(groups)}
    for mode in study.SPECS:
        chosen = [k for k in groups if old.decision(rows[mode]["rows"][k]["p"]) == "yes"]
        out[mode] = chosen
        out[mode + "_score"] = matched(table, groups, chosen, rank)
        out[mode + "_early"] = matched(table, groups, chosen, dict.fromkeys(groups, 0))
    return rank, out


def freeze():
    meta, answers = study.locked()
    previous, obs = old.locked()
    _, oldanswers = job.locked()
    stock = old.inputs()[-1]
    for name, plan in previous["plans"].items():
        stock.setdefault(digest(plan["cuts"]), [old.ROOT.name, name])
    plans, aliases, details, empty, ranks = {}, {}, {}, [], {}
    for name, group in meta["piles"].items():
        rank, targets = choices(
            group, answers["both"], meta["table"], oldanswers["runs"]["complete"]["table"]
        )
        ranks[name] = rank
        for mode, which in targets.items():
            key = name + "_" + mode
            ids = sorted(i for k in which for i in group[k])
            plan = eq.arms.plan(obs, ids)
            if plan["cuts"] != [[meta["table"][k][v] for v in ("start", "end")] for k in which]:
                raise ValueError("Reconstructed cut differs")
            h = digest(plan["cuts"])
            details[key] = dict(signature=h, kept=ids, extra=[], keys=which, plan=plan, mode=mode)
            print(key, len(which), plan["seconds"])
            if mode not in MOVIE:
                continue
            if not which:
                empty.append(key)
            elif h in stock:
                aliases[key] = stock[h]
            else:
                plans[key] = plan
                stock[h] = [ROOT.name, key]
    data = dict(
        source=digest(meta),
        responses=digest(answers),
        code=file_digest(__file__),
        details=details,
        plans=plans,
        aliases=aliases,
        empty=empty,
        prior_scores=ranks,
    )
    save(ROOT / "plans.json", data)
    save(ROOT / "lock.json", dict(plans=digest(data)))
    print("new", len(plans), "archived", aliases, "empty", empty)


def locked():
    meta, answers = study.locked()
    data = read(ROOT / "plans.json")
    if (
        digest(meta) != data["source"]
        or digest(answers) != data["responses"]
        or file_digest(__file__) != data["code"]
        or read(ROOT / "lock.json") != dict(plans=digest(data))
    ):
        raise ValueError("Locked recipes changed")
    return data, meta, answers


def export():
    data, meta, _ = locked()
    src = eq.pilot.inputs("P01")[0]
    if file_digest(src) != meta["source"]:
        raise ValueError("Different source")
    if data["plans"]:
        eq.rev.export(src, data["plans"], ROOT, workers=2)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("mode", choices=("plan", "export"))
    if p.parse_args().mode == "plan":
        freeze()
    else:
        export()
