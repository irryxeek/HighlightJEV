"""Development check: preserve the last strongly supported coda without replacing the main resolution."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import pilot, render


def extend(plan, rows):
    total = sum(b - a for a, b in plan["cuts"])
    last = plan["cuts"][-1][1]
    for i in reversed(range(len(rows))):
        r = rows[i]
        if r["start"] < last:
            break
        if min(r["scores"][role]["yes"] for role in ("ending", "story")) <= 0.5:
            continue
        duration = total + r["end"] - r["start"]
        if duration > 300:
            break
        return dict(
            cuts=plan["cuts"] + [[r["start"], r["end"]]],
            duration=duration,
            coda=i,
            prior_review_needed=plan["review_needed"],
        )
    return None


def main():
    folder = pilot.ROOT / "P08"
    source, _, _, meta = pilot.inputs("P08")
    seal = read(folder / "inputs.json")
    baseline = read(folder / "plan.json")
    scores = read(folder / "scores.json")
    if (
        seal["meta"] != meta
        or digest(scores["rows"]) != baseline["decisions"]
        or baseline["seal"] != digest(seal)
        or scores["seal"] != digest(seal)
    ):
        raise ValueError("Changed parent")
    updated = extend(baseline["plan"], scores["rows"])
    if updated is None:
        print("No independent coda within budget")
        return
    path = pilot.ROOT / "P08_coda"
    save(path / "plan.json", dict(parent=digest(baseline), plan=updated, policy=file_digest(__file__)))
    track = render.render(source, updated["cuts"], path / "submission/result.mp4")
    save(path / "delivery.json", dict(trace=track, official_score=None))
    print(updated["coda"], track["duration"])


if __name__ == "__main__":
    main()
