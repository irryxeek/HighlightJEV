"""Offline P05 checks of the delivered media against the source and cut list."""

import json
import subprocess
from pathlib import Path

import numpy as np

RATE = 16000


def pcm(path, start=None, stop=None):
    args = ["ffmpeg", "-nostdin", "-v", "error", "-threads", "1"]
    if start is not None:
        args += ["-ss", str(start), "-t", str(stop - start)]
    args += ["-i", str(path), "-map", "0:a:0", "-ar", str(RATE), "-ac", "1", "-f", "f32le", "-"]
    return np.frombuffer(subprocess.check_output(args), dtype="<f4")


def section(audio, a, b):
    left, right = round(a * RATE), round(b * RATE)
    if not 0 <= left < right <= len(audio):
        raise ValueError("Insufficient audio for planned time range")
    return audio[left:right].astype(np.float64)


def compare_audio(original, rendered, timeline):
    """Test exact-time correspondence, allowing for AAC recompression."""
    for row in timeline:
        a, b = row["output"]
        if "source" not in row:
            # Leave AAC transitions out of the silence check.
            row["interior_peak"] = float(np.abs(section(rendered, a + 0.05, b - 0.05)).max())
            continue
        x = section(original, *row["source"])
        y = section(rendered, a, b)
        scale = np.linalg.norm(x) * np.linalg.norm(y)
        if len(x) != len(y) or not scale:
            raise ValueError("Cannot verify audio correspondence")
        row["pcm_cosine"] = round(float(np.dot(x, y) / scale), 8)


def inspect_media(path, original, timeline):
    probe = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,width,height,display_aspect_ratio,start_time,duration:format=duration",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    streams = {s["codec_type"]: s for s in probe["streams"]}
    if any(
        float(streams[k]["start_time"]) != 0
        or abs(float(streams[k]["duration"]) - timeline[-1]["output"][1]) > 0.08
        for k in ("video", "audio")
    ):
        raise ValueError("Plan and media durations differ")
    compare_audio(original, pcm(path), timeline)
    return {
        "probe": probe,
        "within_duration": 300 <= float(probe["format"]["duration"]) <= 360,
        "widescreen": streams["video"]["display_aspect_ratio"] == "16:9",
        "min_pcm_cosine": min(row["pcm_cosine"] for row in timeline if "source" in row),
        "max_card_interior_peak": max(row["interior_peak"] for row in timeline if "source" not in row),
    }


def frame_match(source, edited, expected):
    """Find the closest image in a short neighborhood without treating it as a lip-sync verdict."""

    def center(frame):
        return frame.to_ndarray(format="gray")[80:460, 220:700].astype(np.float32)

    stream = source.streams.video[0]
    source.seek(round((expected - 0.25) / stream.time_base), stream=stream)
    image = center(edited)
    candidates = []
    for frame in source.decode(stream):
        if frame.time > expected + 0.25:
            break
        if frame.time >= expected - 0.25:
            error = float(np.mean(np.abs(center(frame) - image)))
            candidates.append((error, frame.time))
    mae, matched = min(candidates)
    return dict(
        output=round(edited.time, 6),
        expected_source=round(expected, 6),
        nearest_source=round(matched, 6),
        delta_ms=round(1000 * (matched - expected), 2),
        gray_mae=round(mae, 4),
    )


def sample_frames(path, original, timeline, destination):
    """The two reviewed cuts both have three chapters with two excerpts each."""
    import av
    from PIL import Image, ImageDraw

    times, matches = [], []
    for row in timeline:
        a, b = row["output"]
        mid = (a + b) / 2
        if "source" in row:
            times.extend((t, row["source"][0] - a) for t in (a + 0.5, mid, b - 0.5))
        else:
            times.append((mid, None))
    sheet = Image.new("RGB", (7 * 240, 3 * 155))
    draw = ImageDraw.Draw(sheet)
    with av.open(str(path)) as container, av.open(str(original)) as source:
        source.streams.video[0].thread_count = 1
        stream = container.streams.video[0]
        stream.thread_count = 1
        for i, (sec, offset) in enumerate(times):
            container.seek(round(sec / stream.time_base), stream=stream)
            frame = next(f for f in container.decode(stream) if f.time >= sec - 0.02)
            if offset is not None:
                matches.append(frame_match(source, frame, frame.time + offset))
            x, y = i % 7 * 240, i // 7 * 155
            sheet.paste(frame.to_image().resize((240, 135)), (x, y))
            draw.text((x, y + 136), f"{sec:.2f}")
    sheet.save(destination, quality=91)
    return matches


def recheck_boundaries(files: dict[str, Path], model_path: Path, *, repair=False):
    """Optional local decoding of disputed cuts. Never alter the frozen ASR."""
    from faster_whisper import WhisperModel

    model = WhisperModel(
        str(model_path), device="cpu", compute_type="int8", cpu_threads=4, local_files_only=True
    )
    # These short windows include both sides of the cut in the source and/or edited film.
    windows = [
        ("source", 1661, 1680),
        ("pilot", 230, 249),
        ("brief", 220, 239),
        ("source", 421, 440),
        ("pilot", 92, 115),
        ("source", 885, 909),
        ("brief", 181, 204),
        ("source", 1622, 1648),
        ("source", 153, 174),
        ("source", 806, 829),
        ("source", 1840, 1867),
    ]
    if repair:
        windows = [("repair", 234, 256)]
    rows = []
    for key, a, b in windows:
        path = files[key]
        segments, _ = model.transcribe(
            pcm(path, a, b),
            language="en",
            beam_size=4,
            word_timestamps=True,
            vad_filter=False,
            condition_on_previous_text=False,
            temperature=0.0,
        )
        words = [
            [round(a + word.start, 2), round(a + word.end, 2), word.word, round(word.probability, 3)]
            for seg in segments
            for word in seg.words or []
        ]
        rows.append(dict(path=str(path), window=[float(a), float(b)], words=words))
    return rows
