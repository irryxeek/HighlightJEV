"""Run the pinned FrontierCutBench P01 engine against local, unofficial event labels."""

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
from importlib.metadata import version
from pathlib import Path

TASK = "P01-0001"
REVISION = "89d431bfdb7473529df42491bd93afb3175a896f"
DATA = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")))
DEFAULT_TASK = DATA / "FrontierCutBench/tasks/en" / TASK
DEFAULT_EVALUATOR = DATA / "jev_frontiercut_local_eval_20261220/evaluator"
SCOPE = {"scope": "local-only", "official": False, "reference_kind": "local_unofficial"}


def check_reference(data, source_sha, duration):
    """Validate on the original source clock before the engine can reuse a feature cache."""
    if not isinstance(data, dict) or data.get("task_id", TASK) != TASK:
        raise ValueError(f"Expected a local {TASK} reference object")
    if data.get("input_sha256", source_sha) != source_sha:
        raise ValueError("Reference input_sha256 does not match source.mp4")
    events = data.get("events")
    if not isinstance(events, list) or not events:
        raise ValueError("Expected a nonempty events array")
    seen = set()
    previous = 0
    for index, event in enumerate(events):
        identifier = event.get("id") if isinstance(event, dict) else None
        if not isinstance(identifier, str) or not identifier.strip() or identifier in seen:
            raise ValueError(f"events[{index}] requires a unique, nonempty string id")
        seen.add(identifier)
        times = [event.get(key) for key in ("start_s", "action_s", "end_s")]
        if not all(type(t) in (float, int) and math.isfinite(t) for t in times):
            raise ValueError(f"Event {identifier} requires three finite numeric times")
        start, action, end = times
        if not 0 <= start <= action < end <= duration:
            raise ValueError(
                f"Event {identifier} must satisfy 0 <= start_s <= action_s < end_s <= {duration}"
            )
        if start < previous:
            raise ValueError("Events must be in chronological order by start_s")
        previous = start
    return {**data, "task_id": TASK, "input_sha256": source_sha, **SCOPE}


def candidates(specs):
    paths = {}
    for spec in specs:
        name, sep, path = spec.partition("=")
        if not sep or not name.strip() or name in paths:
            raise ValueError("Each --candidate requires a unique NAME=PATH")
        video = Path(path).resolve(strict=True)
        if video.suffix.lower() != ".mp4" or not video.is_file() or not video.stat().st_size:
            raise ValueError(f"Expected a nonempty MP4 file for {name}")
        paths[name] = video
    return paths


def write_json(target, data):
    content = json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with target.open("x", encoding="utf8") as handle:
        handle.write(content + "\n")


def load_engine(repo, packet, output, cache):
    """Import once in a fresh CLI process. Upstream reads its paths at import time."""
    git = ["git", "--no-optional-locks", "-C", str(repo)]
    revision = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
    dirty = subprocess.check_output([*git, "status", "--porcelain", "-uall", "--", "frontiercutbench"])
    if revision != REVISION or dirty:
        raise ValueError(f"Expected clean FrontierCutBench source at {REVISION}")
    if output.is_relative_to(repo) or cache.is_relative_to(repo):
        raise ValueError("Output and cache must be outside the evaluator checkout")
    os.environ.update(
        FRONTIERCUTBENCH_TASK_DIR=str(packet),
        FRONTIERCUTBENCH_REF_DIR=str(output),
        FRONTIERCUTBENCH_WORK_DIR=str(cache),
        CUDA_VISIBLE_DEVICES="",
        OPENBLAS_NUM_THREADS="1",
        OMP_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
    )
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(repo))
    from frontiercutbench.families import eval_p01

    if Path(eval_p01.__file__).resolve() != repo / "frontiercutbench/families/eval_p01.py":
        raise RuntimeError("Unexpected evaluator import path")
    if eval_p01.REF_V1_DIR != output / "references" or eval_p01.CACHE_DIR != cache / "cache":
        raise RuntimeError("Start a fresh process for each reference and cache selection")
    return eval_p01


def run(args):
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(f"Choose a new --output directory, {output} already exists")
    repo = args.evaluator.resolve(strict=True)
    cache = (args.cache_dir or output).resolve()
    packet = args.task_dir.resolve(strict=True) / "environment"
    source = packet / "Input/source.mp4"
    videos = candidates(args.candidate)
    reference = args.reference.resolve(strict=True)
    raw = reference.read_bytes()
    engine = load_engine(repo, packet, output, cache)
    from frontiercutbench.core.media_utils import FFMPEG_BIN, FFPROBE_BIN
    from frontiercutbench.core.paths import task_manifest_sha256

    probe = engine.ffprobe_info(source)
    duration = probe["duration_s"]
    if not probe["has_video"] or not math.isfinite(duration) or duration <= 0:
        raise ValueError("Invalid source video")
    source_sha = engine.sha256_file(source)
    data = check_reference(json.loads(raw), source_sha, duration)
    manifest_sha = task_manifest_sha256(TASK, packet)
    output.mkdir(mode=0o700, parents=True)
    cache.mkdir(mode=0o700, parents=True, exist_ok=True)
    staged = output / "references" / TASK / "events.json"
    write_json(staged, data)
    staged_sha = engine.sha256_file(staged)
    contract = {"event_ids": [e["id"] for e in data["events"]], "reference_sha256": staged_sha, **SCOPE}
    write_json(output / "contracts" / f"{TASK}.json", contract)
    results = []
    report = {
        **SCOPE,
        "task_id": TASK,
        "evaluator": {
            "path": str(repo),
            "revision": REVISION,
            "rule_version": engine.RULE_VERSION,
            "python": sys.version.split()[0],
            "numpy": version("numpy"),
            "scipy": version("scipy"),
            "ffmpeg": FFMPEG_BIN,
            "ffprobe": FFPROBE_BIN,
            "ffmpeg_version": subprocess.check_output([FFMPEG_BIN, "-version"], text=True).splitlines()[0],
            "ffprobe_version": subprocess.check_output([FFPROBE_BIN, "-version"], text=True).splitlines()[0],
            "source_cache": str(engine.SOURCE_CACHE_DIR),
        },
        "source": {"path": str(source), "sha256": source_sha, "duration_s": duration},
        "reference": {
            "path": str(reference),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "staged_sha256": staged_sha,
            "event_count": len(data["events"]),
        },
        "results": results,
    }
    for name, video in videos.items():
        slot = {
            "task_id": TASK,
            "system": name,
            "status": "ready",
            "video_path": str(video),
            "candidate_sha256": engine.sha256_file(video),
            "manifest_sha256": manifest_sha,
        }
        # Never reuse a cached receipt. A different local reference may score the same edit.
        result = engine.evaluate_candidate(slot, force=True)
        results.append({**result, **SCOPE})
        if result["status"] != "scored":
            print(
                f"[local-only, unofficial] {name}  {result['status']}  {result.get('error', '')}", flush=True
            )
            continue
        metrics = result["metrics"]
        print(
            f"[local-only, unofficial] {name}  score={result['score']}  "
            f"passed={metrics['passed_events_ge_08']}/{len(data['events'])}  "
            f"mean_credit={metrics['mean_credit']}  focus={metrics['focus_fraction']}  "
            f"audio={metrics['original_audio_fraction']}  trace={result['alignment']['trace_fraction']}  "
            f"inversions={result['chronology']['inversions']}",
            flush=True,
        )
    write_json(output / "summary.json", report)
    return int(any(r["status"] != "scored" for r in results))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True, help="Local events JSON in source seconds")
    parser.add_argument(
        "--candidate", action="append", required=True, metavar="NAME=PATH", help="Repeat for each MP4"
    )
    parser.add_argument("--output", type=Path, required=True, help="New private run directory")
    parser.add_argument("--cache-dir", type=Path, help="Shared upstream work root for source features")
    parser.add_argument(
        "--task-dir", type=Path, default=DEFAULT_TASK, help="Contains environment/Input/source.mp4"
    )
    parser.add_argument("--evaluator", type=Path, default=DEFAULT_EVALUATOR, help="Pinned local Git checkout")
    args = parser.parse_args()
    try:
        return run(args)
    except (ValueError, OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
