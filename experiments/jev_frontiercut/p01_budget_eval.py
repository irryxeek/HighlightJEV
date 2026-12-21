"""Read-only pairing of physically rendered reels against four local reference versions."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_budget as job
from . import p01_watch as watch
from .local_p01_summary import BASE, REFERENCES
from .offline_p01 import REVISION

ARMS = {
    "uncut": ("p01", ""),
    "locator": ("move", "_jev"),
    "uniform": ("move", "_uniform"),
    "locator_shift": ("move", "_shift"),
    **{s: (job.ROOT.name, "_" + s) for s in ("one", "two", "one_shift", "two_shift")},
}


def scores(bank, arm, expected):
    source, suffix = ARMS[arm]
    tag = bank + suffix
    folder, name, plan = watch.resolve(source, tag)
    report = read(folder / "summary.json")
    item = report["results"][name]
    cuts, strict, events, video, sha, uri = watch.records(source, tag)
    if (
        report["official"]
        or report["revision"] != REVISION
        or report["scope"] != "local-only"
        or report["reference_sha256"]
        != {k: file_digest(BASE / "reference" / f"{k}.json") for k in REFERENCES}
        or sha != item["video_sha256"]
        or file_digest(video) != sha
        or item["scores"]["strict"] != strict
        or cuts != plan["cuts"]
        or (source == job.ROOT.name and digest(cuts) != expected[tag])
        or item["clips"] != len(cuts)
        or abs(item["seconds"] - sum(b - a for a, b in cuts)) > 0.06
        or (arm != "uncut" and abs(item["seconds"] - job.LENGTHS[bank]) > 0.06)
    ):
        raise ValueError("Mismatched source, cut or reference")
    return dict(
        uri=uri, sha=sha, edl=cuts, seconds=item["seconds"], results=item["scores"], strict_events=events
    )


def contrast(old, new):
    return dict(
        gained=sorted(set(new["passed"]) - set(old["passed"])),
        lost=sorted(set(old["passed"]) - set(new["passed"])),
        score=round(new["score"] - old["score"], 3),
        useful=round(new["metrics"]["useful_seconds"] - old["metrics"]["useful_seconds"], 3),
    )


def changes(values, method):
    current = values[method]
    checks = {k: contrast(values[k], current) for k in ("uncut", "locator", "uniform", method + "_shift")}
    ok = not checks["uncut"]["lost"] and all(
        checks[k]["score"] > 0 for k in ("locator", "uniform", method + "_shift")
    )
    return dict(comparisons=checks, pass_rule=ok)


def review():
    frame = job.build()
    data = {}
    for bank in job.LENGTHS:
        group = frame["details"][bank]
        arms = {m: scores(bank, m, group["signatures"]) for m in ARMS}
        if len({len(a["edl"]) for a in arms.values()}) != 1:
            raise ValueError("Number of clips changed")
        delta = {}
        for ref in REFERENCES:
            by_method = {k: v["results"][ref] for k, v in arms.items()}
            delta[ref] = {k: changes(by_method, k) for k in ("one", "two")}
        data[bank] = dict(arms=arms, contrasts=delta)
        print(bank, "strict reference", flush=True)
        for m, v in arms.items():
            s = v["results"]["strict"]
            print(
                m,
                v["seconds"],
                len(s["passed"]),
                s["metrics"]["useful_seconds"],
                [v["results"][r]["score"] for r in REFERENCES],
                s["passed"],
                flush=True,
            )
    out = dict(development=True, official=False, source=digest(frame), methods=data)
    save(job.ROOT / "comparison.json", out)
    return out


if __name__ == "__main__":
    review()
