"""Attribute P05 choices after locking, including which chapter questions match the actual playback."""

from collections import Counter
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest

from . import story_chapters_view as ui
from . import story_preview_select as plan
from . import story_sense_facts as facts

job = plan.job


def meets(before, new):
    if set(before) != set(new) or len(before) != 5 or "330" not in new:
        raise ValueError("Need the five budgets")
    return (
        new["330"][1] > before["330"][1]
        and new["330"][0] >= before["330"][0]
        and all(sum(r[j] for r in new.values()) >= sum(r[j] for r in before.values()) for j in (0, 1))
    )


def topic_choices(meta, runs):
    _, rows = job.grid.inputs()
    refs = ui.evidence.examples("P05")
    anchors = {}
    for ids in job.units(meta["menus"])["joint"]:
        cuts = [[rows[i]["start"], rows[i]["end"]] for i in ids]
        covered = facts.group(ui.evidence.trace(cuts, refs)["complete"])["pairs"]
        names = {q[0] for q in covered}
        if len(names) != 1:
            continue
        (topic,) = names
        expected = job.TOPICS["ABC".index(topic)]
        traces = {}
        for mode in job.MODES:
            for order in plan.ORDERS:
                probs = plan.score_pair(ids, runs, mode, order)
                greatest = max(probs[q] for q in job.TOPICS)
                matched = [q for q in job.TOPICS if probs[q] == greatest]
                traces[mode + "_" + order] = dict(probs=probs, choice=matched, correct=matched == [expected])
        anchors[job.version_key(ids)] = dict(witness=covered, expected=expected, traces=traces)
    return anchors


def main():
    job.ctx.check_resource()
    meta, answers, data = plan.frozen()
    old = job.grid.task.frozen()
    timeline, results, reels, receipt = ui.verify_archive(job.grid.task)
    refs = ui.evidence.examples("P05")
    series = {}
    files = {}
    for t, states in data["timelines"].items():
        job.ctx.check_resource()
        record = {}
        for choice, ids in meta["menus"][t].items():
            name = ids["labels"][0]
            details = old["timelines"][t][name]
            if ids["hash"] != digest(details["plan"]) or ids["ids"] != details["trace"]["path"]:
                raise ValueError("Menu changed")
            measured = facts.interview(details["plan"], refs)
            if t == "330":
                ui.verify_key(timeline[name], name, details["plan"], results[name], reels[name], receipt)
                if (
                    file_digest(Path(reels[name]["path"])) != reels[name]["sha256"]
                    or measured["chapter"] != results[name]["chapter"]
                ):
                    raise ValueError("Physical edit or chapter mismatch")
                files[choice] = reels[name]
            record[choice] = measured["chapter"]
        for k, id_ in states["choices"].items():
            series.setdefault(k, {})[t] = record[id_]["counts"][1:]
            if k in states["scores"] and plan.best(states["scores"][k]["menu"]) != id_:
                raise ValueError("Unexpected chosen version")
    tests = {}
    for mode in plan.ORDERS:
        main_key = "joint_" + mode
        tests[mode] = {
            tag: meets(series[tag], series[main_key])
            for tag in [k + "_" + mode for k in plan.ARMS if k != "joint"] + list(plan.BASE)
        }
    probes = topic_choices(meta, answers["runs"])
    good = Counter(k for item in probes.values() for k, r in item["traces"].items() if r["correct"])
    print("eligible", len(probes), dict(good))
    for key, v in series.items():
        c = data["timelines"]["330"]["choices"][key]
        print(key, list(v.values()), meta["menus"]["330"][c]["labels"])
    print("tests", tests)
    save(
        plan.ROOT / "comparison.json",
        dict(
            official=False,
            known=True,
            plans=digest(data),
            references=digest(refs),
            probes=probes,
            summary=series,
            checked=files,
            tests=tests,
        ),
    )


if __name__ == "__main__":
    main()
