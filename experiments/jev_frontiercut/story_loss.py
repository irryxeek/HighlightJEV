"""After selection, locate the gap between assigning the right chapter and editing a useful cut."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import local_p05 as reference
from . import pilot
from . import story_allocate as model
from . import story_allocation as allocation
from . import story_cues as cues
from . import story_evidence as evidence
from .local_p01_arms import check_time


def aligned(ranges, windows):
    return reference.overlap(ranges, windows)["intersection_seconds"]


def top(values):
    best = max(values.values())
    names = [k for k, v in values.items() if v == best]
    return names[0] if len(names) == 1 else "tie"


def compare(old, answers, cl, role, ref):
    windows = [[r["start"], r["end"]] for r in old]
    legal = cues.spans(old, role, 0, "none")
    proposals = [[windows[i][0], windows[j][1]] for i, j, _ in legal]
    data = []
    for i, (r, v) in enumerate(zip(old, answers, strict=True)):
        start, end = windows[i]
        p = {k: r["scores"][k]["yes"] for k in cues.ROLES}
        q = v["mean"]
        data.append(
            dict(
                i=i,
                x=[start, end],
                support=aligned(ref, [[start, end]]),
                manual=top(p),
                joint=top({k: q[k] for k in cues.ROLES}),
                with_skip=top(q),
                probability=q[role],
                manual_yes=p[role],
            )
        )

    def keep(group):
        return [row["x"] for row in data if row[group] == role]

    retained = {}
    for arm in ("manual", "joint", "centered", "single", "constant"):
        ch = next(item for item in cl[arm]["chapters"] if item["id"] == role)
        z = "manual" if arm == "manual" else "with_skip"
        cuts = ch["cuts"]
        matches = reference.overlap(ref, keep(z))["intersections"]
        retained[arm] = dict(
            selected=reference.seconds(cuts),
            in_reference=aligned(ref, cuts),
            correct_assignment_in_selected=aligned(keep(z), cuts) if arm in ("manual", "joint") else None,
            aligned_selected_in_reference=aligned(matches, cuts) if arm in ("manual", "joint") else None,
            rows=ch["rows"],
        )
    highest = sorted(data, key=lambda x: -x["probability"])[:6]
    return dict(
        total_ref=reference.seconds(reference.union(ref)),
        in_candidates=aligned(ref, windows),
        in_legal_span=aligned(ref, proposals),
        top_match={k: aligned(ref, keep(k)) for k in ("manual", "joint", "with_skip")},
        chosen=retained,
        highest=highest,
        rows=data,
    )


def rollup(summary):
    def total(f):
        return round(sum(f(x) for x in summary.values()), 5)

    return dict(
        ref=total(lambda x: x["total_ref"]),
        in_candidates=total(lambda x: x["in_candidates"]),
        legal=total(lambda x: x["in_legal_span"]),
        top={k: total(lambda x, k=k: x["top_match"][k]) for k in ("manual", "joint", "with_skip")},
        edit={
            k: {
                s: total(lambda x, k=k, s=s: x["chosen"][k][s])
                for s in (
                    "selected",
                    "in_reference",
                    "correct_assignment_in_selected",
                    "aligned_selected_in_reference",
                )
            }
            for k in ("manual", "joint")
        },
    )


def run():
    check_time()
    root = model.ROOT / "P05"
    data, answers, _ = allocation.checked("P05")
    rows = read(pilot.ROOT / "P05" / "scores.json")["rows"]
    if digest(rows) != data["roles"]:
        raise ValueError("Original role answers changed")
    labels = evidence.examples("P05")
    cl = data["variants"]["lexicon_free"]
    summary = {}
    for letter, role in zip("ABC", cues.ROLES, strict=True):
        ref = [v for k, v in labels.items() if k.startswith(letter)]
        section = compare(rows, answers["rows"], cl, role, ref)
        summary[role] = section
        print(role, section["total_ref"], section["top_match"], [r["i"] for r in section["highest"]])
        print(section["chosen"]["joint"])
    report = rollup(summary)
    print(report)
    save(
        root / "attrition.json",
        dict(
            purpose="Retrospective time overlap only",
            official=False,
            source=digest(data),
            labels=digest(labels),
            chapters=summary,
            summary=report,
        ),
    )
    path = model.ROOT / "P08"
    movie, _, _ = allocation.checked("P08")
    variants = movie["variants"]
    bank = evidence.examples("P08")
    first = variants["both"]
    review = {}
    for label, choices in variants.items():
        selected = {}
        for name, x in choices.items():
            eq = first[name]["cuts"] == x["cuts"]
            row = reference.overlap(first[name]["cuts"], x["cuts"])
            selected[name] = dict(
                original=eq,
                retained=row["reference_coverage"],
                first=x["cuts"][0],
                last=x["cuts"][-1],
                evidence=evidence.trace(x["cuts"], bank)["complete"],
            )
        review[label] = selected
        print(label, sum(x["original"] for x in selected.values()), selected["manual"])
    save(
        path / "attrition.json",
        dict(
            purpose="Retrospective time overlap only",
            official=False,
            source=digest(movie),
            labels=digest(bank),
            results=review,
        ),
    )


if __name__ == "__main__":
    run()
