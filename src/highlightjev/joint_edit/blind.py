"""E1 anonymization. The human packets contain no event identities, timing labels or predictions."""

import argparse
import json
import random
import secrets
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..campaign import atomic, read
from ..contracts import digest, file_digest
from .e1 import pairs
from .media import render
from .protocol import MANIFEST_SHA, cuts


def make_index(eligible, excluded, seed):
    rng = random.Random(seed)
    events = list(eligible)
    rng.shuffle(events)
    index = []
    for i, (game, event) in enumerate(events):
        variants = cuts(event["core_start"], game["duration"])
        row = {
            "pair": f"{rng.getrandbits(72):018x}",
            "vid": game["vid"],
            "event": event["id"],
            "source": game["media_sha256"],
            "r1_A": "early" if i % 2 == 0 else "late",
        }
        for name in ("early", "late"):
            row[name] = {"media": f"{rng.getrandbits(80):020x}.mp4", "span": list(variants[name])}
        index.append(row)
    rng.shuffle(index)
    return {"manifest": MANIFEST_SHA, "excluded": excluded, "pairs": index}


def public_order(index, rater):
    if rater not in ("r1", "r2"):
        raise ValueError("Unknown rater")
    order = []
    for row in index["pairs"]:
        early_first = (row["r1_A"] == "early") == (rater == "r1")
        a, b = ("early", "late") if early_first else ("late", "early")
        order.append({"id": row["pair"], "A": row[a]["media"], "B": row[b]["media"]})
    return order


def prepare(manifest, root, workers):
    eligible, excluded = pairs(manifest)
    root.mkdir(parents=True, exist_ok=True)
    private = root / "private"
    private.mkdir(mode=0o700, exist_ok=True)
    keyfile = private / "blind_key"
    if not keyfile.exists():
        with keyfile.open("x") as stream:
            stream.write(secrets.token_hex(24))
    index = make_index(eligible, excluded, keyfile.read_text())
    dest = private / "index.json"
    if dest.exists() and read(dest) != index:
        raise ValueError("Anonymous index changed. Use a new directory.")
    atomic(dest, index)
    locations = {g["vid"]: g["video_path"] for g, _ in eligible}
    folder = root / "blind"
    jobs = [(locations[row["vid"]], row[key]) for row in index["pairs"] for key in ("early", "late")]

    def build(job):
        source, item = job
        path = folder / "media" / item["media"]
        render(source, [item["span"]], path, sound=False)
        return item["media"], file_digest(path)

    verified = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        for i, (key, sha) in enumerate(executor.map(build, jobs), 1):
            verified[key] = sha
            if i % 20 == 0:
                print(i, "/", len(jobs), flush=True)
    atomic(private / "media.json", verified)
    template = Path(__file__).with_name("review.html").read_text()
    for rater in ("r1", "r2"):
        batch = public_order(index, rater)
        (folder / f"{rater}.html").write_text(
            template.replace("__BATCH__", json.dumps(batch))
            .replace("__TOKEN__", digest(batch)[:12])
            .replace("__RATER__", rater)
        )
    print(len(index["pairs"]), "blind pairs,", len(excluded), "excluded")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    prepare(args.manifest, args.out, args.workers)
