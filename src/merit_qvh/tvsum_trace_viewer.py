"""Read-only TVSum comparison backed by completed, frozen experiment artifacts."""

from __future__ import annotations

import hashlib
import io
import json
import math
import re
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np
from PIL import Image

ARTIFACT_ROOT = Path("/ssd/linyifei/qvhighlights-zeroshot")
FULL_RUN = "revalue_tvsum_relative_full50_27b_v1_2026-11-05"
DIRECT_RUN = "revalue_tvsum_overnight_27b_v1_2026-11-06/direct40"
READ_RUN = "revalue_tvsum_memory_read_27b_v1_2026-11-06"
METHODS = [
    dict(id="B0", label="REZE B0", color="#738393", description="历史 8B 密集评分基线"),
    dict(id="D", label="D · 直接选片", color="#406ca8", description="27B 同帧直接选片，不读取文本记忆"),
    dict(id="F", label="F · 事实记忆", color="#9c6b3c", description="27B 读取旧事实视图"),
    dict(id="F_read", label="F-read · 新读取", color="#197c71", description="同一事实库，优先候选附近与覆盖不同事件的事实"),
    dict(id="FV", label="FV · 事实＋价值", color="#9b5b91", description="27B 读取事实与旧版五类价值证据"),
]


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(path):
    sha = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def checked(path, expected):
    if not expected or digest(path) != expected:
        raise ValueError(f"TVSum frozen artifact hash mismatch: {Path(path).name}")
    return read(path)


class FrozenRun:
    def __init__(self, path):
        self.path = Path(path)
        self.complete = read(self.path / "complete.json")
        if self.complete.get("status") != "complete":
            raise ValueError("TVSum comparison requires completed evaluation")
        self.hashes = {}
        self.manifest = read(self.path / "manifest.json")
        self.evaluation = self.output("evaluation.json")
        self.predictions = self.output("predictions.json")
        self.ledger = self.output("ledger.json")
        self.attempts = {a["key"]: a for a in self.ledger["attempts"]}
        self.rows = self.input("rows.json")
        self.requests = {r["request_id"]: r for r in self.input("requests.json")}
        if len(self.attempts) != len(self.ledger["attempts"]):
            raise ValueError("Duplicate TVSum ledger entries")

    def output(self, name):
        path = self.path / name
        key = {"evaluation.json": "evaluation_sha256", "predictions.json": "predictions_sha256", "ledger.json": "ledger_sha256"}[name]
        expected = self.complete.get(key) or self.complete.get("output_sha256", {}).get(str(path))
        binding_path = self.path / "evaluation_input_hashes.json"
        binding_sha = self.complete.get("output_sha256", {}).get(str(binding_path))
        if not expected and binding_sha:
            expected = checked(binding_path, binding_sha).get(str(path))
        if not expected and name == "predictions.json":
            expected = self.evaluation.get("predictions_sha256")
        # Some completion receipts bind the ledger via the prediction freeze.
        if not expected and name == "ledger.json":
            freeze_path = self.path / "prediction_freeze.json"
            freeze_sha = self.complete.get("output_sha256", {}).get(str(freeze_path))
            if freeze_sha:
                freeze = checked(freeze_path, freeze_sha)
                expected = freeze.get("ledger_sha256")
        data = checked(path, expected)
        self.hashes[name] = expected
        return data

    def input(self, name):
        expected = self.manifest["input_sha256"].get(name)
        data = checked(self.path / name, expected)
        self.hashes[name] = expected
        return data

    def selection(self, vid, arm):
        key = f"{vid}__select_{arm}"
        attempt = self.attempts[key]
        record_path = self.path / "records" / f"{key}.json"
        record = checked(record_path, attempt.get("record_sha256"))
        if record["request_id"] != key or record["vid"] != vid or record.get("arm") != arm:
            raise ValueError("TVSum selection identity mismatch")
        sent_path = self.path / "requests_sent" / f"{key}.json"
        if sent_path.exists():
            request = read(sent_path)
        else:
            request = self.requests[key]
        encoded = json.dumps(request, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        if hashlib.sha256(encoded).hexdigest() != record["request_sha256"]:
            raise ValueError("TVSum request hash mismatch")
        memory = None
        if arm != "D":
            memory = checked(self.path / "memory" / f"{vid}.json", request["source_memory_sha256"])
        return dict(record=record, request=request, memory=memory, record_sha256=attempt["record_sha256"])


def video_metrics(evaluation, arm):
    items = evaluation["per_video"][arm]
    return {r["vid"]: r for r in items} if isinstance(items, list) else items


class TVSumTraceStore:
    def __init__(self, root=ARTIFACT_ROOT):
        root = Path(root)
        self.full = FrozenRun(root / FULL_RUN)
        self.direct = FrozenRun(root / DIRECT_RUN)
        self.reader = FrozenRun(root / READ_RUN)
        binding = self.full.input("cached_source_binding.json")
        parent = Path(binding["parent"])
        checked(parent / "complete.json", binding["complete_sha256"])
        self.cached = FrozenRun(parent)
        self.rows = self.full.rows + self.full.input("cached_rows.json")
        self.by_id = {r["vid"]: r for r in self.rows}
        self.new_ids = {r["vid"] for r in self.full.rows}
        self.cached_ids = {r["vid"] for r in self.cached.rows}
        if len(self.by_id) != len(self.rows) or self.new_ids & self.cached_ids:
            raise ValueError("TVSum fixed scopes overlap or contain duplicate videos")
        if self.cached_ids != set(binding["cached_videos"]):
            raise ValueError("TVSum cached scope mismatch")
        if {r["vid"] for r in self.direct.rows} != self.new_ids or {r["vid"] for r in self.reader.rows} != self.new_ids:
            raise ValueError("TVSum D/F-read scope differs from fixed new40")
        fixed_fields = ("duration", "clip_count", "frames", "global_positions", "original_top5", "choice_map")
        for run in (self.direct, self.reader):
            for row in run.rows:
                original = self.by_id[row["vid"]]
                if any(row.get(key) != original.get(key) for key in fixed_fields):
                    raise ValueError("TVSum paired input frame/candidate contract differs")
        self.scores = dict(self.full.predictions)
        self.scores["D"] = self.direct.predictions["native"]["D"]
        self.scores["F_read"] = self.reader.predictions["native"]["F_read"]
        self.metrics = {a: video_metrics(self.full.evaluation, a) for a in ("B0", "F", "FV")}
        self.metrics["D"] = video_metrics(self.direct.evaluation["metrics"]["native"], "D")
        self.metrics["F_read"] = video_metrics(self.reader.evaluation["metrics"]["native"], "F_read")
        for arm, scores in self.scores.items():
            expected_ids = self.new_ids if arm in ("D", "F_read") else set(self.by_id)
            if set(scores) != expected_ids or set(self.metrics[arm]) != expected_ids:
                raise ValueError("TVSum prediction/evaluation denominator mismatch")
            for vid, values in scores.items():
                if len(values) != self.by_id[vid]["clip_count"] or not all(math.isfinite(v) for v in values):
                    raise ValueError("TVSum score-vector length or values changed")
        self._media_lock = threading.RLock()
        self._media_verified = {}
        self.image = lru_cache(maxsize=96)(self._image)

    def index(self):
        scopes = []
        for scope_id, label, ids in [
            ("new40", "固定 40 视频 · 原 UMT train / 已用于开发", self.new_ids),
            ("val10", "旧 10 视频 · UMT val / 开发结果复用", self.cached_ids),
            ("all50", "全部 50 视频 · 零样本汇总", set(self.by_id)),
        ]:
            metrics = {}
            for method in METHODS:
                arm = method["id"]
                available = ids & set(self.metrics[arm])
                metrics[arm] = dict(
                    count=len(available), denominator=len(ids),
                    # Do not manufacture a full-scope mean from incomplete method coverage.
                    map=sum(self.metrics[arm][v]["Top5_AP"] for v in ids) / len(ids) if available == ids else None,
                )
            scopes.append(dict(id=scope_id, label=label, count=len(ids), metrics=metrics))
        return dict(
            dataset="TVSum", model="Qwen3.8-27B", readonly=True, new_experiment_calls=0,
            methods=METHODS, scopes=scopes,
            cases=[dict(vid=r["vid"], query=r["query"], duration=r["duration"],
                        scope="new40" if r["vid"] in self.new_ids else "val10", frame_count=len(r["frames"]),
                        metrics={a: self.metrics[a].get(r["vid"], {}).get("Top5_AP") for a in self.metrics})
                   for r in self.rows],
        )

    def _method(self, vid, arm):
        if vid not in self.scores[arm]:
            return dict(id=arm, available=False, status="not_run", reason="本条件仅运行固定 40 视频；旧 val10 未运行。")
        row = self.by_id[vid]
        metric = self.metrics[arm][vid]
        values = self.scores[arm][vid]
        if any(not isinstance(i, int) or not 0 <= i < len(values) for i in metric["top5_indices"]):
            raise ValueError("Invalid saved TVSum Top-5 index")
        top5 = [dict(clip_id=i, start=2 * i, end=min(2 * (i + 1), row["duration"]), score=values[i])
                for i in metric["top5_indices"]]
        result = dict(id=arm, available=True, status="baseline" if arm == "B0" else "complete",
                      metric=metric, scores=values, top5=top5, facts=[], values=[], groups=[])
        if arm == "B0":
            return result
        run = self.direct if arm == "D" else self.reader if arm == "F_read" else self.full if vid in self.new_ids else self.cached
        trace = run.selection(vid, arm)
        record, request, memory = trace["record"], trace["request"], trace["memory"]
        result.update(status=record["status"], groups=(record.get("parsed") or {}).get("groups", []),
                      missing_evidence=(record.get("parsed") or {}).get("missing_evidence", ""),
                      source_bindings=record.get("source_bindings", []), raw_text=record.get("raw_text", ""),
                      wire_parsed=record.get("wire_parsed"), record=record, request=request,
                      source_run=str(run.path), record_sha256=trace["record_sha256"],
                      abstained=record["status"] == "complete" and not (record.get("parsed") or {}).get("groups"),
                      fallback=record["status"] != "complete" or not (record.get("parsed") or {}).get("groups"))
        if memory:
            bank = memory["bank"]
            selected = set(memory["fact_ids"])
            result["facts"] = [f for f in bank["facts"] if f["id"] in selected]
            result["fact_ids"] = memory["fact_ids"]
            result["fact_memory"] = memory["F"]
            result["value_memory"] = memory.get("V", "") if arm == "FV" else ""
            result["bank"] = bank
            result["read_audit"] = memory.get("read_audit", memory.get("packing_audit"))
            if arm == "FV":
                kept = {v["id"] for v in memory.get("packing_audit", {}).get("values", []) if v["kept"]}
                result["values"] = [v for v in bank["value_evidence"] if v["id"] in kept]
        return result

    def case(self, vid):
        row = self.by_id[vid]
        return dict(
            vid=vid, query=row["query"], duration=row["duration"], clip_count=row["clip_count"],
            scope="new40" if vid in self.new_ids else "val10", original_top5=row["original_top5"],
            frames=[dict(f, url=f"/api/tvsum/cases/{vid}/frames/{f['id']}.png") for f in row["frames"]],
            global_positions=row["global_positions"],
            media=dict(available=Path(row["media_path"]).is_file(), url=f"/api/tvsum/cases/{vid}/video.mp4",
                       sha256=row["media_sha256"]),
            methods={m["id"]: self._method(vid, m["id"]) for m in METHODS},
            provenance={run.path.name: dict(run.hashes) for run in (self.full, self.direct, self.reader, self.cached)},
            independent_human_semantic_labels=0, new_experiment_calls=0,
        )

    def _image(self, vid, frame_id):
        row = self.by_id[vid]
        frame = next((f for f in row["frames"] if f["id"] == frame_id), None)
        if frame is None:
            raise KeyError(frame_id)
        pixels = np.load(row["frames_file"], mmap_mode="r", allow_pickle=False)[row["frames"].index(frame)]
        if hashlib.sha256(pixels.tobytes()).hexdigest() != frame["pixels_sha256"]:
            raise ValueError("TVSum input pixel hash mismatch")
        output = io.BytesIO()
        Image.fromarray(pixels).save(output, format="PNG")
        return output.getvalue()

    def video_file(self, vid):
        row = self.by_id[vid]
        path = Path(row["media_path"])
        with self._media_lock:
            stat = path.stat()
            signature = (stat.st_mtime_ns, stat.st_size)
            if self._media_verified.get(vid) != signature:
                if digest(path) != row["media_sha256"]:
                    raise ValueError("TVSum source video hash mismatch")
                self._media_verified[vid] = signature
        return path
