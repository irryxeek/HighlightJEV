"""Label-free, content-keyed local inference. Replays reject missing observations."""

import argparse
import os
from collections import Counter
from pathlib import Path
from time import perf_counter

from sv_joint_transfer.prepare import checked, manifest
from sv_joint_visible.base import payment_free_gpu
from sv_joint_visible.probes import check_answers
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit import direct
from highlightjev.joint_edit.inference import request

BASE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/jev_direct_20261219_v1")
MODEL = BASE.parent / "sv_joint_specificity/valen.json"


def samples(stage):
    if stage == "edge":
        from .edge import get_games

        games = get_games()
    else:
        games = [g for g in manifest() if str(g["group"]) == ("211" if stage == "211" else "64")]
        if stage in ("pilot", "stress"):
            games = [
                min((g for g in games if g["sport"] == s), key=lambda g: g["vid"])
                for s in sorted({g["sport"] for g in games})
            ]
    if len(games) != {"pilot": 8, "stress": 8, "64": 64, "211": 211, "edge": 10}[stage]:
        raise ValueError("Missing games")
    return games


def media(g, e):
    if g["group"] == "edge":
        from .edge import checked_edge

        return checked_edge(g, e)["frames"]
    return checked(g, e)["frames"]


def variants(g, i, stage):
    event = g["events"][i]
    frames = media(g, event)
    if stage != "stress":
        yield "orig", frames, False
        return
    yield "reverse", frames, True
    other = media(g, g["events"][(i + 1) % 3])
    for side, k in [("head", 0), ("tail", 10)]:
        patch = list(frames)
        for j in range(k, k + 4):
            patch[j] = dict(other[j], pts=frames[j]["pts"])
        yield side, patch, False


class Cache:
    def __init__(self, measure):
        self.measure = measure
        self.model = digest(read(MODEL))
        self.engine = None
        self.added = 0
        self.elapsed = 0
        self.tag = digest([self.model, file_digest(Path(request.__code__.co_filename)), "bbox_blocks"])

    def load(self):
        if self.engine is None:
            weights = Path(os.environ["HIGHLIGHTJEV_VALEN_PATH"])
            for name, sha in read(MODEL)["files"].items():
                if file_digest(weights / name) != sha:
                    raise ValueError("Changed model " + name)
            self.engine = payment_free_gpu()
            self.engine.model.full_attention_mask = "bbox_blocks"
        return self.engine

    def ask(self, g, e, frames, qs):
        req = request(g, e, frames)
        req["questions"] = qs
        sig = digest(
            [
                self.tag,
                req["state"],
                [f["sha256"] for f in frames],
                [(k, q["instructions"], list(q["criteria"].items())) for k, q in qs.items()],
            ]
        )
        path = ROOT / "raw" / (sig + ".json")
        if not path.exists():
            if not self.measure:
                raise FileNotFoundError(path)
            net = self.load()
            start = perf_counter()
            answers, cost = net.predict(req, frames)
            cost["elapsed_s"] = perf_counter() - start
            check_answers(req, answers)
            out = dict(answers=answers, cost=cost, questions=qs, request_key=sig)
            save(path, dict(output=out, sha256=digest(out)))
            self.added += 1
            self.elapsed += cost["elapsed_s"]
        blob = read(path)
        out = blob["output"]
        if blob["sha256"] != digest(out) or out["request_key"] != sig:
            raise ValueError("Corrupt response")
        check_answers(req, out["answers"])
        return out


def one(cache, g, e, frames, rev):
    trace = []

    def ask(qs):
        r = cache.ask(g, e, frames, qs)
        trace.append(dict(key=r["request_key"], cost=r["cost"], n=len(qs)))
        return r["answers"]

    result = direct.decisions(ask, rev)
    return dict(**result, trace=trace, frames=digest(frames))


def main(stage, measure):
    games = samples(stage)
    cache = Cache(measure)
    rows = []
    for g in games:
        for i, e in enumerate(g["events"][:3]):
            for kind, frames, rev in variants(g, i, stage):
                rows.append(
                    dict(
                        vid=g["vid"],
                        sport=g["sport"],
                        event=e["id"],
                        t=e["core_start"],
                        kind=kind,
                        **one(cache, g, e, frames, rev),
                    )
                )
        if measure:
            print(g["vid"], len(rows), cache.added, round(cache.elapsed, 3), flush=True)
    save(ROOT / (stage + ".json"), rows)
    save(
        BASE / (stage + "_seal.json"),
        dict(
            inputs=digest(games),
            output=digest(rows),
            model=cache.model,
            code=file_digest(direct.__file__),
            run=file_digest(__file__),
            protocol=file_digest(BASE / "protocol.md"),
            labels=False,
        ),
    )
    for arm in ("single", "structured", "reason"):
        print(arm, Counter(x[arm] for x in rows))


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("stage", choices=["pilot", "stress", "64", "211", "edge"])
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    main(args.stage, args.measure)
