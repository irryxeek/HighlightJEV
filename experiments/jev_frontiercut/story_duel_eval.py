"""Evaluate locked duels against complete chapter evidence, including reversed display order."""

from collections import Counter
from pathlib import Path
from statistics import fmean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_duel_select as selected
from . import story_preview_eval as previous

trial = selected.trial
job = trial.job
ui = previous.ui
facts = previous.facts
CONTROLS = ("joint", "single")
ALL = (*selected.MODES, *CONTROLS)


def full(ids, j, rows, refs):
    cuts = [[rows[i]["start"], rows[i]["end"]] for i in ids]
    return facts.group([k for k in ui.evidence.trace(cuts, refs)["complete"] if k.startswith("ABC"[j])])


def paired(counts, margins):
    if len(counts) != 2 or any(n < 0 for n in counts) or set(margins) != set(ALL):
        raise ValueError("Wrong comparison")
    delta = counts[0] - counts[1]
    return {
        k: ("equal" if not delta else "right" if v * delta > 0 else "wrong" if v * delta < 0 else "tied")
        for k, v in margins.items()
    }


def audit_pair(meta, decisions, runs, rows, refs):
    traces = {}
    for key, pair in meta["matches"].items():
        j = pair["chapter"]
        q = job.TOPICS[j]
        versions = [pair[x] for x in "AB"]
        witnesses = [full(ids, j, rows, refs) for ids in versions]
        counts = [x["counts"][2] for x in witnesses]
        probs = {
            mode: [trial.policy.score_pair(ids, runs, mode, "both")[q] for ids in versions]
            for mode in CONTROLS
        }
        margins = {**decisions[key]["scores"], **{k: a - b for k, (a, b) in probs.items()}}
        traces[key] = dict(
            witnesses=witnesses,
            probabilities=probs,
            margins=margins,
            chapter=j,
            judgments=paired(counts, margins),
        )
    return traces


def diagnostic(traces, keys, decisions):
    counter = {m: dict(Counter(traces[k]["judgments"][m] for k in keys)) for m in ALL}
    changed = {}
    for mode in CONTROLS:
        changed[mode] = dict(
            Counter(traces[k]["judgments"][mode] + "_" + traces[k]["judgments"]["both"] for k in keys)
        )
    return dict(
        n=len(keys),
        outcomes=counter,
        transitions=changed,
        positions=dict(Counter(decisions[k]["status"] for k in keys)),
        means={m: fmean(traces[k]["margins"][m] for k in keys) for m in ALL} if keys else {},
    )


def main():
    trial.ctx.check_resource()
    meta, answers, locked = selected.frozen()
    menu, earlier, old_plans = trial.policy.frozen()
    if meta["prior"] != digest(old_plans):
        raise ValueError("Mismatched experiment")
    prior = read(trial.policy.ROOT / "comparison.json")
    old = job.grid.task.frozen()
    timeline, results, reels, receipt = ui.verify_archive(job.grid.task)
    refs = ui.evidence.examples("P05")
    _, rows = job.grid.inputs()
    if (
        prior["plans"] != digest(old_plans)
        or prior["references"] != digest(refs)
        or digest(rows) != menu["evidence"]
    ):
        raise ValueError("Reference or controls changed")
    decisions = {k: selected.compare(v) for k, v in answers.items()}
    if locked["decisions"] != decisions:
        raise ValueError("Score mismatch")
    traces = audit_pair(meta, decisions, earlier["runs"], rows, refs)
    measured, series, checked, summaries = {}, {}, {}, {}
    for t, phase in locked["phases"].items():
        trial.ctx.check_resource()
        options = menu["menus"][t]
        computed = selected.tournament(options, decisions)
        if any(computed[k] != phase[k] for k in computed):
            raise ValueError("Locked decisions changed")
        tab = {}
        for version, info in options.items():
            name = info["labels"][0]
            details = old["timelines"][t][name]
            recipe = details["plan"]
            if info["hash"] != digest(recipe) or info["ids"] != details["trace"]["path"]:
                raise ValueError("Timeline mismatch")
            value = facts.interview(recipe, refs)["chapter"]
            for j in range(3):
                chunk = full(info["ids"][2 * j : 2 * j + 2], j, rows, refs)
                if chunk["examples"] != [v for v in value["examples"] if v.startswith("ABC"[j])]:
                    raise ValueError("Pair does not reproduce chapter")
            tab[version] = value
            if t == "330":
                ui.verify_key(timeline[name], name, recipe, results[name], reels[name], receipt)
                if (
                    file_digest(Path(reels[name]["path"])) != reels[name]["sha256"]
                    or reels[name] != prior["checked"][version]
                    or results[name]["chapter"] != value
                ):
                    raise ValueError("Archived video and choice disagree")
                checked[version] = reels[name]
        measured[t] = tab
        for mode in ALL:
            if mode in CONTROLS:
                k = mode + "_both"
                version = old_plans["timelines"][t]["choices"][k]
                if tab[version]["counts"][1:] != prior["summary"][k][t]:
                    raise ValueError("Changed baseline")
            else:
                version = phase["choices"][mode]
            series.setdefault(mode, {})[t] = tab[version]["counts"][1:]
        summaries[t] = diagnostic(traces, phase["used"], decisions)
    summaries["all"] = diagnostic(traces, sorted(traces), decisions)
    for j in range(3):
        summaries["ABC"[j]] = diagnostic(
            traces, [k for k, v in traces.items() if v["chapter"] == j], decisions
        )
    totals = summaries["all"]["outcomes"]
    criteria = {
        mode: dict(
            versions=previous.meets(series[mode], series["both"]),
            pairs=totals["both"].get("right", 0) > totals[mode].get("right", 0),
        )
        for mode in CONTROLS
    }
    passed = all(all(v.values()) for v in criteria.values())
    save(
        trial.ROOT / "comparison.json",
        dict(
            official=False,
            known=True,
            plans=digest(locked),
            prior=digest(prior),
            references=digest(refs),
            traces=traces,
            summaries=summaries,
            versions=measured,
            checked=checked,
            summary=series,
            criteria=criteria,
            passed=passed,
        ),
    )
    print("all", totals)
    for key, v in series.items():
        print(key, list(v.values()))
    print(criteria, "passed", passed)


if __name__ == "__main__":
    main()
