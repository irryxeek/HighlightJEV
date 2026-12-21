"""Only tiny in-memory manifest fixtures and local data. No network, credentials or model."""

import hashlib
import json

import pytest
from jev_frontiercut import catalog as c


def fixture_catalog():
    media = b"small movie"
    items = []
    for edition in c.EDITIONS:
        for task in c.task_ids():
            prefix = f"tasks/{edition}/{task}/"
            path = "interview.mp4" if task.startswith("P05") else "source.webm"
            items.append(
                dict(
                    rfilename=prefix + "environment/Input/" + path,
                    size=len(media),
                    lfs=dict(sha256=hashlib.sha256(media).hexdigest(), size=len(media)),
                )
            )
            brief = edition.encode()
            blob = hashlib.sha1(b"blob 2\0" + brief, usedforsecurity=False).hexdigest()
            items.append(dict(rfilename=prefix + "instruction.md", size=2, blobId=blob))
    return dict(sha=c.REVISION, siblings=items)


def test_both_editions_of_snapshot_are_one_set_of_movies():
    data = json.loads(c.CATALOG.read_text())
    for lang in c.EDITIONS:
        info = c.inventory(data, edition=lang)
        assert info["distinct_media"] == info["tasks"] == 75
        assert info["media_bytes"] == 43_302_507_483
        assert {k: v["tasks"] for k, v in info["families"].items()} == c.COUNTS
        assert all("local_inputs" not in v for v in info["families"].values())
    assert all(
        x["instructions"]["en"]["git_blob"] != x["instructions"]["zh"]["git_blob"]
        for x in data["tasks"].values()
    )


def test_default_offline(monkeypatch, capsys):
    monkeypatch.setattr(c, "urlopen", lambda *a, **kw: pytest.fail("network access"))
    monkeypatch.setattr("sys.argv", ["catalog", "--family", "P08"])
    c.main()
    assert json.loads(capsys.readouterr().out)["tasks"] == 15


@pytest.mark.parametrize("bad", ["drift", "duplicate", "missing", "extra", "size", "pair", "escape"])
def test_fails_closed(bad):
    raw = fixture_catalog()
    rows = raw["siblings"]
    if bad == "drift":
        raw["sha"] = "0" * 40
    elif bad == "duplicate":
        rows.append(rows[0])
    elif bad == "missing":
        rows.pop()
    elif bad == "extra":
        rows[0]["rfilename"] = rows[0]["rfilename"].replace("0001", "9999")
    elif bad == "size":
        rows[0]["size"] = 100
    elif bad == "pair":
        rows[0]["lfs"]["sha256"] = "a" * 64
    elif bad == "escape":
        for item in rows:
            item["rfilename"] = item["rfilename"].replace("source.webm", "../source.webm")
    with pytest.raises(ValueError):
        c.build(raw)


def test_pinned_paths_and_content_across_roots(tmp_path):
    data = c.build(fixture_catalog())
    base = tmp_path / "tasks" / "zh"
    for idx, contents in enumerate([b"small movie", b"wrong movie", b"abc", None], 1):
        root = base / f"P05-{idx:04d}"
        video = root / "environment/Input/interview.mp4"
        video.parent.mkdir(parents=True)
        (root / "instruction.md").write_bytes(b"zh")
        if contents is not None:
            video.write_bytes(contents)
    outside = tmp_path / "hidden"
    outside.write_bytes(b"zh")
    (base / "P05-0005").mkdir()
    (base / "P05-0005/instruction.md").symlink_to(outside)
    (base / "P05-0006").mkdir()
    (base / "P05-0006/instruction.md").write_bytes(b"en")
    info = c.inventory(data, base, family="P05", details=True)
    assert info["edition"] == "zh"
    assert info["distinct_media"] == 1
    stats = info["families"]["P05"]
    assert stats["local_inputs"] == dict(ready=1, invalid=4, partial=1, missing=24)
    assert stats["checks"]["P05-0002"]["media"] == "hash_mismatch"
    assert stats["checks"]["P05-0003"]["media"] == "size_mismatch"
    assert stats["checks"]["P05-0005"]["instruction"] == "external_path"
    assert stats["checks"]["P05-0006"]["instruction"] == "hash_mismatch"
    assert c.inventory(data, tmp_path, "zh", "P05", True) == info
    assert c.inventory(data, base.parent, "zh", "P05", True) == info
    with pytest.raises(ValueError):
        c.inventory(data, base, "en")


def test_hf_pinned_snapshot_allows_only_expected_blob(tmp_path):
    data = c.build(fixture_catalog())
    folder = tmp_path / "snapshots" / c.REVISION / "tasks" / "en" / "P01-0001"
    folder.mkdir(parents=True)
    item = data["tasks"]["P01-0001"]["instructions"]["en"]
    blob = tmp_path / "blobs" / item["git_blob"]
    blob.parent.mkdir()
    blob.write_bytes(b"en")
    brief = folder / "instruction.md"
    brief.symlink_to(blob)
    assert c.check_file(folder.parent, folder, item) == "ok"
    brief.unlink()
    wrong = blob.with_name("bad")
    wrong.write_bytes(b"en")
    brief.symlink_to(wrong)
    assert c.check_file(folder.parent, folder, item) == "external_path"
