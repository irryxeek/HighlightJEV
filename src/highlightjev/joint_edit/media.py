"""Playback-ordered MP4 export. No re-scoring, extra handles or implicit clipping."""

import json
import subprocess
from pathlib import Path


def check_video(path, seconds, audio):
    probe = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,duration,width,height:format=duration",
            "-of",
            "json",
            str(path),
        ],
        timeout=30,
    )
    result = json.loads(probe)
    types = sorted(s["codec_type"] for s in result["streams"])
    if types != (["audio", "video"] if audio else ["video"]):
        raise ValueError(f"Incorrect streams for {path}")
    if any(abs(float(s["duration"]) - seconds) > 0.09 for s in [*result["streams"], result["format"]]):
        raise ValueError(f"Unexpected duration for {path}")
    return result


def render(source, intervals, target, *, sound=True, height=360):
    target = Path(target)
    if not intervals or any(a < 0 or a >= b for a, b in intervals):
        raise ValueError("Supply nonempty, positive cuts")
    for (_, end), (start, _) in zip(intervals, intervals[1:], strict=False):
        if start < end:
            raise ValueError("Overlap or out-of-order cut")
    if sound:
        sound = bool(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-select_streams",
                    "a:0",
                    "-show_entries",
                    "stream=index",
                    "-of",
                    "csv=p=0",
                    str(source),
                ],
                timeout=20,
            ).strip()
        )
    duration = sum(b - a for a, b in intervals)
    if target.is_file():
        return check_video(target, duration, sound)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".partial.mp4")
    args = ["ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-filter_complex_threads", "1"]
    filters, nodes = [], []
    width = height * 16 // 9
    for i, (start, end) in enumerate(intervals):
        seconds = end - start
        args.extend(["-threads", "1", "-ss", str(start), "-t", str(seconds), "-i", str(source)])
        filters.append(
            f"[{i}:v:0]fps=24,scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,trim=duration={seconds},"
            f"setpts=PTS-STARTPTS[v{i}]"
        )
        if sound:
            filters.append(
                f"[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo,atrim=duration={seconds},"
                f"asetpts=PTS-STARTPTS[a{i}]"
            )
        nodes.append(f"[v{i}][a{i}]" if sound else f"[v{i}]")
    filters.append("".join(nodes) + f"concat=n={len(nodes)}:v=1:a={int(sound)}[v]" + ("[a]" if sound else ""))
    args.extend(["-filter_complex", ";".join(filters), "-map", "[v]"])
    if sound:
        args.extend(["-map", "[a]", "-c:a", "aac", "-b:a", "128k"])
    args.extend(
        [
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
            "22",
            "-movflags",
            "+faststart",
            str(temp),
        ]
    )
    subprocess.run(args, check=True, timeout=300)
    result = check_video(temp, duration, sound)
    temp.replace(target)
    return result
