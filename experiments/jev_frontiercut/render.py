"""Chronological, source-audio MP4 exports with content-checked reuse."""

import hashlib
import json
import math
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

FPS = 30
SAMPLE_RATE = 48_000
TOLERANCE = 0.08


def _sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _probe(path):
    meta = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name,start_time,duration:format=start_time,duration",
                "-of",
                "json",
                str(path),
            ],
            timeout=60,
        )
    )
    streams = {}
    for stream in meta["streams"]:
        streams.setdefault(stream["codec_type"], stream)
    if not {"video", "audio"} <= streams.keys():
        raise ValueError("Source and result must have video and audio streams")
    selected = (meta["format"], streams["video"], streams["audio"])
    for stream in selected:
        if not abs(float(stream["start_time"])) <= TOLERANCE:
            raise ValueError("Expected synchronized streams starting at zero")
        seconds = float(stream["duration"])
        if not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("Invalid stream duration")
    return selected


def _encode(source, intervals, target):
    # Round only the cumulative frame clock. Separate concatenations keep audio
    # sample-accurate even for repeated fractional-second edit boundaries.
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n", "-filter_complex_threads", "1"]
    filters = []
    elapsed = 0.0
    for i, (start, end) in enumerate(intervals):
        duration = end - start
        frames = round((elapsed + duration) * FPS) - round(elapsed * FPS)
        samples = round((elapsed + duration) * SAMPLE_RATE) - round(elapsed * SAMPLE_RATE)
        elapsed += duration
        if frames < 1:
            raise ValueError("An interval is too short to display one output frame")
        cmd += ["-threads", "1", "-ss", f"{start:.9f}", "-t", f"{duration:.9f}", "-i", str(source)]
        filters.append(
            f"[{i}:v:0]setpts=PTS-STARTPTS,fps={FPS}:start_time=0,"
            f"tpad=stop_mode=clone:stop_duration=0.08,trim=end_frame={frames},"
            f"format=yuv420p[v{i}]"
        )
        filters.append(
            f"[{i}:a:0]aresample={SAMPLE_RATE}:first_pts=0,atrim=end_sample={samples},"
            f"asetpts=PTS-STARTPTS[a{i}]"
        )
    n = len(intervals)
    filters += [
        "".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v]",
        "".join(f"[a{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[a]",
    ]
    cmd += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-c:v",
        "libx264",
        "-threads",
        "2",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        str(target),
    ]
    subprocess.run(cmd, check=True, timeout=2400)


def _audit(path, request):
    container, video, audio = _probe(path)
    if video["codec_name"] != "h264" or audio["codec_name"] != "aac":
        raise ValueError("Expected an H.264/AAC export")
    lengths = [float(m["duration"]) for m in (container, video, audio)]
    if any(abs(d - request["expected_seconds"]) > TOLERANCE for d in lengths):
        raise ValueError("Output duration exceeds tolerance")
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-threads",
            "1",
            "-i",
            str(path),
            "-map",
            "0:v:0",
            "-map",
            "0:a:0",
            "-f",
            "null",
            "-",
        ],
        check=True,
        timeout=1200,
    )
    return dict(
        **request,
        output_sha256=_sha256(path),
        duration=lengths[0],
        video_seconds=lengths[1],
        audio_seconds=lengths[2],
        has_audio=True,
        decoded=True,
        video_codec="h264",
        audio_codec="aac",
    )


def render(source: Path, cuts: list[tuple[float, float]], destination: Path) -> dict:
    """Export ordered, nonoverlapping [start,end) seconds. Never replace existing artifacts."""
    source = Path(source).resolve(strict=True)
    destination = Path(destination).absolute()
    sidecar = destination.with_suffix(destination.suffix + ".json")
    if destination.suffix.lower() != ".mp4" or destination.resolve() == source:
        raise ValueError("Provide a separate MP4 destination")
    if not cuts:
        raise ValueError("No cuts")
    intervals = []
    previous = 0.0
    for begin, stop in cuts:
        start, end = float(begin), float(stop)
        if not (previous <= start < end and math.isfinite(end)):
            raise ValueError("Invalid or overlapping interval")
        intervals.append([start, end])
        previous = end
    meta, video, audio = _probe(source)
    if (
        previous > float(meta["duration"])
        or previous > min(float(video["duration"]), float(audio["duration"])) + TOLERANCE
    ):
        raise ValueError("Interval extends beyond source media")
    request = dict(
        version=1,
        source_sha256=_sha256(source),
        cuts=intervals,
        expected_seconds=math.fsum(b - a for a, b in intervals),
    )
    if os.path.lexists(destination) or os.path.lexists(sidecar):
        if any(p.is_symlink() or not p.is_file() for p in (destination, sidecar)):
            raise FileExistsError("Incomplete or unsafe existing export")
        saved = json.loads(sidecar.read_text(encoding="utf-8"))
        if any(saved.get(k) != v for k, v in request.items()) or saved.get("output_sha256") != _sha256(
            destination
        ):
            raise FileExistsError("Source, cuts, or exported bytes differ from the existing record")
        if _audit(destination, request) != saved:
            raise ValueError("Changed export metadata")
        return saved
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        movie = Path(tmp) / "result.mp4"
        log = Path(tmp) / "result.mp4.json"
        _encode(source, intervals, movie)
        report = _audit(movie, request)
        if request["source_sha256"] != _sha256(source):
            raise ValueError("Source changed during render")
        log.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        os.link(movie, destination)
        try:
            os.link(log, sidecar)
        except OSError:
            if destination.samefile(movie):
                destination.unlink()
            raise
    return report
