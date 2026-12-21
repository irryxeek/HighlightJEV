"""Trace evidence after decisions are locked. No model, clip selection or new evaluation."""

from collections import Counter

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from . import p01_remove_eval as ev

BASE = ev.ROOT.parent
DEST = BASE / "viewer/ready_trace.json"


def phase_observations(times, event):
    start, action, end = (event[k] for k in ("start_s", "action_s", "end_s"))
    if (
        not start < action < end
        or not times
        or not all(a < b for a, b in zip(times[:-1], times[1:], strict=True))
    ):
        raise ValueError("Bad reference or PTS")
    mid = (action + end) / 2
    marks = (start, action, mid, end)
    counts = [sum(lo <= t < hi for t in times) for lo, hi in zip(marks[:-1], marks[1:], strict=True)]
    return dict(
        phase_counts=counts, nearest_seconds=min(abs(t - action) for t in times), all_three=all(counts)
    )


def trace(meta, plan, answers, refs, comparison):
    data = {}
    for seed, items in meta["piles"].items():
        cases = {}
        for k in items:
            row = meta["table"][k]
            matches = ev.before.covers([(row["start"], row["end"])], refs)
            if matches != comparison["matched"][k]:
                raise ValueError("Changed cuts")
            times = [f["pts"] for f in row["frames"]]
            probs = answers["both"]["present"]["rows"][k]["p"]
            rule = plan["rule"][k]
            for event in refs:
                uid = event["id"]
                if uid not in matches:
                    continue
                if uid in cases:
                    raise ValueError("Duplicated within a draft")
                cases[uid] = dict(
                    key=k,
                    present=max(probs, key=probs.get),
                    ready=rule["decision"]["ready"],
                    mean=rule["decision"]["mean"],
                    **phase_observations(times, event),
                )
        for mode in ("ready", "mean"):
            if (
                sorted(k for k, val in cases.items() if val[mode])
                != comparison["by_seed"][seed]["timeline"][mode]["phases"]
            ):
                raise ValueError("Changed decisions")
        lost = {i: v for i, v in cases.items() if not v["ready"]}
        data[seed] = dict(
            cases=cases,
            lost=list(lost),
            all_three=sum(v["all_three"] for v in lost.values()),
            max_distance=max((v["nearest_seconds"] for v in lost.values()), default=None),
            present=dict(Counter(v["present"] for v in lost.values())),
            recovered=[i for i, v in lost.items() if v["mean"]],
        )
    return data


def main():
    meta, plan = ev.plan.locked()
    comparison = read(ev.ROOT / "comparison.json")
    events = read(ev.before.audit.audit.BASE / "reference/strict.json")
    if digest(plan) != comparison["plan"] or digest(events) != comparison["reference"]:
        raise ValueError("Mismatched inputs")
    data = trace(meta, plan, read(BASE / "playback/answers.json"), events["events"], comparison)
    save(DEST, dict(comparison=digest(comparison), known=True, official=False, results=data))
    for k, v in data.items():
        print(k, {key: x for key, x in v.items() if key != "cases"})


if __name__ == "__main__":
    main()
