"""Check the already locked grids against local development evidence and the rendered media."""

import argparse
from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local_p05, story_cues, story_evidence, story_factors_eval
from . import story_link as trial
from . import story_link_plan as plan
from .local_p01_arms import check_time


def counts(rows):
    return {k: sum(plan.film._evidence(r, k) > 0 for r in rows) for k in rows[0]["scores"]}


def joint(yes, control):
    n = len(yes) + 1
    for data, condition in ((yes, "near"), (control, "far")):
        if [[r["a"], r["b"]] for r in data] != trial.layout(n, condition):
            raise ValueError("Wrong paired control")
    result = {}
    for k in (*trial.JOINT, "gate"):

        def affirmed(r, key=k):
            return plan.active(r) if key == "gate" else plan.film._evidence(r, key) > 0

        actual = list(map(affirmed, yes))
        alt = list(map(affirmed, control))
        result[k] = dict(
            near=sum(actual),
            far=sum(alt),
            near_only=sum(x and not y for x, y in zip(actual, alt, strict=True)),
            far_only=sum(y and not x for x, y in zip(actual, alt, strict=True)),
        )
        if k != "gate":
            result[k]["mean_delta"] = mean(
                r["scores"][k]["yes"] - s["scores"][k]["yes"] for r, s in zip(yes, control, strict=True)
            )
    return result


def used(code, p):
    if not p:
        return []
    if code == "P05":
        return [c["rows"][1][0] for c in p["chapters"] if c["rows"][1][0] == c["rows"][0][1] + 1]
    beats = p["beats"]
    return [
        b["index"]
        for a, b in zip(beats[:-1], beats[1:], strict=True)
        if b["index"] == a["index"] + 1 and a["end"] == b["start"]
    ]


def summarize(code, item, flags, marks):
    p = item["plan"]
    m = story_factors_eval.metrics(code, p, marks)
    edges = used(code, p)
    m.update(joins=edges, accepted=[i for i in edges if flags[i]], clips=len(p["cuts"]) if p else 0)
    if p:
        m["sequence"] = plan.physical(p)
        if code == "P08":
            beats = p["beats"]
            m["affirmed"] = sum(b["supported"] for b in beats)
            m["supplements"] = sum(b["role"] == "supplement" for b in beats)
        else:
            m["by_chapter"] = story_cues.measure(p, marks)["chapters"]
    return m


def comparison(base, treatment):
    p, q = base["plan"], treatment["plan"]
    if not p or not q:
        return None
    return dict(same=plan.physical(p) == plan.physical(q), iou=local_p05.overlap(p["cuts"], q["cuts"])["iou"])


def changed_roles(rows):
    out = {}
    for name in trial.ORIGINS:
        old = rows[name]
        new = rows[name + "_visible"]
        out[name] = {}
        for key in ("playable", "story"):

            def option(r, k=key):
                p = r["scores"][k]
                return sorted(a for a in p if p[a] == max(p.values()))

            out[name][key] = sum(option(a) != option(b) for a, b in zip(old, new, strict=True))
    return out


def review(code):
    check_time()
    grid, deliveries = plan.grid(code)
    rows = plan.sources(code)[0]
    marks = story_evidence.examples(code)
    folder = trial.ROOT / code / "delivery"
    audit = read(folder / "evidence.json")
    receipts = read(folder / "movies.json")
    if (
        audit["official"]
        or audit["evidence"] != digest(marks)
        or audit["plan"] != digest(deliveries)
        or set(audit["results"]) != set(deliveries)
        or set(receipts) != set(deliveries)
    ):
        raise ValueError("Unverified delivery")
    for name, r in receipts.items():
        result = audit["results"][name]["physical"]
        if r["sha256"] != result["sha256"] or file_digest(r["path"]) != r["sha256"] or not result["min_ncc"]:
            raise ValueError("Playback verification missing")
    arms = trial.PAIRS + (trial.EVIDENCE if code == "P08" else ())
    costs = {key: read(trial.ROOT / code / key / "record.json")["response"]["cost"] for key in arms}
    unique = {r["key"] for k in arms for r in rows[k]}
    if len(unique) != sum(c["calls"] for c in costs.values()):
        raise ValueError("Duplicate request keys")
    edits = grid["edits"]
    metrics = {k: summarize(code, it, grid["gates"]["real"], marks) for k, it in edits.items()}
    contrasts = {}
    for label, item in edits.items():
        if item["rule"] != "always":
            continue
        group = label.removesuffix("_always")
        contrasts[group] = {rule: comparison(item, edits[f"{group}_{rule}"]) for rule in plan.RULES[1:]}
    res = dict(
        code=code,
        scope="development",
        official=False,
        grid=digest(grid),
        audit=digest(audit),
        costs=costs,
        observations={k: counts(v) for k, v in rows.items() if k not in trial.PAIRS},
        matched=joint(rows["near"], rows["far"]),
        metrics=metrics,
        compared_with_always=contrasts,
        diagnostic_marks=len(marks),
        unique_media=len({r["sha256"] for r in receipts.values()}),
    )
    if code == "P08":
        res["unchanged_question_flips"] = changed_roles(rows)
        res["eligible_as_supplement"] = {
            k: [
                i
                for i, r in enumerate(v)
                if all(plan.film._evidence(r, s) > 0 for s in ("playable", "story"))
            ]
            for k, v in rows.items()
            if k not in trial.PAIRS
        }
    return res


def run():
    for code in trial.CODES:
        plan.grid(code)
    reports = {code: review(code) for code in trial.CODES}
    save(trial.ROOT / "diagnostic.json", reports)
    for code, r in reports.items():
        print(code, r["matched"], r.get("unchanged_question_flips"))
        for k, contrasts in r["compared_with_always"].items():
            print(k, [r["metrics"][f"{k}_{rule}"]["whole"] for rule in plan.RULES], contrasts["real"])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("action", choices=("audio", "diagnostic"))
    cli.add_argument("--code", choices=trial.CODES)
    args = cli.parse_args()
    if args.action == "audio":
        if not args.code:
            cli.error("Audio audit requires --code")
        for code in trial.CODES:
            plan.grid(code)
        story_evidence.audit(trial.ROOT / args.code / "delivery", args.code)
    else:
        run()
