from pathlib import Path

import pytest
from jev_frontiercut import p01_review_gallery as gallery
from jev_frontiercut import p01_review_trace as audit

from highlightjev.contracts import file_digest

EVENT = dict(start_s=1, action_s=2, end_s=4)


def test_intervals_count_boundaries_once():
    row = audit.phase_observations([0.99, 1, 2, 3, 4], EVENT)
    assert row == dict(phase_counts=[1, 1, 1], nearest_seconds=0, all_three=True)


def test_close_to_action_does_not_imply_showing_outcome():
    row = audit.phase_observations([1.99, 2.01, 4.02], EVENT)
    assert not row["all_three"]
    assert row["nearest_seconds"] == pytest.approx(0.01)


@pytest.mark.parametrize("times", [[], [2, 2], [2, 1]])
def test_no_empty_repeated_or_reversed_frames(times):
    with pytest.raises(ValueError):
        audit.phase_observations(times, EVENT)


def test_gallery_requires_local_unchanged_movie(tmp_path, monkeypatch):
    monkeypatch.setattr(gallery, "BASE", tmp_path)
    f = Path(tmp_path) / "a b.mp4"
    f.write_bytes(b"local")
    d = dict(uri=f.as_uri(), seconds=9.5, video_sha256=file_digest(f))
    assert gallery.reel(d) == dict(url=f.as_uri(), seconds=9.5)
    f.write_bytes(b"changed")
    with pytest.raises(ValueError):
        gallery.reel(d)
    with pytest.raises(ValueError):
        gallery.reel(dict(d, uri="https://example.org/"))
