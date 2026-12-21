"""Exercise the actual FFmpeg export and read back the colors and tones."""

import hashlib
import json
import shutil
import subprocess

import numpy as np
import pytest
from jev_frontiercut import render as export

pytestmark = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg required"
)


def ffmpeg(*args):
    return subprocess.check_output(
        ["ffmpeg", "-v", "error", "-nostdin", "-filter_complex_threads", "1", *args]
    )


@pytest.fixture(scope="module")
def movie(tmp_path_factory):
    source = tmp_path_factory.mktemp("input") / "source with spaces.mp4"
    parts = []
    for i, color in enumerate(("red", "green", "blue"), 1):
        parts.extend(
            [
                "-f",
                "lavfi",
                "-i",
                f"color={color}:size=160x90:rate=25:duration=1",
                "-f",
                "lavfi",
                "-i",
                f"sine=f={330 * i}:r=48000:d=1",
            ]
        )
    ffmpeg(
        *parts,
        "-filter_complex",
        "[0:v][1:a][2:v][3:a][4:v][5:a]concat=n=3:v=1:a=1[v][a]",
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-c:v",
        "libx264",
        "-threads",
        "1",
        "-c:a",
        "aac",
        source,
    )
    return source


def test_order_audio_identity_and_cache(movie, tmp_path, monkeypatch):
    path = tmp_path / "out" / "result.mp4"
    cuts = [(0.15, 0.85), (2.03, 2.73)]
    report = export.render(movie, cuts, path)
    assert report["decoded"] and report["has_audio"]
    assert report["cuts"] == [list(c) for c in cuts]
    assert report["source_sha256"] == hashlib.sha256(movie.read_bytes()).hexdigest()
    assert report["output_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert report == json.loads(path.with_suffix(".mp4.json").read_text())
    assert report["expected_seconds"] == pytest.approx(1.4)
    for key in ("duration", "audio_seconds", "video_seconds"):
        assert report[key] == pytest.approx(1.4, abs=0.08)
    rgb = ffmpeg("-i", path, "-an", "-vf", "scale=2:2", "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
    pixels = np.frombuffer(rgb, dtype=np.uint8).reshape(-1, 2, 2, 3)
    assert len(pixels) == 42
    assert (pixels[:21, :, :, 0] > 220).all()
    assert (pixels[21:, :, :, 2] > 220).all()
    sound = ffmpeg("-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-")
    samples = np.frombuffer(sound, dtype="<f4")
    for start, f in ((0, 330), (11200, 990)):
        block = samples[start + 800 : start + 10400]
        freq = np.fft.rfftfreq(len(block), 1 / 16000)[np.argmax(np.abs(np.fft.rfft(block)))]
        assert freq == pytest.approx(f, abs=3)
    monkeypatch.setattr(export, "_encode", lambda *args: pytest.fail("Unexpected re-encode"))
    assert export.render(movie, cuts, path) == report
    with pytest.raises(FileExistsError):
        export.render(movie, [(0, 1.4)], path)
    path.write_bytes(b"edited")
    with pytest.raises(FileExistsError):
        export.render(movie, cuts, path)
    assert path.read_bytes() == b"edited"


def test_one_cut_and_refuse_untracked_file(movie, tmp_path):
    path = tmp_path / "result.mp4"
    assert export.render(movie, [(1, 3)], path)["duration"] == pytest.approx(2, abs=0.08)
    path.with_suffix(".mp4.json").unlink()
    with pytest.raises(FileExistsError):
        export.render(movie, [(1, 3)], path)
    with pytest.raises(ValueError):
        export.render(movie, [(1, 3)], movie)


@pytest.mark.parametrize(
    "cuts",
    [
        [],
        [(-1, 0)],
        [(1, 1)],
        [(2, 1)],
        [(0, 4)],
        [(1, 2), (0, 1)],
        [(0, 1), (0.8, 2)],
        [(0, float("nan"))],
        [(0, float("inf"))],
        [(0, 0.001)],
    ],
)
def test_invalid_bounds(movie, tmp_path, cuts):
    path = tmp_path / "result.mp4"
    with pytest.raises(ValueError):
        export.render(movie, cuts, path)
    assert not path.exists()


def test_silent_input_rejected(movie, tmp_path):
    src = tmp_path / "silent.mp4"
    ffmpeg("-i", movie, "-an", "-c:v", "copy", src)
    with pytest.raises(ValueError, match="audio"):
        export.render(src, [(0, 1)], tmp_path / "result.mp4")
