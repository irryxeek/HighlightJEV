"""Read-only HTTP viewer for saved verifier requests; no model runtime imports."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import mimetypes
import re
import threading
from collections import Counter
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import numpy as np
from PIL import Image

PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_RUN = Path("/ssd/linyifei/qvhighlights-zeroshot/revalue_direct_verifier_v1_1_2026-10-30")
DEFAULT_BASE = DEFAULT_RUN.parent / "reze_direct_grounding_qv100_v1_2_2026-10-30"
DEFAULT_DIAGNOSTICS = PROJECT / "comparisons/qwen_direct/revalue_verifier_offline_v1_2026-10-30"
WEB = PROJECT / "projects/revalue_trace_viewer/web"
STATIC = {
    "/": "index.html",
    "/index.html": "index.html",
    "/app.js": "app.js",
    "/model.mjs": "model.mjs",
    "/video.mjs": "video.mjs",
    "/style.css": "style.css",
    "/icon.svg": "icon.svg",
    "/tvsum": "tvsum.html",
    "/tvsum.html": "tvsum.html",
    "/tvsum.js": "tvsum.js",
    "/tvsum.css": "tvsum.css",
}


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def direct_outcome(evaluation):
    """Classify saved IoU proxy + saved verdict, without re-evaluating predictions."""
    if evaluation.get("evaluation_available") is False:
        return None
    negative, overlap = evaluation.get("gt_proxy_error"), evaluation.get("best_gt_iou")
    if not isinstance(negative, bool) or not isinstance(overlap, (float, int)):
        return None
    if not math.isfinite(overlap) or not 0 <= overlap <= 1 or negative != (overlap < 0.5):
        raise ValueError("Saved IoU and error proxy disagree")
    flagged = evaluation["verdict"] == "flagged"
    return dict(
        base_class="negative" if negative else "positive",
        outcome=("caught" if flagged else "missed")
        if negative
        else ("false_alarm" if flagged else "unflagged_positive"),
        iou=overlap,
        interval_changed=False,
    )


def direct_comparison(rows, queries):
    """Full fixed-cohort counts; paired arms never double-count the Direct base."""
    if not rows or any(r.get("comparison") is None for r in rows):
        return None
    candidates, arms = {}, {}
    for row in rows:
        candidate = row.get("candidate_id", row["id"])
        signature = (row["qid"], tuple(row["window"]), row["comparison"]["iou"])
        if candidate in candidates and candidates[candidate] != signature:
            raise ValueError("Paired arms disagree on the frozen Direct candidate")
        candidates[candidate] = signature
        arms.setdefault(row.get("arm", "verifier"), []).append(row)
    summaries = {}
    for arm, items in arms.items():
        if len({r.get("candidate_id", r["id"]) for r in items}) != len(items):
            raise ValueError("Duplicate candidate within a comparison arm")
        negative = [r for r in items if r["comparison"]["base_class"] == "negative"]
        positive = len(items) - len(negative)
        counts = Counter(r["comparison"]["outcome"] for r in items)
        caught, false_alarm = counts["caught"], counts["false_alarm"]
        summaries[arm] = dict(
            candidates=len(items),
            negatives=len(negative),
            positives=positive,
            caught=caught,
            missed=counts["missed"],
            false_alarm=false_alarm,
            unflagged_positive=counts["unflagged_positive"],
            negative_supported=sum(r["verdict"] == "supported" for r in negative),
            negative_insufficient=sum(r["verdict"] == "insufficient" for r in negative),
            negative_unavailable=sum(
                r["verdict"] not in ("flagged", "supported", "insufficient") for r in negative
            ),
            recall=caught / len(negative) if negative else None,
            precision=caught / (caught + false_alarm) if caught + false_alarm else None,
            false_alarm_rate=false_alarm / positive if positive else None,
        )
    return dict(
        baseline=dict(
            queries=len(queries),
            no_candidate_queries=sum(bool(q.get("baseline_no_valid_interval")) for q in queries),
            candidates=len(candidates),
            negatives=sum(s[2] < 0.5 for s in candidates.values()),
            positives=sum(s[2] >= 0.5 for s in candidates.values()),
        ),
        arms=summaries,
        source="completed_saved_evaluation",
        proxy_threshold=0.5,
        intervals_modified=False,
        grounding_gain_measured=False,
    )


def byte_range(header, size):
    """One HTTP byte range for native video seeking; end is inclusive."""
    if not header:
        return 0, size - 1
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
    if not match or not any(match.groups()) or size <= 0:
        raise ValueError("Unsatisfiable range")
    first, last = match.groups()
    if not first:
        length = int(last)
        if not length:
            raise ValueError("Unsatisfiable range")
        return max(0, size - length), size - 1
    start, end = int(first), min(int(last), size - 1) if last else size - 1
    if start >= size or end < start:
        raise ValueError("Unsatisfiable range")
    return start, end


class TraceStore:
    """Keep original states and source references, including invalid model responses."""

    def __init__(self, run=DEFAULT_RUN, base=DEFAULT_BASE, diagnostics=DEFAULT_DIAGNOSTICS):
        self.run, self.base = Path(run), Path(base) if base else None
        self.inputs = read_json(self.run / "inputs.json")
        self.evaluation = read_json(self.run / "evaluation.json")
        self.manifest = read_json(self.run / "manifest.json")
        self.by_id = {row["request_id"]: row for row in self.inputs}
        if len(self.by_id) != len(self.inputs):
            raise ValueError("Duplicate request IDs in frozen inputs")
        self.evaluated = {row["request_id"]: row for row in self.evaluation["rows"]}
        if self.by_id.keys() != self.evaluated.keys():
            raise ValueError("Input and evaluation candidate IDs differ")
        self.hashes = {
            name: sha256(self.run / name)
            for name in ("inputs.json", "evaluation.json", "ledger.json", "manifest.json")
        }
        expected_inputs = self.manifest.get("input_sha256", {}).get("inputs.json")
        if expected_inputs and self.hashes["inputs.json"] != expected_inputs:
            raise ValueError("Frozen input hash mismatch")
        self.records = {}
        ledger = read_json(self.run / "ledger.json")
        committed = {r["key"]: r.get("record_sha256") for r in ledger.get("attempts", [])}
        for request_id, row in self.by_id.items():
            if not re.fullmatch(r"[A-Za-z0-9_-]+", request_id):
                raise ValueError("Invalid frozen request ID")
            path = self.run / "records" / f"{request_id}.json"
            record = read_json(path)
            if committed.get(request_id) and sha256(path) != committed[request_id]:
                raise ValueError(f"Record hash mismatch: {request_id}")
            if record["request_id"] != request_id or record["window"] != row["window"]:
                raise ValueError(f"Input/record mismatch: {request_id}")
            if self.evaluated[request_id]["window"] != row["window"]:
                raise ValueError(f"Input/evaluation mismatch: {request_id}")
            self.records[request_id] = record
        self.diagnostics = {}
        self.reviewed = set()
        if diagnostics:
            root = Path(diagnostics)
            audit = root / "all_candidate_diagnostics.json"
            if audit.exists():
                # Optional notes must belong to the same immutable evaluation.
                receipt = root / "analysis.json"
                if (
                    receipt.exists()
                    and read_json(receipt).get("reused_evaluation_sha256") == self.hashes["evaluation.json"]
                ):
                    self.diagnostics = {r["request_id"]: r for r in read_json(audit)}
            selection = root / "case_review_receipt.json"
            if self.diagnostics and selection.exists():
                self.reviewed = {r["request_id"] for r in read_json(selection)["reviewed_cases"]}
        self.image = lru_cache(maxsize=128)(self._image)
        self._setup_media()

    def index(self):
        rows = []
        for position, source in enumerate(self.inputs):
            key = source["request_id"]
            evaluation, record = self.evaluated[key], self.records[key]
            rows.append(
                {
                    "id": key,
                    "order": position,
                    "qid": source["qid"],
                    "vid": source["vid"],
                    "query": source["query"],
                    "window": source["window"],
                    "candidate_rank": source["candidate_rank"],
                    "verdict": evaluation["verdict"],
                    "status": record["status"],
                    "frame_count": len(source["frames"]),
                    "reviewed": key in self.reviewed,
                    "comparison": direct_outcome(evaluation),
                }
            )
        return {
            "run_id": self.manifest.get("run_id", self.run.name),
            "model": Path(self.manifest.get("engine", {}).get("model", "Qwen3-VL-8B-Instruct")).name,
            "evaluated_at": self.evaluation.get("at"),
            "readonly": True,
            "cases": rows,
            "queries": self.evaluation.get("queries", []),
            "primary": self.evaluation["primary"],
            "hashes": self.hashes,
            "new_experiment_calls": 0,
            "direct_comparison": direct_comparison(rows, self.evaluation.get("queries", [])),
        }

    def case(self, request_id):
        source = self.by_id[request_id]
        record = self.records[request_id]
        try:
            raw = json.loads(record.get("raw_text", ""))
            assessment = raw if isinstance(raw, dict) else None
        except (ValueError, TypeError):
            assessment = None
        base_record = None
        if self.base:
            path = self.base / "records" / f"qv_{int(source['qid'])}.json"
            if path.is_file():
                if source.get("base_record_sha256") and sha256(path) != source["base_record_sha256"]:
                    raise ValueError("Base record hash mismatch")
                base_record = read_json(path)
        frames = [
            {**frame, "url": f"/api/cases/{request_id}/frames/{frame['id']}.png"}
            for frame in source["frames"]
        ]
        return {
            "id": request_id,
            "qid": source["qid"],
            "vid": source["vid"],
            "query": source["query"],
            "window": source["window"],
            "duration": source["duration"],
            "candidate_rank": source["candidate_rank"],
            "frames": frames,
            "assessment": assessment,
            "assessment_is_valid": record["status"] == "complete",
            "record": record,
            "evaluation": self.evaluated[request_id],
            "comparison": direct_outcome(self.evaluated[request_id]),
            "base_record": base_record,
            "media": self.video_metadata(request_id, base_record),
            "rendered_prompt": source.get("rendered_prompt", ""),
            "output_schema": source.get("output_schema", {}),
            "diagnostics": self.diagnostics.get(request_id),
            "reviewed": request_id in self.reviewed,
            "provenance": {
                "record_path": str(self.run / "records" / f"{request_id}.json"),
                "input_path": str(self.run / "inputs.json"),
                "frame_cache": source["frames_file"],
                "request_sha256": source.get("request_sha256"),
                "frame_cache_sha256": source.get("frame_file_sha256"),
                "hashes": self.hashes,
            },
        }

    def _setup_media(self):
        self._media_lock = threading.RLock()
        self._media_sources = None
        self._verified_videos = {}
        self._direct_model = "Qwen Direct"

    def video_source(self, request_id):
        source = self.by_id[request_id]  # Restrict to this viewer's frozen scope.
        if not self.base:
            return None
        with self._media_lock:
            if self._media_sources is None:
                manifest = read_json(self.base / "manifest.json")
                data = (self.base / "inputs.json").read_bytes()
                if hashlib.sha256(data).hexdigest() != manifest["input_sha256"]["inputs.json"]:
                    raise ValueError("Frozen Direct media input hash mismatch")
                self._media_sources = {r["qid"]: r for r in json.loads(data)}
                self._direct_model = Path(manifest.get("engine", {}).get("model", "Qwen Direct")).name
            media = self._media_sources[source["qid"]]
            if media["vid"] != source["vid"] or media["duration"] != source["duration"]:
                raise ValueError("Video identity/timebase mismatch")
            if not re.fullmatch(r"[a-f0-9]{64}", media.get("media_sha256", "")):
                raise ValueError("Missing frozen media hash")
            return media

    def video_metadata(self, request_id, base_record):
        try:
            media = self.video_source(request_id)
            if not media or not Path(media["video_path"]).is_file():
                return dict(available=False, error="没有可读取的原始视频文件")
            return dict(
                available=True,
                url=f"/api/cases/{request_id}/video.mp4",
                media_sha256=media["media_sha256"],
                direct_model=self._direct_model,
                direct_windows=(base_record or {}).get("parsed", {}).get("windows", []),
                gt_windows=self.evaluated[request_id].get("gt_windows", []),
                gt_available=self.evaluated[request_id].get("evaluation_available", True),
                timebase="dataset_clip_seconds",
                offset_seconds=0,
            )
        except (OSError, ValueError, KeyError) as error:
            return dict(available=False, error=f"原视频不可用：{error}")

    def video_file(self, request_id):
        with self._media_lock:
            media = self.video_source(request_id)
            if not media:
                raise KeyError(request_id)
            path = Path(media["video_path"])
            stat = path.stat()
            signature = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
            if self._verified_videos.get(path) != signature:
                if sha256(path) != media["media_sha256"]:
                    raise ValueError("Original video hash mismatch")
                self._verified_videos[path] = signature
            return path

    def _image(self, request_id: str, frame_id: str) -> bytes:
        source = self.by_id[request_id]
        frames = {f["id"]: f for f in source["frames"]}
        frame = frames[frame_id]  # Only old frames actually supplied to this request.
        pool = np.load(source["frames_file"], mmap_mode="r", allow_pickle=False)
        position = frame["parent_position"]
        if not isinstance(position, int) or not 0 <= position < len(pool):
            raise ValueError("Invalid saved frame position")
        pixels = np.array(pool[position], copy=True)
        if pixels.dtype != np.uint8 or list(pixels.shape) != frame["shape"]:
            raise ValueError("Frozen frame shape/dtype mismatch")
        if hashlib.sha256(pixels.tobytes()).hexdigest() != frame["pixels_sha256"]:
            raise ValueError("Frozen frame pixel hash mismatch")
        stream = io.BytesIO()
        Image.fromarray(pixels).save(stream, format="PNG")
        return stream.getvalue()


class LiveTraceStore(TraceStore):
    """Read committed Q/QV outputs during inference, without evaluating or reading GT."""

    def __init__(self, run, base=DEFAULT_BASE, scope=None):
        self.run, self.base = Path(run), Path(base) if base else None
        self.manifest = read_json(self.run / "manifest.json")
        all_inputs = read_json(self.run / "inputs.json")
        self.hashes = {name: sha256(self.run / name) for name in ("inputs.json", "manifest.json")}
        if self.hashes["inputs.json"] != self.manifest["input_sha256"]["inputs.json"]:
            raise ValueError("Frozen input hash mismatch")
        if len({r["request_id"] for r in all_inputs}) != len(all_inputs):
            raise ValueError("Duplicate frozen request IDs")
        self.scope = None
        change = self.run / "scope_change_to20.json"
        if scope is None and change.exists():
            pointer = read_json(change)
            scope = Path(pointer["scope_manifest"])
            if sha256(scope) != pointer["scope_manifest_sha256"]:
                raise ValueError("Scope manifest hash mismatch")
        if scope:
            scope_manifest = read_json(Path(scope))
            if Path(scope_manifest["run"]).resolve() != self.run.resolve():
                raise ValueError("Scope belongs to a different run")
            for name in ("inputs.json", "manifest.json"):
                if scope_manifest["run_bindings"][name] != self.hashes[name]:
                    raise ValueError("Scope input binding mismatch")
            self.scope = scope_manifest["scope"]
            keys = self.scope["request_ids"]
            if len(keys) != len(set(keys)) or keys != [r["request_id"] for r in all_inputs[: len(keys)]]:
                raise ValueError("Scope is not the frozen request prefix")
            self.inputs = all_inputs[: len(keys)]
        else:
            self.inputs = all_inputs
        self.by_id = {r["request_id"]: r for r in self.inputs}
        for key, row in self.by_id.items():
            if not re.fullmatch(r"[A-Za-z0-9_-]+", key) or row["arm"] not in ("Q", "QV"):
                raise ValueError("Invalid paired request identity")
        cohort = read_json(self.run / "cohort.json")
        if self.scope:
            cohort = [r for r in cohort if r["qid"] in self.scope["query_ids"]]
            if [r["qid"] for r in cohort] != self.scope["query_ids"]:
                raise ValueError("Scope query order mismatch")
        self.queries = [
            dict(
                qid=r["qid"],
                query=r["query"],
                candidate_count=len(r["candidate_ids"]),
                baseline_no_valid_interval=not r["candidate_ids"],
            )
            for r in cohort
        ]
        self.diagnostics, self.reviewed = {}, set()
        self._lock = threading.RLock()
        self.image = lru_cache(maxsize=128)(self._image)
        self.records, self.evaluated = {}, {}
        self.refresh()
        self._setup_media()

    def refresh(self):
        with self._lock:
            ledger_bytes = (self.run / "ledger.json").read_bytes()
            ledger = json.loads(ledger_bytes)
            self.hashes["ledger.json"] = hashlib.sha256(ledger_bytes).hexdigest()
            attempts = {a["key"]: a for a in ledger.get("attempts", [])}
            records, evaluated = {}, {}
            for key, row in self.by_id.items():
                attempt = attempts.get(key, {})
                status = attempt.get("status", "not_attempted")
                if attempt.get("record_sha256"):
                    data = (self.run / "records" / f"{key}.json").read_bytes()
                    if hashlib.sha256(data).hexdigest() != attempt["record_sha256"]:
                        raise ValueError(f"Record hash mismatch: {key}")
                    record = json.loads(data)
                    if (
                        record["request_id"] != key
                        or record["window"] != row["window"]
                        or record["status"] != status
                    ):
                        raise ValueError(f"Input/ledger/record mismatch: {key}")
                else:
                    if status in ("complete", "invalid"):
                        raise ValueError(f"Committed response missing hash: {key}")
                    # A file not yet committed in the ledger is not exposed as a finished response.
                    record = dict(
                        request_id=key,
                        window=row["window"],
                        status=status,
                        started_at=attempt.get("started_at"),
                    )
                if status == "complete":
                    verdict = (record.get("parsed") or {}).get("verdict")
                    if verdict not in ("flagged", "supported", "insufficient"):
                        raise ValueError(f"Valid record lacks saved verdict: {key}")
                else:
                    verdict = {"reserved": "running", "not_attempted": "pending"}.get(status, status)
                records[key] = record
                evaluated[key] = dict(
                    request_id=key, window=row["window"], verdict=verdict, evaluation_available=False
                )
            self.evaluation_ready = False
            # Only reuse completed, frozen CPU evaluation. Never load the label file here.
            receipt_path = self.run / "evaluation_complete.json"
            terminal_path = self.run / "campaign_exit.json"
            terminal = read_json(terminal_path) if terminal_path.exists() else None
            if receipt_path.exists() and terminal and terminal.get("all_launches_terminal_confirmed"):
                receipt = read_json(receipt_path)
                raw = (self.run / "evaluation.json").read_bytes()
                if hashlib.sha256(raw).hexdigest() != receipt["evaluation_sha256"]:
                    raise ValueError("Completed evaluation hash mismatch")
                if sha256(self.run / "prediction_freeze.json") != receipt["prediction_freeze_sha256"]:
                    raise ValueError("Prediction freeze hash mismatch")
                if receipt["ledger_sha256"] != self.hashes["ledger.json"]:
                    raise ValueError("Evaluation does not match terminal ledger")
                saved = {r["request_id"]: r for r in json.loads(raw)["rows"]}
                for key in evaluated:
                    if saved[key]["window"] != self.by_id[key]["window"]:
                        raise ValueError("Evaluation interval mismatch")
                    evaluated[key] = {**saved[key], "evaluation_available": True}
                self.hashes["evaluation.json"] = receipt["evaluation_sha256"]
                self.evaluation_ready = True
            self.records, self.evaluated, self.terminal = records, evaluated, terminal

    def index(self):
        with self._lock:
            self.refresh()
            rows = []
            for i, source in enumerate(self.inputs):
                key = source["request_id"]
                rows.append(
                    dict(
                        id=key,
                        order=i,
                        qid=source["qid"],
                        vid=source["vid"],
                        query=source["query"],
                        window=source["window"],
                        candidate_rank=source["candidate_rank"],
                        arm=source["arm"],
                        candidate_id=source["candidate_id"],
                        status=self.records[key]["status"],
                        verdict=self.evaluated[key]["verdict"],
                        frame_count=len(source["frames"]),
                        record_version=hashlib.sha256(
                            json.dumps(self.records[key], sort_keys=True).encode()
                        ).hexdigest(),
                        reviewed=False,
                        comparison=direct_outcome(self.evaluated[key]),
                    )
                )
            counts = Counter(r["status"] for r in rows)
            finished = sum(counts[s] for s in ("complete", "invalid", "runtime_error", "interrupted"))
            query_complete = sum(
                all(r["status"] in ("complete", "invalid") for r in rows if r["qid"] == q["qid"])
                and q["candidate_count"] > 0
                for q in self.queries
            )
            return dict(
                run_id=self.run.name,
                model=Path(self.manifest["engine"]["model"]).name,
                readonly=True,
                live=True,
                cases=rows,
                queries=self.queries,
                candidate_count=len({r["candidate_id"] for r in rows}),
                primary=dict(technical_or_unattempted=len(rows) - counts["complete"]),
                progress=dict(
                    total=len(rows),
                    finished=finished,
                    valid=counts["complete"],
                    invalid=counts["invalid"],
                    running=counts["reserved"],
                    pending=counts["not_attempted"],
                    queries_complete=query_complete,
                    status_counts=dict(counts),
                ),
                evaluation_ready=self.evaluation_ready,
                terminal_confirmed=bool(
                    self.terminal and self.terminal.get("all_launches_terminal_confirmed")
                ),
                scope=self.scope,
                hashes=dict(self.hashes),
                new_experiment_calls=0,
                direct_comparison=direct_comparison(rows, self.queries),
            )

    def case(self, request_id):
        with self._lock:
            self.refresh()
            result = super().case(request_id)
            source, record = self.by_id[request_id], self.records[request_id]
            result.update(
                arm=source["arm"],
                candidate_id=source["candidate_id"],
                contract=source["contract"],
                paired_request_id=f"{source['candidate_id']}__{'QV' if source['arm'] == 'Q' else 'Q'}",
                raw_assessment=result["assessment"],
                assessment=record.get("normalized_assessment") or result["assessment"],
                assessment_view="saved_reference_deduplicated_fields",
                evaluation_available=self.evaluation_ready,
            )
            result["provenance"]["hashes"] = dict(self.hashes)
            return result


def make_handler(store: TraceStore, web=WEB, tvsum=None, tvsum_root=None, tvsum_experiments=None):
    tvsum_store = tvsum
    tvsum_catalog = tvsum_experiments
    tvsum_lock = threading.Lock()

    def tvsum_data():
        nonlocal tvsum_store
        with tvsum_lock:
            if tvsum_store is None:
                from .tvsum_trace_viewer import ARTIFACT_ROOT, TVSumTraceStore

                tvsum_store = TVSumTraceStore(tvsum_root or ARTIFACT_ROOT)
            return tvsum_store

    def tvsum_experiment_data():
        nonlocal tvsum_catalog
        with tvsum_lock:
            if tvsum_catalog is None:
                from .tvsum_experiments import ARTIFACT_ROOT, TVSumExperiments
                tvsum_catalog = TVSumExperiments(tvsum_root or ARTIFACT_ROOT)
            return tvsum_catalog

    class Handler(BaseHTTPRequestHandler):
        def send_bytes(self, body, content_type, status=200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header(
                "Cache-Control", "private, max-age=60" if content_type.startswith("image/") else "no-store"
            )
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            try:
                if self.command != "HEAD":
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def send_json(self, body, status=200):
            self.send_bytes(
                json.dumps(body, ensure_ascii=False).encode(), "application/json; charset=utf-8", status
            )

        def send_video(self, request_id, media_store=None):
            path = (media_store or store).video_file(request_id)
            with path.open("rb") as stream:
                size = path.stat().st_size
                try:
                    start, end = byte_range(self.headers.get("Range"), size)
                except ValueError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                partial = bool(self.headers.get("Range"))
                self.send_response(206 if partial else 200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", str(end - start + 1))
                self.send_header("Cache-Control", "private, max-age=300")
                self.send_header("X-Content-Type-Options", "nosniff")
                if partial:
                    self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.end_headers()
                if self.command == "HEAD":
                    return
                stream.seek(start)
                remaining = end - start + 1
                try:
                    while remaining:
                        chunk = stream.read(min(256 * 1024, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        def do_GET(self):
            path = unquote(urlsplit(self.path).path)
            try:
                if path in STATIC:
                    asset = Path(web) / STATIC[path]
                    content_type = (
                        "text/javascript"
                        if asset.suffix in (".js", ".mjs")
                        else mimetypes.guess_type(asset.name)[0]
                    )
                    self.send_bytes(
                        asset.read_bytes(), (content_type or "application/octet-stream") + "; charset=utf-8"
                    )
                elif path == "/api/tvsum/experiments":
                    self.send_json(tvsum_experiment_data().catalog())
                elif match := re.fullmatch(r"/api/tvsum/experiments/([A-Za-z0-9_-]+)/cases", path):
                    self.send_json(tvsum_experiment_data().get(match[1]).index())
                elif match := re.fullmatch(r"/api/tvsum/experiments/([A-Za-z0-9_-]+)/cases/([A-Za-z0-9_-]+)/ground-truth", path):
                    self.send_json(tvsum_experiment_data().ground_truth(match[1],match[2]))
                elif match := re.fullmatch(r"/api/tvsum/experiments/([A-Za-z0-9_-]+)/cases/([A-Za-z0-9_-]+)/video\.mp4", path):
                    self.send_video(match[2], tvsum_experiment_data().get(match[1]))
                elif match := re.fullmatch(r"/api/tvsum/experiments/([A-Za-z0-9_-]+)/cases/([A-Za-z0-9_-]+)/frames/([A-Za-z0-9_]+)\.png", path):
                    self.send_bytes(tvsum_experiment_data().get(match[1]).image(match[2],match[3]), "image/png")
                elif match := re.fullmatch(r"/api/tvsum/experiments/([A-Za-z0-9_-]+)/cases/([A-Za-z0-9_-]+)/traces/([A-Za-z0-9_-]+)/([A-Za-z0-9_-]+)", path):
                    self.send_json(tvsum_experiment_data().get(match[1]).trace(match[2],match[3],match[4]))
                elif match := re.fullmatch(r"/api/tvsum/experiments/([A-Za-z0-9_-]+)/cases/([A-Za-z0-9_-]+)", path):
                    self.send_json(tvsum_experiment_data().get(match[1]).case(match[2]))
                elif path == "/api/tvsum/cases":
                    self.send_json(tvsum_data().index())
                elif match := re.fullmatch(r"/api/tvsum/cases/([A-Za-z0-9_-]+)/video\.mp4", path):
                    self.send_video(match[1], tvsum_data())
                elif match := re.fullmatch(r"/api/tvsum/cases/([A-Za-z0-9_-]+)/frames/(f\d+)\.png", path):
                    self.send_bytes(tvsum_data().image(*match.groups()), "image/png")
                elif match := re.fullmatch(r"/api/tvsum/cases/([A-Za-z0-9_-]+)", path):
                    self.send_json(tvsum_data().case(match[1]))
                elif path == "/api/cases":
                    self.send_json(store.index())
                elif match := re.fullmatch(r"/api/cases/([A-Za-z0-9_-]+)/video\.mp4", path):
                    self.send_video(match[1])
                elif match := re.fullmatch(r"/api/cases/([A-Za-z0-9_-]+)/frames/(f\d+)\.png", path):
                    self.send_bytes(store.image(*match.groups()), "image/png")
                elif match := re.fullmatch(r"/api/cases/([A-Za-z0-9_-]+)", path):
                    self.send_json(store.case(match[1]))
                else:
                    self.send_json({"error": "页面或记录不存在"}, 404)
            except KeyError:
                self.send_json({"error": "这条样本或帧不在冻结输入清单中"}, 404)
            except (OSError, ValueError) as error:
                self.send_json({"error": f"无法读取已保存的产物：{error}"}, 409)

        def do_HEAD(self):
            self.do_GET()

        def do_POST(self):
            self.send_json({"error": "只读查看器，不支持写入或运行实验"}, 405)

        do_PUT = do_POST
        do_DELETE = do_POST
        do_PATCH = do_POST

        def log_message(self, format, *args):
            if args and str(args[1]) not in ("200", "304"):
                super().log_message(format, *args)

    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=DEFAULT_RUN)
    parser.add_argument("--base-run", type=Path, default=DEFAULT_BASE)
    parser.add_argument("--diagnostics", type=Path, default=DEFAULT_DIAGNOSTICS)
    parser.add_argument("--scope-manifest", type=Path, help="Optional fixed query scope for paired runs")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--tvsum-root", type=Path, help="Existing completed TVSum artifact root")
    args = parser.parse_args()
    inputs = read_json(args.run / "inputs.json")
    if inputs and inputs[0].get("arm") in ("Q", "QV"):
        store = LiveTraceStore(args.run, args.base_run, args.scope_manifest)
    else:
        store = TraceStore(args.run, args.base_run, args.diagnostics)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(store, tvsum_root=args.tvsum_root))
    print(f"ReVALUE trace viewer: http://127.0.0.1:{server.server_port}", flush=True)
    print(f"Read-only: {len(store.inputs)} saved candidates. No inference or GPU runtime.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
