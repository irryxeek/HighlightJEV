"""How much does the JEV first pass matter when the final shot judgment is fixed?"""

from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_shortlist_plan as prior

job = prior.job
eq = job.eq
ROOT = job.ROOT.parent / "depth"
PROTOCOL = Path(__file__).with_name("p01_depth_1221.md")
BUDGETS = (56, 111, 222, 444, 724)
SHIFTED = ("auto", "manual", "generic")
EXTENSIONS = (56, 222, 444)


def rotate(ids, by, n):
    if not 0 <= by < n or len(set(ids)) != len(ids) or not ids or min(ids) < 1 or max(ids) > n:
        raise ValueError("Invalid cyclic shifts")
    return [1 + (i - 1 + by) % n for i in ids]


def choose(ids, scores, count):
    """Equivalent to eq.choose on the 5 s grid, without an ineligible filler."""
    if len(set(ids)) != len(ids) or count <= 0:
        raise ValueError("Invalid pool or length")
    used = set()
    selected = []
    for i in sorted(ids, key=lambda i: (-scores[i], i)):
        if i in used:
            continue
        selected.append(i)
        used.update((i - 1, i, i + 1))
        if len(selected) == count:
            return selected
    raise ValueError("Insufficient eligible shots")


def orders(active, banks, old):
    ranked = {}
    for tag in ("generic", "auto_single", "manual_single"):
        ranked[tag] = sorted(active, key=lambda i: (-old[tag][i], i))
    for k in job.prior.SEEDS:
        group = banks[k]
        ranked[k] = job.base.shortlist(group, len(active))
        for q in ("live", "rim"):
            ranked[k + "_" + q] = sorted(active, key=lambda i: (-eq.margin(group[i][q]), i))
    return ranked


def sources():
    job.old.check_resource()
    sealed, answers = job.locked()
    old = prior.frozen()
    _, stage, _ = job.base.locked()
    coarse = read(eq.ROOT / "plans.json")
    obs = read(eq.rev.ROOTS["manual"] / "scores.json")["rows"]
    if any(o["start"] != 5 * i or o["end"] != 5 * (i + 1) for i, o in enumerate(obs[:-1])):
        raise ValueError("Not the original grid")
    names = sealed["selected"]["all"]
    if names != list(range(1, 725)) or len(obs) != 726:
        raise ValueError("Wrong source")
    order = orders(names, stage["banks"], coarse["scores"])
    for arm, r in order.items():
        if sorted(r) != names or (arm in sealed["selected"] and r[:111] != sealed["selected"][arm]):
            raise ValueError("Initial pool mismatch")
    table = answers["runs"]["outcome"]["table"]
    seal = dict(
        code=file_digest(__file__),
        protocol=file_digest(PROTOCOL),
        answers=digest(answers),
        upstream=digest(old),
        stage=digest(stage),
        coarse=digest(coarse),
        obs=digest(obs),
        source=sealed["source"],
        selector=file_digest(eq.__file__),
    )
    return seal, obs, order, table, old


def freeze():
    seal, obs, order, table, old = sources()
    scores = {int(i): eq.margin(v["p"]) for i, v in table.items()}
    bets = {}
    for name, seq in order.items():
        job.old.check_resource()
        rounds = {}
        for b in BUDGETS:
            pool = seq[:b]
            selected = choose(pool, scores, 17)
            for amount in eq.BUDGETS:
                recipe, trace = eq.choose(obs, prior.mask(len(obs), table, pool), amount)
                if selected[:amount] != trace["priority"] or sorted(selected[:amount]) != recipe["kept"]:
                    raise ValueError("Divergence from the clip editor")
                earlier = ("all" if b == 724 else name) + "_outcome_" + str(amount)
                if (
                    b in (111, 724)
                    and earlier in old["details"]
                    and (dict(signature=digest(recipe["cuts"]), **trace) != old["details"][earlier])
                ):
                    raise ValueError("Different historical cut")
            displaced = []
            if name in SHIFTED:
                displaced = [choose(rotate(pool, r, 724), scores, 17) for r in range(1, 724)]
            rounds[str(b)] = dict(priority=selected, displaced=displaced)
        bets[name] = rounds
    record = dict(
        seal=seal, order=order, decisions=bets, nonpositive=sorted(i for i, v in scores.items() if v <= 0)
    )
    save(ROOT / "plans.json", record)
    save(ROOT / "lock.json", dict(plans=digest(record)))
    print(
        len(bets) * len(BUDGETS),
        "fixed",
        sum(len(s["displaced"]) for p in bets.values() for s in p.values()),
        "time controls",
    )


def locked():
    data = read(ROOT / "plans.json")
    seal, obs, orders, _, _ = sources()
    if (
        data["seal"] != seal
        or data["order"] != orders
        or read(ROOT / "lock.json") != dict(plans=digest(data))
    ):
        raise ValueError("Changed decisions or sources")
    return data, obs


if __name__ == "__main__":
    freeze()
