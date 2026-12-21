"""Re-transcribe short excerpts of actual exported edits for a local, post-hoc audit."""

import argparse
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import file_digest

from . import local_p05_media, pilot, story_boundary, story_evidence, story_join
from .local_p01_arms import check_time

PROBES = {"P05": {"decade": 1673.65}, "P08": {"crew": 2922.97, "payment": 3958.94, "reason": 1680.38}}


def run(model_dir):
    from faster_whisper import WhisperModel

    check_time()
    root = story_join.DEST.parent / "listen"
    engine = WhisperModel(
        str(model_dir.resolve(strict=True)),
        device="cpu",
        compute_type="int8",
        cpu_threads=4,
        local_files_only=True,
    )
    hashes = {f.name: file_digest(f) for f in model_dir.iterdir() if f.is_file()}
    results = {}
    for code, entries in PROBES.items():
        words = read(pilot.ROOT / "words" / (code + ".json"))["words"]
        for tag in (story_boundary.DEST, story_join.DEST):
            folder = tag / code
            plans = read(folder / "plans.json")["plans"]
            for name, m in read(folder / "movies.json").items():
                path = Path(m["path"])
                if file_digest(path) != m["sha256"]:
                    raise ValueError("Rendered movie changed")
                timeline = story_evidence.movie_timeline(code, plans[name], words)
                for cue, at in entries.items():
                    check_time()
                    for line in timeline:
                        if (
                            "source" not in line
                            or not line["source"][0] - 0.001 <= at <= line["source"][1] + 0.001
                        ):
                            continue
                        position = line["output"][0] + at - line["source"][0]
                        x, y = (-14.0, 8.0) if cue in ("payment", "decade") else (-5.0, 16.0)
                        lo, hi = max(0.0, position + x), min(m["duration"], position + y)
                        key = f"{m['sha256']}_{cue}"
                        idx = root / f"{key}.json"
                        bounds = dict(
                            code=code,
                            source_clock=at,
                            output_clock=position,
                            clip=line["source"],
                            actual=m["sha256"],
                            span=[lo, hi],
                            model=hashes,
                        )
                        if not idx.exists():
                            segs, _ = engine.transcribe(
                                local_p05_media.pcm(path, lo, hi),
                                language="en",
                                beam_size=4,
                                word_timestamps=True,
                                vad_filter=False,
                                condition_on_previous_text=False,
                                temperature=0.0,
                            )
                            tokens = [
                                [
                                    round(lo + w.start, 3),
                                    round(lo + w.end, 3),
                                    w.word,
                                    round(w.probability, 4),
                                ]
                                for seg in segs
                                for w in seg.words or []
                            ]
                            save(idx, dict(inputs=bounds, tokens=tokens))
                        prior = read(idx)
                        if prior["inputs"] != bounds:
                            raise ValueError("Review window changed")
                        text = "".join(t[2] for t in prior["tokens"]).strip()
                        results.setdefault(key, dict(path=str(path), cue=cue, text=text, edits=[]))[
                            "edits"
                        ].append(name)
                        print(code, name, cue, round(position, 2), text, flush=True)
    save(root / "index.json", dict(records=results, official=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model-dir", type=Path, required=True)
    run(p.parse_args().model_dir)
