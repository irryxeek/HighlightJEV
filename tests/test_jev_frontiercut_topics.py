from pathlib import Path

import pytest
from jev_frontiercut import story_isolation_plan as block
from jev_frontiercut import story_safe_delivery as store
from jev_frontiercut import story_span as span
from jev_frontiercut import story_span_plan as spans
from jev_frontiercut import story_topic as topic
from jev_frontiercut import story_topic_eval as grade
from jev_frontiercut import story_topic_plan as task
from jev_frontiercut.edit_limits import rim_bound
from sv_joint_visible.replay import save

from highlightjev.campaign import read


def test_no_new_image_for_singleton():
    bank = [dict(frames=[{"pts": i + j / 8} for j in range(8)]) for i in range(3)]
    assert span.sample(bank, 1, 1) == bank[1]["frames"]
    assert [r["pts"] for r in span.sample(bank, 0, 2)] == [x / 8 for x in (1, 4, 7, 10, 13, 16, 19, 22)]
    bank[1]["frames"].reverse()
    with pytest.raises(ValueError):
        span.sample(bank, 0, 2)


def test_invalid_input_to_pool():
    assert spans.average_pool([[0.1, 0.4, 0.9]] * 6, [(0, 1), (2, 2)]) == [[0.25, 0.9]] * 6
    for rows, pairs in [([[1]] * 5, [(0, 0)]), ([[1]] * 6, [(0, 1)]), ([[1]] * 6, [(-1, 0)])]:
        with pytest.raises(ValueError):
            spans.average_pool(rows, pairs)


def test_lexical_source_and_rare_terms():
    raw = "Sample\n1. Yeast?\n2. Lab?\n3. Maps?\nEnd"
    assert topic.raw_chapters(raw) == ["Yeast?", "Lab?", "Maps?"]
    with pytest.raises(ValueError):
        topic.raw_chapters(raw.replace("2. Lab?", "1. Lab?"))
    assert task.terms(" A4    book,", "word") == {"a4": 1, "book": 1}
    assert task.terms("A bC", "char") == {"a b": 1, " bc": 1}
    for k in ("word", "char"):
        results = task.cosine(["yeast", "map yeast", "map"], ["Yeast!", ""], k)
        assert results[0][0] == pytest.approx(1)
        assert 0 < results[0][1] < 1
        assert results[0][2] == 0
        assert results[1] == [0] * 3


def test_position_swaps_from_paired_candidates():
    def row(index, p):
        return dict(
            index=index,
            scores={k: {"yes": v, "no": 1 - v, "unclear": 0} for k, v in zip(block.TOPICS, p, strict=True)},
        )

    current = [row(0, (0.6, 0.1, 0.2)), row(1, (0.3, 0.7, 0.1))]
    other = [row(0, (0.1, 0.6, 0.2)), row(1, (0.3, 0.7, 0.1))]
    report = block.compare_questions(current, other)
    assert report["changed_winner"] == [0] and sum(report["changed_label"].values()) == 2
    assert report["average"] == pytest.approx(1 / 6)
    assert report["by_topic"][block.TOPICS[2]] == 0
    with pytest.raises(ValueError):
        block.compare_questions(current, other[::-1])
    assert task.mean_answer({"v": [0, 1]}, {"v": [1, 0]}) == {"v": [0.5, 0.5]}
    with pytest.raises(ValueError):
        task.mean_answer({"v": [1]}, {"b": [1]})


def test_never_pass_a_loss_of_paired_explanations():
    summary = {n: [[3, 1]] * 5 for n in task.METHODS}
    summary["auto"] = [[4, 1]] * 5
    summary["auto_reverse"] = [[4, 1]] * 5
    assert grade.checks(summary)["order"] == {"main": True, "lexical": True}
    summary["auto_reverse"][2] = [5, 0]
    assert grade.checks(summary)["order"] == {"main": False, "lexical": False}
    assert not block.noninferior(summary["auto_reverse"], summary["auto"])


def test_same_name_reuse_requires_identical_cuts_and_cards(monkeypatch, tmp_path):
    archive = tmp_path / "locked"
    archive.mkdir()
    existing = archive / "result.mp4"
    existing.write_text("original")
    existing.with_suffix(".mp4.json").write_text("{}")

    def plan(a, title):
        cuts = [[a, a + 1]]
        return dict(cuts=cuts, chapters=[dict(id="A", title=title, cuts=cuts)], card_seconds=4)

    old = plan(1, "old")
    key = store.link.physical(old)
    save(archive / "plans.json", dict(plans={key: old}))
    save(archive / "movies.json", {key: dict(path=str(existing), sha256="old")})
    calls = []

    def fake(source, recipe, path):
        calls.append((recipe, Path(path)))
        return dict(output_sha256="old" if recipe == old else "generated", duration=5)

    monkeypatch.setattr(store, "check_resource", lambda: None)
    monkeypatch.setattr(store.p05_edit, "export", fake)
    target = tmp_path / "new"
    requests = dict(auto=plan(2, "old"), manual=plan(1, "reworded"), repeat=plan(2, "old"), control=old)
    store.interview(tmp_path, target, requests, archive)
    assert len(calls) == 3
    result = read(target / "movies.json")
    assert result["auto"] == result["repeat"]
    assert result["control"]["path"] == str(existing)
    for k in ("auto", "manual"):
        assert target in Path(result[k]["path"]).parents
    assert existing.read_text() == "original"
    with pytest.raises(ValueError):
        store.interview(tmp_path, target, {"../bad": old}, archive)


def test_basketball_bound_requires_nonoverlap():
    obs = [dict(start=i * 5, end=i * 5 + 5) for i in range(8)]
    episodes = [dict(id=i, start_s=5 * i, action_s=5 * i + 2, end_s=5 * i + 4) for i in (1, 2, 5)]
    assert rim_bound(obs, episodes, range(8), 2, True) == [3, 2]
    assert rim_bound(obs, episodes, range(8), 3, False) == [3, 2]
    with pytest.raises(ValueError):
        rim_bound(obs, episodes, [1, 2], 2, True)
