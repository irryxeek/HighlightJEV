from copy import deepcopy

import pytest
from jev_frontiercut import p05_edit as edit


def timeline():
    topics = [
        "I studied chemistry in graduate school.",
        "Teaching gave me a fresh research topic in molecular biology.",
        "I went to work with Ben Hall on yeast genetics.",
        "Our interests in genetics and recombinant DNA came together.",
        "I learned from Ron Davis and his ideas.",
        "The yeast physical map project involved scale.",
    ]
    return [
        dict(
            start=i * 55,
            end=i * 55 + 52,
            asr=dict(inside=t),
            scores={name: dict(yes=0.8, no=0.1, unclear=0.1) for name in edit.questions()},
        )
        for i, t in enumerate(topics)
    ]


def test_prompt_structure():
    q = edit.questions()
    assert set(q) == {"guest", "chemistry", "hall", "davis", "essential"}
    assert all(
        len(prompt) > 10 and set(choices) == {"yes", "no", "unclear"} for prompt, choices in q.values()
    )


def test_host_turn_and_long_silence_excluded():
    windows = edit.candidates([(0, 1, "Why?"), (2, 8, "Because."), (14, 25, "Yes."), (30, 31, "Next?")], 33)
    assert len(windows) == 2
    assert 1 <= windows[0][0] < windows[0][1] < windows[1][0] < windows[1][1] <= 30
    assert windows[0][1] < 9 and windows[1][0] > 13


@pytest.mark.parametrize("words", [[], [(2, 3, "A"), (0, 1, "B")], [(0, 1, "Question?")], [(0, 7, "Hi.")]])
def test_invalid_words(words):
    with pytest.raises(ValueError):
        edit.candidates(words, 5)


def test_chronological_sections_and_budget():
    rows = timeline()
    src = deepcopy(rows)
    plan = edit.pick(rows)
    assert rows == src
    assert [chapter["id"] for chapter in plan["chapters"]] == list(edit.TOPICS)
    assert all(s["title"].endswith("?") for s in plan["chapters"])
    assert plan["cuts"] == [[r["start"], r["end"]] for r in rows]
    assert plan["seconds"] == 6 * 52 + 3 * edit.CARD_SECONDS


def test_guest_veto_and_failed_minimum():
    rows = timeline()
    rows[2]["scores"]["guest"] = dict(yes=0.1, no=0.8, unclear=0.1)
    with pytest.raises(ValueError):
        edit.pick(rows)
    rows = timeline()
    for row in rows:
        row["end"] = row["start"] + 25
    with pytest.raises(ValueError):
        edit.pick(rows)


def test_cards(tmp_path):
    from PIL import Image

    for i, (text, _) in enumerate(edit.TOPICS.values(), 1):
        path = tmp_path / f"{i}.png"
        edit._card(i, text, path)
        with Image.open(path) as image:
            assert image.size == (960, 540)
            assert image.getpixel((959, 220)) == image.getpixel((0, 0))
            assert image.getpixel((70, 124)) != image.getpixel((0, 0))
