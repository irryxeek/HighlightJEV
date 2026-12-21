"""Join already-locked equal-duration P01 cuts with offline receipts and reference timestamps."""

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_equal as eq
from . import p01_watch as watch
from .local_p01_summary import BASE, REFERENCES
from .offline_p01 import REVISION
from .p01_budget_eval import contrast

METHODS = ("single_yes", "last_yes", "single", "last", "three", "four", "dense")
PAIRS = (
    ("generic", "single"),
    ("generic", "four"),
    ("single_yes", "single"),
    ("last_yes", "last"),
    ("single", "last"),
    ("last", "four"),
    ("three", "four"),
    ("single", "four"),
    ("four", "dense"),
)


def slot(event, obs, cuts, diag, curve):
    t = event["action_s"]
    (center,) = [i for i, r in enumerate(obs) if r["start"] <= t < r["end"]]
    owner = [i for i, (a, b) in zip(sorted(diag["priority"]), cuts, strict=True) if a <= t < b]
    if len(owner) > 1:
        raise ValueError("Duplicate action")
    high = next(
        (
            rank
            for rank, j in enumerate(sorted(range(len(curve)), key=lambda i: (-curve[i], i)), 1)
            if j == center
        ),
        None,
    )
    reason = diag["skipped"].get(str(center))
    status = (
        "core"
        if center in owner
        else "margin"
        if owner
        else "edge"
        if reason == "edge"
        else "overlap"
        if reason is not None
        else "rank"
    )
    if status == "core" and reason is not None:
        raise ValueError("Same slot selected and suppressed")
    fractions = [
        max(0, min(b, event["end_s"]) - max(a, event["start_s"])) / (event["end_s"] - event["start_s"])
        for a, b in cuts
    ]
    return dict(
        core=center,
        raw_rank=high,
        owner=owner[0] if owner else None,
        reason=reason,
        status=status,
        time_fraction=round(sum(fractions), 6),
        continuous_fraction=round(max(fractions, default=0), 6),
    )


def read_plan(tag, data, obs):
    name, k = tag.rsplit("_", 1)
    curve = data["scores"][name]
    n = int(k)
    expected, diag = eq.choose(obs, curve, n)
    folder, actual, recipe = watch.resolve(eq.ROOT.name, tag)
    if expected != recipe or data["details"][tag] != dict(signature=digest(expected["cuts"]), **diag):
        raise ValueError(f"Changed blind selection for {tag}")
    return folder, actual, recipe, diag, curve


def selection(data, obs, events):
    base = {}
    for tag in data["details"]:
        _, _, recipe, diag, curve = read_plan(tag, data, obs)
        positions = {e["id"]: slot(e, obs, recipe["cuts"], diag, curve) for e in events}
        base[tag] = dict(plan=recipe, forced=diag["nonpositive"], positions=positions)
    return base


def inspect(tag, record, folder_name=eq.ROOT.name):
    folder, actual, recipe = watch.resolve(folder_name, tag)
    report = read(folder / "summary.json")
    item = report["results"][actual]
    cuts, strict, events, video, sha, uri = watch.records(folder_name, tag)
    if (
        report["official"]
        or report["scope"] != "local-only"
        or report["revision"] != REVISION
        or report["reference_sha256"]
        != {k: file_digest(BASE / "reference" / f"{k}.json") for k in REFERENCES}
        or file_digest(video) != sha
        or sha != item["video_sha256"]
        or strict != item["scores"]["strict"]
        or cuts != recipe["cuts"]
        or recipe != record["plan"]
        or item["clips"] != len(cuts)
        or abs(item["seconds"] - recipe["seconds"]) > 0.06
        or set(events) != set(record["positions"])
        or set(item["scores"]) != set(REFERENCES)
    ):
        raise ValueError("Stale video, reference or assessment")
    return dict(
        **record, uri=uri, video_sha256=sha, seconds=item["seconds"], scores=item["scores"], events=events
    )


def summarize_pair(start, finish):
    if start["plan"]["seconds"] != finish["plan"]["seconds"]:
        raise ValueError("Mismatched cost")
    a, b = (set(entry["plan"]["kept"]) for entry in (start, finish))
    return dict(
        removed=sorted(a - b),
        inserted=sorted(b - a),
        changes={ref: contrast(start["scores"][ref], finish["scores"][ref]) for ref in REFERENCES},
    )


def banks():
    eq.arms.check_time()
    data = read(eq.ROOT / "plans.json")
    refs = read(BASE / "reference/strict.json")
    audit = read(BASE / "p01_summary.json")
    expected = {
        f"{name}_{k}"
        for k in eq.BUDGETS
        for name in ("generic", *[a + "_" + b for a in ("manual", "auto") for b in METHODS])
    }
    if (
        data["implementation"] != file_digest(eq.__file__)
        or data["protocol"] != file_digest(eq.PROTOCOL)
        or set(data["details"]) != expected
        or len(refs["events"]) != 20
        or refs["input_sha256"] != data["source"]["source"]
        or file_digest(BASE / "reference/strict.json") != audit["reference_sha256"]["strict"]
    ):
        raise ValueError("Protocol or inputs changed")
    obs = read(eq.rev.ROOTS["manual"] / "scores.json")["rows"]
    if digest(obs) != data["source"]["banks"]["manual"]:
        raise ValueError("Different observations")
    return data, selection(data, obs, refs["events"])


def review():
    data, records = banks()
    systems = {}
    for tag, record in records.items():
        eq.arms.check_time()
        row = systems[tag] = inspect(tag, record)
        first = row["scores"]["strict"]
        print(
            tag,
            len(row["forced"]),
            len(first["passed"]),
            first["metrics"]["useful_seconds"],
            [row["scores"][r]["score"] for r in REFERENCES],
            first["passed"],
            flush=True,
        )
    comps = {}
    for k in eq.BUDGETS:
        for p in ("manual", "auto"):
            group = {m: systems[f"{p}_{m}_{k}"] for m in METHODS}
            group["generic"] = systems[f"generic_{k}"]
            comps[f"{p}_{k}"] = {a + "_to_" + b: summarize_pair(group[a], group[b]) for a, b in PAIRS}
    save(
        eq.ROOT / "comparison.json",
        dict(development=True, official=False, source=digest(data), systems=systems, contrasts=comps),
    )


if __name__ == "__main__":
    review()
