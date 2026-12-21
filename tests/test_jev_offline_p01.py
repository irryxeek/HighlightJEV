"""Exercise local reference checks and the unmodified P01 engine on synthetic media only."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from jev_frontiercut import offline_p01 as p01

EVENT = {"id": "a", "start_s": 2.25, "action_s": 4, "end_s": 7.75}
SECOND = {"id": "b", "start_s": 32.25, "action_s": 34, "end_s": 37.75}
SOURCE_SHA = "a" * 64


@pytest.mark.parametrize(
    "data",
    [
        [],
        {"task_id": "P01-0002", "events": [EVENT]},
        {"input_sha256": "b" * 64, "events": [EVENT]},
        {"events": []},
        {"events": [EVENT, EVENT]},
        {"events": [SECOND, EVENT]},
        {"events": [None]},
        {"events": [{**EVENT, "id": ""}]},
        {"events": [{**EVENT, "action_s": True}]},
        {"events": [{**EVENT, "action_s": float("nan")}]},
        {"events": [{**EVENT, "start_s": -0.1}]},
        {"events": [{**EVENT, "action_s": 2}]},
        {"events": [{**EVENT, "end_s": 4}]},
        {"events": [{**EVENT, "end_s": 49}]},
    ],
)
def test_reject_invalid_reference(data):
    with pytest.raises(ValueError):
        p01.check_reference(data, SOURCE_SHA, 48)


def test_reference_retains_annotations_and_allows_setup_at_release():
    data = {"events": [{**EVENT, "action_s": EVENT["start_s"], "label": "synthetic"}]}
    checked = p01.check_reference(data, SOURCE_SHA, 48)
    assert checked["input_sha256"] == SOURCE_SHA and checked["task_id"] == p01.TASK
    assert checked["events"] == data["events"]
    assert checked["official"] is False


def test_duplicate_candidate_and_existing_output_are_rejected(tmp_path):
    video = tmp_path / "a=b.mp4"
    video.write_bytes(b"fixture")
    spec = f"model={video}"
    assert p01.candidates([spec]) == {"model": video}
    with pytest.raises(ValueError):
        p01.candidates([spec, spec])
    with pytest.raises(FileExistsError):
        p01.run(SimpleNamespace(output=tmp_path))
    assert video.read_bytes() == b"fixture"


def ffmpeg(*args, raw=None):
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-n",
            "-v",
            "error",
            "-filter_threads",
            "1",
            "-filter_complex_threads",
            "1",
            *args[:-1],
            "-c:v",
            "libx264",
            "-crf",
            "12",
            "-pix_fmt",
            "yuv420p",
            "-threads",
            "1",
            "-c:a",
            "aac",
            args[-1],
        ],
        input=raw,
        check=True,
    )


def synthetic_source(task):
    source = task / "environment/Input/source.mp4"
    source.parent.mkdir(parents=True)
    frames = np.random.default_rng(42).integers(0, 256, (48 * 4, 18, 32), dtype=np.uint8)
    ffmpeg(
        "-f",
        "rawvideo",
        "-pixel_format",
        "gray",
        "-video_size",
        "32x18",
        "-framerate",
        "4",
        "-i",
        "-",
        "-f",
        "lavfi",
        "-i",
        "anoisesrc=d=48:r=16000:s=42,lowpass=f=1400",
        "-vf",
        "scale=192:108:flags=neighbor",
        source,
        raw=frames.tobytes(),
    )
    return source


def synthetic_edit(source, path, starts, mute=False, duration=6.5):
    chains = []
    for i, start in enumerate(starts):
        chains.append(f"[0:v]trim=start={start}:duration={duration},setpts=PTS-STARTPTS[v{i}]")
        chains.append(f"[0:a]atrim=start={start}:duration={duration},asetpts=PTS-STARTPTS[a{i}]")
    chains.append("[v0][a0][v1][a1]concat=n=2:v=1:a=1[v][a]")
    chains.append(f"[a]volume={0 if mute else 1}[out]")
    ffmpeg("-i", source, "-filter_complex", ";".join(chains), "-map", "[v]", "-map", "[out]", path)


@pytest.mark.skipif(
    not (p01.DEFAULT_EVALUATOR.is_dir() and shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="Requires the local pinned FrontierCutBench checkout and FFmpeg",
)
def test_synthetic_controls(tmp_path):
    task = tmp_path / "synthetic"
    source = synthetic_source(task)
    reference = tmp_path / "local.json"
    reference.write_text(json.dumps({"events": [EVENT, SECOND], "origin": "synthetic controls"}))
    output = tmp_path / "scored"
    cli = [
        sys.executable,
        "-B",
        str(Path(p01.__file__)),
        "--task-dir",
        str(task),
        "--reference",
        str(reference),
        "--output",
        str(output),
    ]
    for name, starts in {
        "positive": (2, 32),
        "off_target": (12, 18.5),
        "no_setup": (5.5, 35.5),
        "muted": (2, 32),
        "duplicate": (2, 2),
        "reversed": (32, 2),
        "cut_at_audio_probe": (2, 32),
    }.items():
        path = tmp_path / f"{name}.mp4"
        duration = 6 if name == "cut_at_audio_probe" else 6.5
        synthetic_edit(source, path, starts, mute=name == "muted", duration=duration)
        cli.extend(["--candidate", f"{name}={path}"])
    subprocess.run(cli, check=True)

    report = json.loads((output / "summary.json").read_text())
    assert report["official"] is False and report["scope"] == "local-only"
    assert report["evaluator"]["revision"] == p01.REVISION
    assert report["reference"]["sha256"] == hashlib.sha256(reference.read_bytes()).hexdigest()
    staged = output / "references" / p01.TASK / "events.json"
    assert report["reference"]["staged_sha256"] == hashlib.sha256(staged.read_bytes()).hexdigest()
    results = {r["system"]: r for r in report["results"]}
    for row in results.values():
        assert row["official"] is False and row["status"] == "scored"
        assert row["source_sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
        assert row["reference_sha256"] == report["reference"]["staged_sha256"]
        assert row["metrics"]["event_count"] == 2
    positive = results["positive"]
    assert positive["score"] == 100 and positive["metrics"]["passed_events_ge_08"] == 2
    assert positive["alignment"]["trace_fraction"] == 1
    assert all(e["phase_coverage"] == [1, 1, 1] for e in positive["events"])
    assert results["off_target"]["score"] == 0 and results["off_target"]["metrics"]["matched_events"] == 0
    assert results["no_setup"]["score"] == 0 and results["no_setup"]["metrics"]["matched_events"] == 2
    assert results["muted"]["score"] == 0 and results["muted"]["metrics"]["original_audio_fraction"] == 0
    assert results["muted"]["metrics"]["passed_events_ge_08"] == 2
    assert results["duplicate"]["metrics"]["duplicate_event_hits"] == 1
    assert results["duplicate"]["score"] == 17.68
    assert results["reversed"]["score"] == positive["score"]
    assert results["reversed"]["chronology"]["inversions"] == 1
    cut = results["cut_at_audio_probe"]
    assert cut["metrics"]["passed_events_ge_08"] == 2
    assert cut["audio_diagnostics"]["matched_witnesses"] >= cut["audio_diagnostics"]["usable_witnesses"] - 1

    # A source cache can serve another label set. The same candidate must be scored afresh.
    replacement = tmp_path / "other.json"
    replacement.write_text(json.dumps({"events": [{**EVENT, "start_s": 14, "action_s": 16, "end_s": 18}]}))
    again = tmp_path / "rescored"
    broken = tmp_path / "broken.mp4"
    broken.write_bytes(b"invalid")
    cache = next(Path(report["evaluator"]["source_cache"]).glob("*.npz"))
    original_time = cache.stat().st_mtime_ns
    run = subprocess.run(
        [
            sys.executable,
            "-B",
            str(Path(p01.__file__)),
            "--task-dir",
            str(task),
            "--reference",
            str(replacement),
            "--output",
            str(again),
            "--cache-dir",
            str(output),
            "--candidate",
            f"broken={broken}",
            "--candidate",
            f"positive={tmp_path / 'positive.mp4'}",
        ],
        capture_output=True,
        text=True,
    )
    assert run.returncode == 1, run.stderr
    bad, rescored = json.loads((again / "summary.json").read_text())["results"]
    assert bad["status"] == "error" and bad["score"] is None
    assert rescored["status"] == "scored" and rescored["score"] == 0
    assert rescored["candidate_sha256"] == positive["candidate_sha256"]
    assert rescored["reference_sha256"] != positive["reference_sha256"]
    assert cache.stat().st_mtime_ns == original_time
