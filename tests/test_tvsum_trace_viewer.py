"""TVSum scope, immutable evidence, native ranking and read-only media contracts."""

import hashlib
import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import numpy as np
import pytest

from merit_qvh.trace_viewer import make_handler
from merit_qvh.tvsum_trace_viewer import DIRECT_RUN, FULL_RUN, READ_RUN, FrozenRun, TVSumTraceStore, digest


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return digest(path)


def object_hash(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def make_run(path, rows, arms, extra_inputs=None, nested=False):
    bank = dict(
        facts=[dict(id="g00.f00", group_id="g00", pts=[0, 0], frame_ids=["f0000"], text="Visible action", event_family="action", visibility="clear", missing_evidence=""),
               dict(id="g00.f01", group_id="g00", pts=[2, 2], frame_ids=["f0001"], text="Unread fact", event_family="other", visibility="clear", missing_evidence="")],
        value_evidence=[dict(id="g00.v.action", dimension="action", state="supported", source_fact_ids=["g00.f00"], why_watch="Visible action hypothesis", missing_evidence=""),
                        dict(id="g00.v.outcome", dimension="outcome", state="unknown", source_fact_ids=[], why_watch="", missing_evidence="Missing end")],
    )
    requests, attempts, predictions, metrics = [], [], {}, {}
    for arm in arms:
        predictions[arm], metrics[arm] = {}, {}
        for row in rows:
            vid = row["vid"]
            scores = [0.9, 0.8, 0.7] if arm == "B0" else [0.7, 0.9, 0.8]
            predictions[arm][vid] = scores
            metrics[arm][vid] = dict(vid=vid, Top5_AP=60 if arm == "B0" else 65, top5_indices=[0, 1, 2] if arm == "B0" else [1, 2, 0])
            if arm == "B0":
                continue
            memory = dict(F="g00.f00|Visible action", V="g00.v.action|supported", fact_ids=["g00.f00"], bank=bank,
                          packing_audit=dict(values=[dict(id="g00.v.action", kept=True), dict(id="g00.v.outcome", kept=False)]))
            memory_sha = write(path / "memory" / f"{vid}.json", memory)
            request = dict(request_id=f"{vid}__select_{arm}", vid=vid, arm=arm, rendered_prompt="Frozen input", source_memory_sha256=memory_sha if arm != "D" else None)
            requests.append(request)
            write(path / "requests_sent" / f"{request['request_id']}.json", request)
            record = dict(request_id=request["request_id"], vid=vid, arm=arm, status="complete", request_sha256=object_hash(request),
                          raw_text='{"picks":[]}', parsed=dict(groups=[dict(clip_ids=[0], frame_ids=["f0000"], fact_ids=["g00.f00"] if arm != "D" else [], reason="Grounded reason")], missing_evidence=""))
            record_sha = write(path / "records" / f"{request['request_id']}.json", record)
            attempts.append(dict(key=request["request_id"], status="complete", record_sha256=record_sha))
    input_hashes = {"rows.json": write(path / "rows.json", rows), "requests.json": write(path / "requests.json", requests)}
    for name, data in (extra_inputs or {}).items():
        input_hashes[name] = write(path / name, data)
    pred_data = dict(native=predictions) if nested else predictions
    pred_sha = write(path / "predictions.json", pred_data)
    evaluation = dict(metrics=dict(native=dict(per_video=metrics))) if nested else dict(per_video=metrics)
    eval_sha = write(path / "evaluation.json", evaluation)
    ledger_sha = write(path / "ledger.json", dict(attempts=attempts))
    write(path / "manifest.json", dict(input_sha256=input_hashes))
    write(path / "complete.json", dict(status="complete", evaluation_sha256=eval_sha, predictions_sha256=pred_sha, ledger_sha256=ledger_sha))


@pytest.fixture
def tvsum_store(tmp_path):
    pixels = np.zeros((2, 8, 8, 3), dtype=np.uint8)
    pixels[1] = 50
    frame_file = tmp_path / "frames.npy"
    np.save(frame_file, pixels)
    video = tmp_path / "source.mp4"
    video.write_bytes(bytes(range(128)) * 10)
    rows = [dict(vid=vid, query="Highlight of this video.", duration=6, clip_count=3, scores=[.9, .8, .7], original_top5=[0, 1, 2],
                 frames_file=str(frame_file), frames_file_sha256=digest(frame_file),
                 frames=[dict(id=f"f{i:04}", pts=i * 2, source_frame_id=i, pixels_sha256=hashlib.sha256(pixels[i].tobytes()).hexdigest()) for i in range(2)],
                 global_positions=[0, 1], media_path=str(video), media_sha256=digest(video)) for vid in ["new_a", "new_b", "old_a"]]
    parent = tmp_path / "cached_parent"
    make_run(parent, rows[2:], ["B0", "F", "FV"])
    binding = dict(parent=str(parent), complete_sha256=digest(parent / "complete.json"), cached_videos=["old_a"])
    full = tmp_path / FULL_RUN
    make_run(full, rows[:2], ["B0", "F", "FV"], dict(**{"cached_rows.json": rows[2:], "cached_source_binding.json": binding}))
    # Full50 predictions/evaluation include the cached subset without rerunning it.
    for filename in ["predictions.json", "evaluation.json"]:
        data, old = json.loads((full / filename).read_text()), json.loads((parent / filename).read_text())
        actual, cached = (data["per_video"], old["per_video"]) if filename == "evaluation.json" else (data, old)
        for arm in actual:
            actual[arm].update(cached[arm])
        new_hash = write(full / filename, data)
        receipt = json.loads((full / "complete.json").read_text())
        receipt["evaluation_sha256" if filename == "evaluation.json" else "predictions_sha256"] = new_hash
        write(full / "complete.json", receipt)
    make_run(tmp_path / DIRECT_RUN, rows[:2], ["B0", "D"], nested=True)
    make_run(tmp_path / READ_RUN, rows[:2], ["B0", "F_read"], nested=True)
    return TVSumTraceStore(tmp_path)


def test_scope_denominators_and_missing_methods_are_explicit(tvsum_store):
    scopes = {s["id"]: s for s in tvsum_store.index()["scopes"]}
    assert scopes["new40"]["metrics"]["D"] == dict(count=2, denominator=2, map=65)
    assert scopes["all50"]["metrics"]["D"] == dict(count=2, denominator=3, map=None)
    assert not tvsum_store.case("old_a")["methods"]["F_read"]["available"]
    assert tvsum_store.case("old_a")["methods"]["F_read"]["status"] == "not_run"


def test_native_top5_does_not_relabel_recommendations_or_unused_values(tvsum_store):
    methods = tvsum_store.case("new_a")["methods"]
    assert methods["F"]["top5"][0]["clip_id"] == 1
    assert methods["F"]["groups"][0]["clip_ids"] == [0]
    assert methods["D"]["facts"] == methods["F"]["values"] == methods["F_read"]["values"] == []
    assert [f["id"] for f in methods["F"]["facts"]] == ["g00.f00"]
    assert len(methods["F"]["bank"]["facts"]) == 2
    assert [v["id"] for v in methods["FV"]["values"]] == ["g00.v.action"]


def test_source_tampering_is_rejected(tvsum_store):
    path = tvsum_store.full.path / "records/new_a__select_F.json"
    record = json.loads(path.read_text()); record["raw_text"] = "changed"; write(path, record)
    with pytest.raises(ValueError, match="hash mismatch"):
        tvsum_store.case("new_a")
    pred = tvsum_store.reader.path / "predictions.json"
    pred.write_text("{}")
    with pytest.raises(ValueError, match="hash mismatch"):
        FrozenRun(tvsum_store.reader.path)


def test_media_pixels_ranges_and_existing_qv_routes_remain_readonly(tvsum_store):
    assert tvsum_store.image("new_a", "f0000").startswith(b"\x89PNG")
    with pytest.raises(KeyError):
        tvsum_store.image("new_a", "f9999")
    class QVStub:
        def index(self):
            return dict(dataset="QVHighlights")
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(QVStub(), tvsum=tvsum_store))
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    origin = f"http://127.0.0.1:{server.server_port}"
    try:
        for route in ["/tvsum", "/tvsum.js", "/tvsum.css", "/api/tvsum/cases", "/api/tvsum/cases/new_a"]:
            with urllib.request.urlopen(origin + route) as response:
                assert response.status == 200
        with urllib.request.urlopen(origin + "/api/cases") as response:
            assert json.load(response)["dataset"] == "QVHighlights"
        with urllib.request.urlopen(urllib.request.Request(origin + "/api/tvsum/cases/new_a/video.mp4", headers={"Range": "bytes=10-19"})) as response:
            assert response.status == 206 and response.read() == bytes(range(10, 20))
        for path, method, expected in [("/api/tvsum/cases/unknown", "GET", 404), ("/api/tvsum/cases", "POST", 405)]:
            with pytest.raises(urllib.error.HTTPError) as failure:
                urllib.request.urlopen(urllib.request.Request(origin + path, method=method))
            assert failure.value.code == expected
    finally:
        server.shutdown(); server.server_close(); thread.join()
