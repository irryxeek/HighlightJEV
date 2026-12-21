"""Offline-only, post-selection inspection of P01 reels against a local reference."""

import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_shift, pilot
from .local_p01_arms import BASE, check_time
from .local_p01_summary import BASELINES, checked_events
from .recheck_explorer import DEST, WORK, events, preview, verify

BANKS = {
    "manual_base": "手写四问",
    "manual_dense": "手写四问＋段内加密",
    "auto_context": "自动填题＋前后画面",
}
VARIANTS = (
    ("p01", "", "未裁短"),
    ("adaptive", "_jev", "能否剪掉"),
    ("keep", "_inverse_only_jev", "是否必留"),
    ("move", "_jev", "定位起止"),
)


def resolve(folder, tag):
    visited = set()
    while (folder, tag) not in visited:
        visited.add((folder, tag))
        root = WORK / folder
        index = read(root / "plans.json")
        if tag in index["plans"]:
            return root, tag, index["plans"][tag]
        folder, tag = index["aliases"][tag]
    raise ValueError("Circular edit reference")


@lru_cache(maxsize=48)
def records(folder, tag):
    root, tag, plan = resolve(folder, tag)
    report = read(root / "summary.json")
    ref = read(BASE / "reference/strict.json")
    stamp = file_digest(BASE / "reference/strict.json")
    if report["official"] or report["reference_sha256"]["strict"] != stamp:
        raise ValueError("Wrong local reference")
    result = report["results"][tag]
    name = result["receipt"]
    movie = read(root / "movies.json")[name]
    sha = movie["sha256"]
    if sha != result["video_sha256"] or movie["cuts"] != digest(plan["cuts"]) or tag not in movie["uses"]:
        raise ValueError("Stale cut list")
    url = verify(movie["path"], sha)
    part = "original" if movie["archived"] and name in BASELINES else name
    directory = BASE if movie["archived"] else root
    manifest = read(directory / "scores" / f"{part}_strict" / "summary.json")
    strict = result["scores"]["strict"]
    (row,) = [r for r in manifest["results"] if r["system"] == name]
    if (
        manifest["official"]
        or manifest["reference"]["sha256"] != stamp
        or row["candidate_sha256"] != sha
        or row["status"] != "scored"
        or row["source_sha256"] != ref["input_sha256"]
        or row["score"] != strict["score"]
        or checked_events(row, ref) != strict["passed"]
    ):
        raise ValueError("Wrong scoring trace")
    return plan["cuts"], strict, {e["id"]: e for e in row["events"]}, Path(movie["path"]), sha, url


def timeline(cuts):
    position = 0.0
    out = []
    for a, b in cuts:
        if not 0 <= a < b or not math.isfinite(b):
            raise ValueError("Bad source span")
        out.append((a, b, round(position, 6)))
        position += b - a
    return out


def point(blocks, t):
    # A present sample on the edit list can still fall outside the scorer's visual match.
    for a, b, offset in blocks:
        if a <= t < b:
            return round(offset + t - a, 5)
    return None


def sections(blocks, a, b):
    return [dict(src=[x, y], out=[t, round(t + y - x, 5)]) for x, y, t in blocks if x < b and y > a]


def probes(event):
    a, t, b = event["a"], event["center"], event["b"]
    if not (a < t < b):
        raise ValueError("Invalid reference order")
    return [round(a + min(0.25, (t - a) / 2), 4), t, round(b - min(0.25, (b - t) / 2), 4)]


def original_answers(bank, trials, originals, edits, arm):
    if arm is None:
        return []
    keys = read(WORK / "keep/inputs.json")["slots"][bank]
    answers = []
    for key, span, cut in zip(keys, originals, edits, strict=True):
        r = p01_shift.zero(trials[arm][key])
        left, right = r["instruction"]
        expected = [span[0] + 1.5 * (left == "trim"), span[1] - 1.5 * (right == "trim")]
        if expected != cut or r["span"] != span:
            raise ValueError("Attempt to display a different edit")
        answers.append(dict(span=span, cut=cut, actions=r["instruction"], probs=r["probabilities"], arm=arm))
    return answers


def build():
    check_time()
    source, _, _, meta = pilot.inputs("P01")
    sha = meta["source"]
    if sha != read(BASE / "reference/freeze.json")["input_sha256"]:
        raise ValueError("Unexpected source")
    cases = list(events("P01"))
    trials = p01_shift.load()
    if digest(trials) != read(WORK / "move/plans.json")["source"]:
        raise ValueError("Shifted trial trace changed")
    cache = {}

    def register(src, stamp, t):
        if t is None:
            return None
        key = digest([stamp, t])[:24]
        item = (src, stamp, t)
        if cache.setdefault(key, item) != item:
            raise ValueError("Image key collision")
        return dict(img=key, t=t)

    refs = {v["id"]: v for v in read(BASE / "reference/strict.json")["events"]}
    for e in cases:
        e["side"] = refs[e["key"]]["side"]
        e["frames"] = [register(source, sha, t) for t in probes(e)]
    banks = {}
    for bank, label in BANKS.items():
        arms = []
        originals = records("p01", bank)[0]
        for (folder, suffix, name), arm in zip(VARIANTS, (None, *p01_shift.ARMS), strict=True):
            cuts, strict, data, path, stamp, url = records(folder, bank + suffix)
            answers = original_answers(bank, trials, originals, cuts, arm)
            blocks = timeline(cuts)
            info = {}
            for e in cases:
                row = data[e["key"]]
                if row["source_window"] != [e["a"], e["center"], e["b"]]:
                    raise ValueError("Event mismatch")
                info[e["key"]] = dict(
                    ok=e["key"] in strict["passed"],
                    coverage=row["phase_coverage"],
                    match=row["source_span"],
                    answers=[
                        item for item in answers if item["span"][0] < e["b"] and item["span"][1] > e["a"]
                    ],
                    spans=sections(blocks, e["a"], e["b"]),
                    frames=[register(path, stamp, point(blocks, t)) for t in probes(e)],
                )
            arms.append(
                dict(
                    label=name,
                    file=url,
                    n=len(cuts),
                    seconds=round(sum(b - a for a, b in cuts), 3),
                    passed=len(strict["passed"]),
                    score=strict["score"],
                    info=info,
                )
            )
        banks[bank] = dict(label=label, arms=arms)
    print("movie records", len(banks) * len(VARIANTS), "unique frames", len(cache), flush=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        images = dict(zip(cache, pool.map(lambda x: preview(*x), cache.values()), strict=True))
    return dict(events=cases, banks=banks, images=images, source=source.as_uri())


def main():
    os.umask(0o077)
    body = json.dumps(build(), ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    html = Path(__file__).with_suffix(".html").read_text()
    if html.count("__REPORT__") != 1:
        raise ValueError("Missing offline template")
    target = DEST / "shot_review.html"
    tmp = target.with_suffix(".part")
    tmp.write_text(html.replace("__REPORT__", body))
    tmp.chmod(0o600)
    tmp.replace(target)
    print(target, target.stat().st_size)


if __name__ == "__main__":
    main()
