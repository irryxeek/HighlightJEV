import json

import pytest
from jev_frontiercut import brief_viewer as viewer

from highlightjev.contracts import file_digest


def save(path, data):
    path.write_text(json.dumps(data), encoding="utf-8")


def sample(root, code, source="example", card=False):
    folder = root / code
    movie = folder / "submission/result.mp4"
    movie.parent.mkdir(parents=True)
    movie.write_bytes(b"fixture")
    prompt = dict(instructions="Where & when?", criteria=dict(yes="Y", no="N", unclear="U"))
    save(
        folder / "inputs.json",
        dict(
            meta=dict(source=source),
            goal="Goal <one>",
            questions=dict(test0=prompt, test1=dict(instructions="rotated question")),
            order=["test0", "test1"],
            options=[["no", "yes", "unclear"], []],
        ),
    )
    cuts = [[10, 15], [30, 35]]
    plan = dict(cuts=cuts)
    if card:
        plan.update(card_seconds=4, chapters=[dict(title="Title", cuts=cuts)])
    save(folder / "plan.json", dict(plan=plan))
    save(
        movie.with_suffix(".mp4.json"),
        dict(
            source_sha256=source,
            output_sha256=file_digest(movie),
            duration=14 if card else 10,
            decoded=True,
            **(dict(plan=plan) if card else dict(cuts=cuts)),
        ),
    )


def test_overlap_uses_source_union_and_seeks_with_card_offsets():
    assert viewer.differences([(5, 10, 4), (12, 14, 9)], [(7, 13, 0), (7, 13, 6)]) == {
        "AB": [(7, 10, {"A": 6, "B": 0}), (12, 13, {"A": 9, "B": 5})],
        "A": [(5, 7, {"A": 4}), (13, 14, {"A": 10})],
        "B": [(10, 12, {"B": 3})],
    }


def test_private_page_keeps_prompt_order_and_excludes_cards_from_intersection(tmp_path):
    old, new = tmp_path / "A #", tmp_path / "B"
    sample(old, "P05", card=True)
    sample(new, "P05")
    save(new / "review_notes.json", {"P05": "图文 <script>alert(0)</script>"})
    save(new / "questions_zh.json", {"P05": {"test": "时间与地点"}})
    path = viewer.write_viewer(old, new)
    assert path.stat().st_mode & 0o077 == 0
    doc = path.read_text(encoding="utf-8")
    assert "../A%20%23/P05/submission/result.mp4" in doc and str(tmp_path) not in doc
    assert 'data-side="A" data-t="4"' in doc and 'data-side="B" data-t="0"' in doc
    assert "两版共用　10.00 秒" in doc and "100.0%" in doc
    assert doc.count("Where &amp; when?") == 2 and "rotated question" not in doc
    assert doc.index("<dt>no") < doc.index("<dt>yes")
    assert "图文 &lt;script&gt;" in doc and "时间与地点" in doc and "Goal &lt;one&gt;" in doc
    assert doc.count("未成片") == 4


def test_empty_plan_hides_stale_export_but_keeps_prompt(tmp_path):
    sample(tmp_path, "P01")
    save(tmp_path / "P01/plan.json", {"plan": {"cuts": []}})
    doc = viewer.build(tmp_path / "missing", tmp_path)
    assert "Where &amp; when?" in doc and "<video " not in doc
    assert "100.0%" not in doc and doc.count("未成片") == 6


def test_mismatched_source_never_publishes_a_comparison(tmp_path):
    sample(tmp_path / "old", "P08")
    sample(tmp_path / "new", "P08", source="different")
    with pytest.raises(ValueError, match="different source"):
        viewer.write_viewer(tmp_path / "old", tmp_path / "new")
    assert not (tmp_path / "new/index.html").exists()
