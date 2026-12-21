import json
from types import SimpleNamespace

import pytest
from jev_frontiercut import access


def catalog():
    return json.loads(access.CATALOG.read_text())


def test_first_three_count_and_range():
    a = list(access.first_three(catalog(), "en"))
    b = list(access.first_three(catalog(), "zh"))
    assert [t[0] for t in a[::2]] == ["P01-0001", "P05-0001", "P08-0001"]
    assert [v[2] for v in a[1::2]] == [v[2] for v in b[1::2]]
    assert sum(t[2]["size"] for t in a[1::2]) == 1391709440
    assert len(a) == 6 and all("tests" not in path for _, path, _ in a)
    with pytest.raises(ValueError):
        list(access.first_three(catalog(), "unknown"))


def test_absent_login_never_fetches():
    assert access.probe(catalog(), "en", SimpleNamespace(get_token=lambda: None)) == {
        "status": "login_required"
    }


def test_probe_only_and_bad_digest():
    data = catalog()
    meta = {f: i for _, f, i in access.first_three(data, "en")}

    def check(url, **args):
        assert args["token"] is True
        m = meta[url]
        return SimpleNamespace(
            etag=m.get("sha256", m.get("git_blob")), size=m["size"], commit_hash=access.REVISION
        )

    def link(name, path, **kw):
        assert name == access.DATASET and kw["revision"] == access.REVISION
        return path

    fake = SimpleNamespace(get_token=lambda: True, hf_hub_url=link, get_hf_file_metadata=check)
    res = access.probe(data, "en", fake)
    assert res["status"] == "readable" and res["files"] == 6
    fake.get_hf_file_metadata = lambda url, **kw: SimpleNamespace(
        etag="wrong", size=meta[url]["size"], commit_hash=access.REVISION
    )
    assert access.probe(data, "en", fake)["status"] == "revision_or_size_mismatch"


def test_existing_conflicting_input_not_replaced(tmp_path):
    data = catalog()
    _, rel, _ = next(access.first_three(data, "en"))
    p = tmp_path / rel
    p.parent.mkdir(parents=True)
    p.write_text("original")
    with pytest.raises(ValueError):
        access.download(data, "en", tmp_path, None)
    assert p.read_text() == "original"


@pytest.mark.parametrize(
    ("code", "status"),
    [
        (401, "check_login_and_access"),
        (403, "check_dataset_and_token_permissions"),
        (429, "rate_limited"),
        (500, "access_or_download_error"),
    ],
)
def test_error_does_not_repeat_signed_url_or_header(code, status):
    exc = RuntimeError("deliberately private path and header")
    exc.response = SimpleNamespace(status_code=code)
    details = access.failure(exc)
    assert details == {"status": status, "error_type": "RuntimeError", "http_status": code}


def test_hub_download_uses_frozen_version_and_skips_existing(tmp_path, monkeypatch):
    data = catalog()
    records = list(access.first_three(data, "en"))
    preexisting = tmp_path / records[0][1]
    preexisting.parent.mkdir(parents=True, exist_ok=True)
    preexisting.write_text("cached")
    calls = []

    def fake_download(repo, rel, **kw):
        assert repo == access.DATASET and kw["revision"] == access.REVISION
        assert kw["repo_type"] == "dataset" and kw["token"] is True
        assert kw["local_dir"] == str(tmp_path)
        calls.append(rel)
        dest = tmp_path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("downloaded")

    def fake_inspect(root, folder, item):
        assert root == tmp_path and (folder / item["path"]).is_file()
        return "ok"

    monkeypatch.setattr(access, "check_file", fake_inspect)
    hub = SimpleNamespace(hf_hub_download=fake_download)
    assert access.download(data, "en", tmp_path, hub)["status"] == "verified"
    assert calls == [rel for _, rel, _ in records[1:]]
    assert preexisting.read_text() == "cached"
    assert access.download(data, "en", tmp_path, hub)["status"] == "verified"
    assert len(calls) == 5
