"""Post-hoc source-only release-location check. No original or reference answer is supplied."""

import argparse
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.valen_flow_backend import decoded_frames

from . import local, p01_edit, pilot, render

OUT = pilot.ROOT / "P01_distance"
GOAL = "Inspect the basketball shooter in chronological pictures. Ignore where the ball lands."
SPEC = {
    "release": (
        "Where was the shooter at the instant the ball LEFT the hands for the scoring attempt? Look for the shooter's body, the restricted lane and the free throw line before the ball reaches the hoop.",
        {
            "yes": "The shooter released immediately beside the basket, under it or on the last step of a layup.",
            "no": "The shooter released a jump shot from a distance, at or beyond the free throw line or out on the perimeter.",
            "unclear": "The release or its distance cannot be verified. Seeing only the ball reach the net is insufficient.",
        },
    )
}


def decide(p):
    if p["no"] > max(p["yes"], p["unclear"]):
        return "far"
    if p["yes"] > max(p["no"], p["unclear"]):
        return "near"
    return "unclear"


def filter_plan(rows, verdicts):
    keep = {z["index"] for z in p01_edit.pick(rows)["kept"]}
    if set(verdicts) != keep or not set(verdicts.values()) <= {"near", "far", "unclear"}:
        raise ValueError("Must recheck every positive exactly once")
    # Identical expansion and merging as in p01_edit.pick. Original answers stay intact.
    cuts = []
    for i in sorted(keep):
        if verdicts[i] == "far":
            continue
        a = max(0, rows[i]["start"] - 3)
        b = min(rows[-1]["end"], rows[i]["end"] + 1.5)
        if cuts and a <= cuts[-1][1]:
            cuts[-1][1] = max(b, cuts[-1][1])
        else:
            cuts.append([a, b])
    return {"cuts": cuts, "seconds": sum(b - a for a, b in cuts)}


def main(measure, export):
    base = pilot.ROOT / "P01"
    source, _, _, meta = pilot.inputs("P01")
    cols = read(base / "scores.json")
    seal = read(base / "inputs.json")
    rows = cols["rows"]
    if digest(seal) != cols["seal"] or seal["meta"] != meta:
        raise ValueError("Changed source")
    selected = p01_edit.pick(rows)
    engine = Cache(measure)
    traces = []
    decisions = []
    tag = dict(
        method=file_digest(__file__),
        protocol=file_digest(Path(__file__).with_suffix(".md")),
        model=engine.model,
        previous=digest(cols),
    )
    frame_dir = OUT / "frames"
    frame_dir.mkdir(exist_ok=True, parents=True)
    for item in selected["kept"]:
        idx = item["index"]
        a, b = rows[idx]["start"], rows[idx]["end"]
        fp = OUT / (str(idx) + ".json")
        if not fp.exists():
            frames = decoded_frames(str(source), [(a, b)], 20, frame_dir, "release")
            save(fp, dict(inputs=tag, frames=frames))
        record = read(fp)
        frames = record["frames"]
        if (
            record["inputs"] != tag
            or len(frames) != 20
            or any(not a <= f["pts"] < b or file_digest(f["path"]) != f["sha256"] for f in frames)
        ):
            raise ValueError("Frame drift")
        state = local.state({"goal": GOAL}, {"before": "", "inside": "", "after": ""}, frames)
        ans, tr = api.call(engine, state, frames, pilot.tasks(SPEC))
        probs = pilot.combine(ans, SPEC)["release"]
        traces.append(tr)
        decisions.append(dict(index=idx, t=a, key=tr["key"], probabilities=probs, verdict=decide(probs)))
    result = filter_plan(rows, {x["index"]: x["verdict"] for x in decisions})
    save(OUT / "plan.json", dict(proof=tag, plan=result, decisions=decisions, cost=trace_summary(traces)))
    print([(r["t"], r["verdict"]) for r in decisions], flush=True)
    if export and result["cuts"]:
        res = render.render(source, result["cuts"], OUT / "submission/result.mp4")
        save(OUT / "delivery.json", dict(trace=res, official_score=None))
        print(res["duration"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--measure", action="store_true")
    p.add_argument("--export", action="store_true")
    a = p.parse_args()
    main(a.measure, a.export)
