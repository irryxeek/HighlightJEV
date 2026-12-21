"""Retrospective readout swaps only. Never render mixed rows or call these predictions."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import story_channels as channel
from . import story_evidence
from . import story_link as trial
from . import story_link_plan as policy
from .local_p01_arms import check_time

MASKS = {"old": 0, "roles": channel.MAIN, "quality": channel.ALL ^ channel.MAIN, "new": channel.ALL}


def impossible_slots(rows):
    """Necessary but not sufficient test, independent of time, eligibility, or ordering."""
    empty = [
        i + 1
        for i, roles in enumerate(policy.film._ARC)
        if all(policy.film._evidence(row, k) <= 0 for row in rows for k in roles)
    ]
    possible = [
        i for i, r in enumerate(rows) if all(policy.film._evidence(r, k) > 0 for k in ("playable", "story"))
    ]
    return dict(empty=empty, possible=possible, certified_impossible=len(empty) > len(possible))


def edges(stats):
    used = []
    rejected = []
    changes = []
    for key, m in stats["metrics"].items():
        if not key.endswith("_always") or not m["valid"]:
            continue
        used.extend(m["joins"])
        rejected.extend(i for i in m["joins"] if i not in m["accepted"])
        changes.append(not stats["compared_with_always"][key.removesuffix("_always")]["real"]["same"])
    return dict(
        configurations=len(changes),
        changed=sum(changes),
        occurrences=len(used),
        unique=len(set(used)),
        rejected=rejected,
    )


def run():
    check_time()
    sealed = read(trial.ROOT / "diagnostic.json")
    for code in trial.CODES:
        if digest(policy.grid(code)[0]) != sealed[code]["grid"]:
            raise ValueError("Unexpected source")
    arms, _, _ = policy.sources("P08")
    grid = policy.grid("P08")[0]
    detail = {}
    for name in trial.ORIGINS:
        old, new = arms[name], arms[name + "_visible"]
        if any(tuple(r["scores"]) != channel.ROLES for r in old + new):
            raise ValueError("Changed question order")
        record = {}
        for which, mask in MASKS.items():
            rows = channel.mixed(old, new, mask)
            p = policy.movie(rows, "fixed", grid["gates"]["always"])
            if which in ("old", "new"):
                base = name + ("_visible" if which == "new" else "")
                if p != grid["edits"][base + "_fixed_always"]["plan"]:
                    raise ValueError("Failed endpoint reconstruction")
            record[which] = p
        detail[name] = record
    doc = dict(
        scope="post hoc, mixed readouts do not represent new responses", source=digest(sealed), plans=detail
    )
    save(trial.ROOT / "readouts.json", doc)
    marks = story_evidence.examples("P08")
    stats = {
        name: {
            key: story_evidence.trace(p["cuts"], marks)["complete"] if p else [] for key, p in group.items()
        }
        for name, group in detail.items()
    }
    report = dict(
        inputs=digest(doc),
        links={code: edges(sealed[code]) for code in trial.CODES},
        complete=stats,
        constraints={a: impossible_slots(rows) for a, rows in arms.items() if a not in trial.PAIRS},
    )
    save(trial.ROOT / "readout_diagnosis.json", report)
    print(report["links"], report["complete"], report["constraints"]["auto"])


if __name__ == "__main__":
    run()
