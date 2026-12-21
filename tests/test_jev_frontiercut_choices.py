import pytest
from jev_frontiercut import p01_depth as depth
from jev_frontiercut import p01_depth_eval as budgets
from jev_frontiercut import p01_release as release
from jev_frontiercut import p01_release_eval as gates
from jev_frontiercut import p01_rim as rim
from jev_frontiercut import story_name_eval as applied
from jev_frontiercut import story_name_select as names


def test_release_needs_location_but_not_an_initial_success():
    v = dict(live="yes", rim="yes", made="no", edit="yes")
    assert release.rule(v, "four") == release.rule(v, "three") == (False, None)
    assert release.rule(v, "confirm") == (None, "outcome")
    assert release.rule(v, "complete") == (None, "complete")
    v["live"] = "unclear"
    assert release.rule(v, "confirm") == (False, None)
    assert release.rule(v, "open") == release.rule(v, "rim") == (None, "outcome")
    v["rim"] = "no"
    assert release.rule(v, "open") == (False, None)


def test_tied_initial_answers_are_uncertain():
    assert release.decision(dict(yes=0.45, no=0.45, unclear=0.1)) == "unclear"
    assert release.decision(dict(yes=0.45, no=0.35, unclear=0.2)) == "yes"
    with pytest.raises(ValueError):
        release.decision(dict(yes=1, no=0.25, unclear=0.25))


def test_final_success_requires_all_three_nonnegative_changes():
    prior = dict(score=3, focus=0.6, continuous=5)
    assert gates.improvement(prior, dict(prior, score=4))
    assert not gates.improvement(prior, dict(prior, score=4, focus=0.5))
    assert not gates.improvement(prior, prior) and not gates.improvement(prior, None)


def test_circular_shift_keeps_pool_size_and_excludes_terminal_clips():
    assert depth.rotate([1, 3, 7], 2, 7) == [3, 5, 2]
    with pytest.raises(ValueError):
        depth.rotate([0, 2, 4], 1, 5)
    assert depth.choose([1, 2, 3, 4, 5], {i: 2 for i in range(6)}, 3) == [1, 3, 5]
    with pytest.raises(ValueError):
        depth.choose([1, 2, 3, 4], {i: 2 for i in range(6)}, 3)
    assert budgets.robust([1, 1, 0]) and not budgets.robust([1, 0, 0]) and not budgets.robust([-1, 1, 2])


def test_extract_all_three_choice_rotations():
    cols = ["yes", "no", "unclear"]
    spec = {
        f"{k}{i}": dict(criteria={v: v for v in cols[i:] + cols[:i]})
        for i in range(3)
        for k in ["live", "rim", "edit", "made"]
    }
    cf = dict(questions=spec, order=list(spec))
    assert list(rim.extract(cf)) == ["rim0", "rim1", "rim2"]
    spec["rim1"] = spec["rim2"]
    with pytest.raises(ValueError):
        rim.extract(cf)


@pytest.mark.parametrize(
    "ab,ba,expected",
    [(-1, 1, "play_last"), (1, -1, "play_first"), (1, 1, "label_A"), (-1, -1, "label_B"), (0, 1, "abstain")],
)
def test_letters_are_not_positions(ab, ba, expected):
    def choices(sig):
        return dict(
            first=0.9 if sig == 1 else 0.05,
            second=0.9 if sig == -1 else 0.05,
            abstain=0.9 if sig == 0 else 0.05,
        )

    u = names.vote(choices(ab), "AB", "first")
    v = names.vote(choices(ba), "BA", "first")
    assert names.change(u, v) == expected
    assert (
        names.pattern(
            [u, v, names.vote(choices(ab), "AB", "swapped"), names.vote(choices(ba), "BA", "swapped")]
        )
        == expected
    )


def test_content_is_stable_over_labels_and_playback_order():
    a = dict(p=dict(first=0.7, second=0.2, abstain=0.1))
    b = dict(p=dict(first=0.2, second=0.7, abstain=0.1))
    result = names.compare({"first": a, "swapped": b}, {"first_BA": b, "swapped_BA": a})
    assert result["pattern"] == "edit_A"
    assert all(v == pytest.approx(0.5) for v in result["scores"].values())
    assert applied.agreement(3, 1, 0.5) == "right" and applied.agreement(0, 0, 0.5) == "equal"


def test_new_edit_with_same_name_does_not_get_an_archived_receipt(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from jev_frontiercut import recheck_p01 as film

    folder = tmp_path / "baseline"
    other = tmp_path / "P01_distance"
    (tmp_path / "arms").mkdir()
    for d in [folder, other]:
        (d / "submission").mkdir(parents=True)
        (d / "submission/result.mp4").write_bytes(b"cached")
    prior = [[0.0, 9.5]]
    new = [[5.0, 14.5]]
    monkeypatch.setattr(film, "ROOTS", {"auto": folder})
    monkeypatch.setattr(film, "BASE", tmp_path)
    monkeypatch.setattr(film, "pilot", SimpleNamespace(ROOT=tmp_path))
    monkeypatch.setattr(film, "check_time", lambda: None)
    monkeypatch.setattr(film, "read", lambda p: {"plan": {"cuts": prior if p.parent == folder else [[1, 2]]}})
    monkeypatch.setattr(film.render, "render", lambda src, cuts, dest: dict(output_sha256="ok", duration=9.5))
    records = {}
    monkeypatch.setattr(film, "save", lambda path, content: records.update(content))
    film.export(
        tmp_path / "movie",
        {"auto": {"cuts": new}, "reuse": {"cuts": prior}, "new_alias": {"cuts": new}},
        tmp_path / "cohort",
    )
    assert set(records) == {"auto", "fresh_auto"}
    assert records["auto"]["archived"] and records["auto"]["uses"] == ["reuse"]
    assert not records["fresh_auto"]["archived"]
    assert records["fresh_auto"]["uses"] == ["auto", "new_alias"]
    assert (folder / "submission/result.mp4").read_bytes() == b"cached"
