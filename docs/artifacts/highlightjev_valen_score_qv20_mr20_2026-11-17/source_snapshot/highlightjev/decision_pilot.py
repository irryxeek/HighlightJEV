"""Bounded six-window Decision QA pilot: conditional execution, shadow audit and batch check."""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import traceback
from collections import Counter
from pathlib import Path

from .campaign import atomic, read
from .contracts import DIMENSIONS, digest, file_digest, write_json
from .decision_prompts import questions
from .decision_types import compare_decision_outputs, interpret_window, required_followups
from .official import add_vendor, load_processor, make_batch, tensor_digest

VERSION = "L1_DECISION_CONDITIONAL_P1_20261116_V1"
PROJECT = Path("/home/linyifei/MERIT")
DESIGN = PROJECT / "docs/artifacts/highlightjev_l1_decision_design_2026-11-16/v1"
REFERENCE = Path("/ssd/linyifei/highlightjev/runs/tg_context_qv20_mr20_20261116_v1")
REPORT = PROJECT / "docs/highlightjev_l1_decision_conditional_p1_results_2026-11-16.md"
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_l1_decision_conditional_p1_2026-11-16"


def cpu_only():
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Use explicit CPU-only environment for preparation/evaluation")


def prepare(root):
    cpu_only()
    import torch

    from .tg_full import prepare_pixels

    torch.set_num_threads(2)
    root.mkdir(parents=True, exist_ok=False)
    old, design = read(REFERENCE / "scope.json"), read(DESIGN / "fixed_scope.json")
    all_windows = read(DESIGN / "fixed_windows.json")["windows"]
    selected = design["functional_selection"]
    if [s["case_key"] for s in selected] != ["qv_5926", "mrhisum_video_6643"]:
        raise ValueError("Original hash-selected six-window pilot changed")
    rows = []
    for selection in selected:
        original = next(c for c in old["cases"] if c["key"] == selection["case_key"])
        row = {k: original[k] for k in ("key", "dataset", "qid", "vid", "query", "query_condition",
                                        "duration", "annotation_duration", "video_path", "media_sha256")}
        row.update(reuse_tg=False, windows=[w for w in all_windows if w["window_id"] in selection["window_ids"]])
        rows.append(row)
    spec = {k: old[k] for k in ("model", "vendor", "model_revision", "model_manifest_sha256", "upstream_commit",
                                "fps", "max_frames", "visual_tokens", "context", "max_pts_drift_seconds")}
    spec.update(version=VERSION, cases=rows, execution_authorized=True,
                authorization="User: 做一下小规模测试; execute the fixed P1 two-video/six-window scope after CPU review",
                budget_owner=VERSION + ": independent new small test, no old budget transfer",
                max_attempts=216, max_logical_input_tokens=5308416, max_worker_seconds=900,
                max_gpu_seconds=900, max_worker_starts=1, max_concurrent_gpus=1, max_retries=0,
                generated_tokens=0, maximum_batch_size=4,
                unique_diagnostic_questions=108, serial_reference_questions=108, batch_validation_questions=108,
                request_phases=["conditional_initial", "conditional_followup", "shadow_audit", "batch_validation"],
                batch_probability_tolerance=1e-3, batch_score_tolerance=0.005,
                stop_on=["technical failure", "frozen contract change", "invalid probability", "batch mismatch", "budget limit"],
                no_metrics_from_partial_timelines=True, no_new_TG_or_audio_or_L2_or_L3=True,
                plan_revision="L1_DECISION_TYPES_20261116_V2_CONDITIONAL",
                threshold=0.70, case_failure_denominator=2, window_failure_denominator=6)
    write_json(root / "scope.json", spec)
    shutil.copy2(DESIGN / "prompt_templates.json", root / "prompt_templates.json")
    shutil.copy2(REFERENCE / "model_manifest.json", root / "model_manifest.json")
    protected = {str(p): file_digest(p) for p in [
        DESIGN / "manifest.json", DESIGN / "prompt_templates.json", DESIGN / "fixed_scope.json",
        DESIGN / "fixed_windows.json", REFERENCE / "scope.json", REFERENCE / "model_manifest.json"]}
    templates = read(root / "prompt_templates.json")
    add_vendor(spec["vendor"])
    processor = load_processor(spec["model"])
    end_id = processor.tokenizer.convert_tokens_to_ids("<|vision_end|>")
    video_id = processor.tokenizer.convert_tokens_to_ids("<|video_pad|>")
    receipts = []
    for row in rows:
        key = row["key"]
        folder, original = root / "inputs" / key, REFERENCE / "inputs" / key
        folder.mkdir(parents=True)
        for source, target in [("input.json", "input.json"), ("cpu_complete.json", "reference_cpu_complete.json"),
                               ("qa_contracts.json", "original_qa_contracts.json")]:
            shutil.copy2(original / source, folder / target)
            protected[str(original / source)] = file_digest(original / source)
        record = read(folder / "input.json")
        pixel_receipt = prepare_pixels(root, key)
        items, contracts = questions(row, row["windows"], templates), []
        expected_prefix = read(folder / "original_qa_contracts.json")[0]["visual_prefix_sha256"]
        for item in items:
            q = item["question"]
            batch = make_batch(processor, record, q, spec["context"])
            ids = batch["input_ids"][0]
            ends = ((ids == end_id) & (torch.roll(ids, 1) == video_id)).nonzero().flatten()
            if not len(ends):
                raise ValueError("Missing official video prefix boundary")
            split = int(ends[-1]) + 1
            if (batch["score_mask"].shape != (1, len(q["options"])) or not batch["score_mask"].all()
                    or batch["decision_tasks"].tolist() != [1]
                    or tensor_digest(ids[:split]) != expected_prefix):
                raise ValueError("Choice count, native task or original video prefix changed")
            contracts.append({"id": q["id"], "input_tokens": ids.numel(), "prefix_tokens": split,
                              "prefix_sha256": expected_prefix, "input_ids_sha256": tensor_digest(batch["input_ids"]),
                              "score_mask_sha256": tensor_digest(batch["score_mask"]), "options_count": len(q["options"])})
        write_json(folder / "questions.json", items)
        write_json(folder / "contracts.json", contracts)
        receipts.append({"key": key, "windows": len(row["windows"]), "questions": len(items),
                         "logical_tokens_once": sum(c["input_tokens"] for c in contracts),
                         "max_tokens": max(c["input_tokens"] for c in contracts),
                         "pixels_identical": pixel_receipt["original_pixels_and_PTS_identical"]})
        print(json.dumps(receipts[-1]), flush=True)
    if sum(r["questions"] for r in receipts) != 108 or max(r["max_tokens"] for r in receipts) > spec["context"]:
        raise ValueError("Question count/context contract failed")
    token_total = 2 * sum(r["logical_tokens_once"] for r in receipts)
    if token_total > spec["max_logical_input_tokens"] or torch.cuda.is_initialized():
        raise ValueError("CPU preparation exceeded token budget or initialized CUDA")
    write_json(root / "protected_sources.json", protected)
    write_json(root / "cpu_prepared.json", {"cases": receipts, "maximum_questions": 216,
               "exact_logical_tokens_if_all216_complete": token_total, "new_model_calls": 0, "cuda_initialized": False})


def freeze(root):
    cpu_only()
    if (root / "preparation.json").exists():
        raise ValueError("Preparation already frozen")
    review = read(root / "cpu_review.json")
    if review["status"] != "pass":
        raise ValueError("CPU review required before source freeze")
    target = root / "source_snapshot/highlightjev"
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob("*.py"):
        shutil.copy2(p, target / p.name)
    files = {}
    for p in root.rglob("*"):
        if p.is_file() and p.name not in {"preparation.log"}:
            files[str(p.relative_to(root))] = file_digest(p)
    write_json(root / "preparation.json", {"files": files, "frozen_at": time.time(),
                                          "new_model_calls": 0, "gpu_allocations": 0})
    print(json.dumps({"frozen_files": len(files), "preparation": str(root / "preparation.json")}))


def verify(root):
    for path, sha in read(root / "preparation.json")["files"].items():
        if file_digest(root / path) != sha:
            raise ValueError("Frozen file changed: " + path)
    for path, sha in read(root / "protected_sources.json").items():
        if file_digest(path) != sha:
            raise ValueError("Protected historical input changed: " + path)
    spec = read(root / "scope.json")
    if (spec["version"] != VERSION or not spec["execution_authorized"] or spec["max_attempts"] != 216
            or spec["max_worker_starts"] != 1 or spec["max_retries"] != 0):
        raise ValueError("Bounded P1 execution contract changed")
    add_vendor(spec["vendor"])
    return spec


def worker(root):
    import numpy as np
    import torch

    from .batched_decision_qa import PreparedDecisions, decision_batches
    from .batched_qa import install_batched_suffix
    from .fast_l1 import FastLedger
    from .official import OfficialCachedBackend

    spec = verify(root)
    launch = read(root / "launch.json")
    if os.environ.get("CUDA_VISIBLE_DEVICES") != launch["gpu_uuid"]:
        raise RuntimeError("Use this experiment's bounded supervisor")
    with (root / "worker_entered.json").open("x") as f:
        json.dump({"pid": os.getpid(), "time": time.time()}, f)
    ledger = FastLedger(root / "requests.jsonl", spec["max_attempts"],
                        spec["max_logical_input_tokens"], spec["max_worker_seconds"])
    backend = None
    completed_cases = []

    def progress(key, phase):
        atomic(root / "progress.json", {"case": key, "phase": phase, "attempts": ledger.attempts,
                                       "successes": ledger.successes, "tokens": ledger.tokens, "time": time.time()})

    try:
        processor = load_processor(spec["model"])
        for phase in ["serial", "batch"]:
            if phase == "batch":
                install_batched_suffix(backend.model)
            for row in spec["cases"]:
                key = row["key"]
                progress(key, phase + "_loading")
                folder, output = root / "inputs" / key, root / "cases" / key
                output.mkdir(parents=True, exist_ok=True)
                record, items = read(folder / "input.json"), read(folder / "questions.json")
                if items != questions(row, row["windows"], read(root / "prompt_templates.json")):
                    raise ValueError("Compiled question content changed")
                pixels = torch.from_numpy(np.load(folder / "pixels.npy", allow_pickle=False))
                if tensor_digest(pixels) != record["pixels_sha256"]:
                    raise ValueError("Frozen tensor pixels changed")
                if backend is None:
                    backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
                    write_json(root / "model_load_receipt.json", backend.load_audit)
                else:
                    backend.set_video(record, pixels)
                del pixels
                prepared = PreparedDecisions(backend, items, read(folder / "contracts.json"))
                answers = {}

                def call(ids, subphase, prepared=prepared, answers=answers, items=items, key=key):
                    values = ledger.call(prepared, ids, phase=subphase)
                    answers.update({items[i]["question"]["id"]: p for i, p in zip(ids, values, strict=True)})
                    progress(key, subphase)

                with torch.no_grad(), backend.model.video_cache(max_tokens=spec["context"]) as stats:
                    began = time.monotonic()
                    if phase == "serial":
                        initial = [i for i, x in enumerate(items) if x["family"] not in {"sufficient", "score"}]
                        for i in initial:
                            call([i], "conditional_initial")
                        needed, skipped = required_followups(items, answers, row["windows"])
                        for i in needed:
                            call([i], "conditional_followup")
                        conditional = [interpret_window(items, answers, w, row["dataset"], True) for w in row["windows"]]
                        # Persist production-shaped output before any shadow audit answers exist.
                        write_json(output / "conditional.json", {"windows": conditional,
                                   "questions_called": len(initial) + len(needed),
                                   "questions_skipped": [items[i]["question"]["id"] for i in skipped],
                                   "conditional_elapsed_seconds": time.monotonic() - began,
                                   "answers": dict(answers)})
                        for i in skipped:
                            call([i], "shadow_audit")
                        write_json(output / "serial_full.json", {"answers": answers,
                                   "windows": [interpret_window(items, answers, w, row["dataset"]) for w in row["windows"]],
                                   "elapsed_seconds": time.monotonic() - began,
                                   "features_sha256": backend.feature_sha256,
                                   "prefix_sha256": backend.prefix_sha256})
                        completed_cases.append(key)
                    else:
                        groups = decision_batches(prepared.batches, spec["maximum_batch_size"])
                        for ids in groups:
                            call(ids, "batch_validation")
                        full = read(output / "serial_full.json")
                        check = compare_decision_outputs(items, full["answers"], answers)
                        # Also check cross-question conflict, eligibility and controller routing.
                        changes = []
                        for w in row["windows"]:
                            for conditional in (False, True):
                                a = interpret_window(items, full["answers"], w, row["dataset"], conditional)
                                b = interpret_window(items, answers, w, row["dataset"], conditional)
                                def signature(x):
                                    return (x["eligibility"], x["primary_type"]["type"],
                                            [(d["status"], d["conflict"], d["route"]) for d in x["dimensions"].values()])
                                if signature(a) != signature(b):
                                    changes.append({"window": w["window_id"], "conditional": conditional})
                        check.update(controller_flips=changes, batch_sizes=[len(g) for g in groups],
                                     batch_elapsed_seconds=time.monotonic()-began,
                                     features_identical=full["features_sha256"] == backend.feature_sha256,
                                     prefix_identical=full["prefix_sha256"] == backend.prefix_sha256)
                        check["passed"] = check["passed"] and not changes and check["features_identical"] and check["prefix_identical"]
                        write_json(output / "batch_validation.json", check | {"answers": answers})
                        if not check["passed"]:
                            raise ValueError("Batch equivalence gate failed; preserve all prior outputs, no retry")
                    cache = dict(stats)
                    if (stats["queries"] != len(items) or stats["misses"] != 1
                            or stats["evictions"] != 0 or backend.features._version != backend.feature_version):
                        raise ValueError("Official prefix cache integrity/lifecycle contract failed")
                write_json(output / (phase + "_cache.json"), cache)
        write_json(root / "worker_complete.json", {"attempts": ledger.attempts, "successes": ledger.successes,
                   "tokens": ledger.tokens, "peak_allocated_bytes": torch.cuda.max_memory_allocated(),
                   "peak_reserved_bytes": torch.cuda.max_memory_reserved(), "serial_complete_cases": completed_cases})
    except BaseException as exc:
        write_json(root / "failure.json", {"error": repr(exc), "traceback": traceback.format_exc(),
                   "attempts": ledger.attempts, "successes": ledger.successes, "logical_tokens": ledger.tokens,
                   "serial_complete_cases": completed_cases, "automatic_retry": False})
        raise


def launch(root, gpu_uuid):
    cpu_only()
    from .run import gpu_status

    spec = verify(root)
    manifest = read(root / "model_manifest.json")
    if digest(manifest) != spec["model_manifest_sha256"]:
        raise ValueError("Frozen model manifest digest mismatch")
    for name, sha in manifest.items():
        if file_digest(Path(spec["model"]) / name) != sha:
            raise ValueError("Pinned model file changed: " + name)
    before = gpu_status(gpu_uuid)
    with (root / "launch.json").open("x") as f:
        json.dump({"gpu_uuid": gpu_uuid, "before": before, "started": time.time(),
                   "preparation_sha256": file_digest(root / "preparation.json")}, f, indent=2)
    env = dict(os.environ, CUDA_VISIBLE_DEVICES=gpu_uuid, PYTHONPATH=str(root / "source_snapshot"),
               OMP_NUM_THREADS="2", MKL_NUM_THREADS="2", OPENBLAS_NUM_THREADS="2", FLA_INTRACARD_CP="0",
               TOKENIZERS_PARALLELISM="false", PYTHONUNBUFFERED="1", PYTHONDONTWRITEBYTECODE="1")
    began, stop = time.monotonic(), None
    with (root / "worker.log").open("x") as log:
        child = subprocess.Popen([sys.executable, "-m", "highlightjev.decision_pilot", "worker", "--root", str(root)],
                                 env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        try:
            while child.poll() is None:
                elapsed = time.monotonic()-began
                if elapsed >= spec["max_worker_seconds"]-5 or shutil.disk_usage(root).free < 10*1024**3:
                    stop = "lifecycle_or_disk_limit"
                    os.killpg(child.pid, signal.SIGKILL)
                    break
                atomic(root / "status.json", {"phase": "running", "worker_pid": child.pid,
                       "gpu_uuid": gpu_uuid, "elapsed_seconds": elapsed, "time": time.time()})
                time.sleep(2)
            code = child.wait()
        except BaseException:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
            child.wait()
            raise
    write_json(root / "worker_exit.json", {"worker_pid": child.pid, "exit_code": code,
               "gpu_uuid": gpu_uuid, "gpu_seconds": time.monotonic()-began, "worker_starts": 1,
               "retries": 0, "stop_reason": stop})
    summarize(root)


def summarize(root):
    cpu_only()
    spec, exit_record = verify(root), read(root / "worker_exit.json")
    rows = [json.loads(line) for line in (root / "requests.jsonl").read_text().splitlines()] if (root / "requests.jsonl").exists() else []
    charged = [r for r in rows if r["status"] == "started"]
    complete = [r for r in rows if r["status"] == "complete"]
    cases = []
    for row in spec["cases"]:
        p = root / "cases" / row["key"]
        case = {"key": row["key"], "dataset": row["dataset"], "query": row["query"],
                "expected_windows": row["windows"], "serial_complete": (p / "serial_full.json").exists(),
                "batch_complete": (p / "batch_validation.json").exists()}
        if case["serial_complete"]:
            conditional, full = read(p / "conditional.json"), read(p / "serial_full.json")
            details = []
            for c, f in zip(conditional["windows"], full["windows"], strict=True):
                details.append({"window_id": c["window_id"], "bounds": c["bounds"],
                    "eligibility": c["eligibility"], "primary_type": c["primary_type"]["type"],
                    "candidate": c["candidate"]["state"], "C_conditional": c["fusion"],
                    "A_score_only": f["A_score_only"], "B_full_decision": f["fusion"], "QA4_max": f["QA4_max"],
                    "dimensions": {d: {"presence": c["dimensions"][d]["presence"],
                        "conditional_status": c["dimensions"][d]["status"],
                        "conditional_value": c["dimensions"][d]["fusion_value"],
                        "shadow_or_full_raw_score": f["dimensions"][d]["raw_score"],
                        "full_grade_unknown": f["dimensions"][d]["grade"]["unknown"],
                        "full_sufficiency": f["dimensions"][d]["sufficiency"]["state"],
                        "full_conflict": f["dimensions"][d]["conflict"]} for d in DIMENSIONS}})
            case.update(windows=details, conditional_questions=conditional["questions_called"],
                        skipped_questions=len(conditional["questions_skipped"]),
                        full_questions=len(full["answers"]))
        if case["batch_complete"]:
            case["batch_validation"] = {k:v for k,v in read(p / "batch_validation.json").items() if k != "answers"}
        cases.append(case)
    dims = [v for c in cases for w in c.get("windows", []) for v in w["dimensions"].values()]
    skipped = [d for d in dims if d["conditional_status"] == "skipped_negative"]
    phases = dict(Counter(r["phase"] for r in charged))
    outcome = {"version": VERSION, "cases": cases, "complete_windows": sum(len(c.get("windows",[])) for c in cases),
               "expected_cases": 2, "expected_windows": 6, "expected_dimensions": 30,
               "presence_states": dict(Counter(d["presence"]["state"] for d in dims)),
               "skipped_dimensions": len(skipped),
               "skipped_with_unknown_score": sum(d["full_grade_unknown"] for d in skipped),
               "skipped_with_raw_score_ge3": sum(d["shadow_or_full_raw_score"] is not None and d["shadow_or_full_raw_score"] >= 3 for d in skipped),
               "model_conflicts": sum(d["full_conflict"] for d in dims),
               "cost": {"attempts": len(charged), "successes": len(complete), "max_attempts":216,
                        "logical_input_tokens":sum(r["input_tokens"] for r in charged), "phases":phases,
                        "generated_tokens":0, "gpu_seconds":exit_record["gpu_seconds"], "worker_starts":1, "retries":0,
                        "ledger_sha256":file_digest(root / "requests.jsonl") if rows else None},
               "technical_pass":exit_record["exit_code"] == 0 and (root / "worker_complete.json").exists(),
               "full_timeline_metrics_computed":False, "human_labels_available":False,
               "inference": "Shadow score disagreement is model inconsistency, not ground-truth confirmed false negatives."}
    write_json(root / "results.json", outcome)
    lines = ["# HighlightJEV L1 条件 QA：六窗口功能小测", "", f"版本：`{VERSION}`。", "",
             "固定 QV / Mr.HiSum 各一视频、三个窗口；复用原像素、PTS、模型和官方 Cached。范围不支持完整 mAP/F1。", "",
             f"技术完成：{outcome['technical_pass']}；完整诊断窗口 {outcome['complete_windows']}/6。",
             f"存在性状态：{outcome['presence_states']}。跳过维度 {len(skipped)}/30。",
             f"被跳过维度中，补充诊断评分未知 {outcome['skipped_with_unknown_score']}，原始期望≥3 为 {outcome['skipped_with_raw_score_ge3']}。",
             "上述统计衡量模型判断间的一致性，尚无独立人工标签，不能当作漏检率或准确率。", "",
             "| 数据集 / 窗口 | 存在性明确否 | 条件融合 | 完整 score 平均 | query 状态 |", "|---|---:|---:|---:|---|"]
    for c in cases:
        for w in c.get("windows",[]):
            def fmt(x):
                return "未知" if x is None else f"{x:.4f}"
            n = sum(v["conditional_status"] == "skipped_negative" for v in w["dimensions"].values())
            lines.append(f"| {c['key']} {w['bounds']} | {n} | {fmt(w['C_conditional'])} | {fmt(w['A_score_only'])} | {w['eligibility']} |")
    lines += ["", "## 调用与批处理", "", f"总尝试 {len(charged)}/216，成功 {len(complete)}；阶段分账：`{phases}`。",
              f"逻辑输入 token {outcome['cost']['logical_input_tokens']:,}；GPU 生命周期 {exit_record['gpu_seconds']:.3f} 秒；一次 worker，零重试。",
              "实际测试成本包含条件调用、影子审计和批处理复核；不得把计划中跳过的题数报成整个测试已节省的成本。", ""]
    for c in cases:
        if "batch_validation" in c:
            v=c["batch_validation"]
            lines.append(f"- {c['key']}：batch 通过={v['passed']}，概率最大差={v['max_probability_error']:.8f}，分数最大差={v['max_score_error']:.8f}，状态翻转={len(v['decision_flips'])}。")
    if (root / "failure.json").exists():
        lines += ["", "## 保留的失败", "", read(root / "failure.json")["error"]]
    lines += ["", "## 产物与复核", "", f"原运行目录：`{root}`。",
              "保留冻结提示、原始概率、逐题账本、条件分支输出、全部影子题、串行与 batch 差异、源码快照及 CPU 审查。未运行 L2/L3、TG 或多模态补证。", ""]
    text="\n".join(lines)
    (root / "REPORT.md").write_text(text)
    REPORT.write_text(text)
    ARCHIVE.mkdir(parents=True, exist_ok=False)
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix == ".npy" or "__pycache__" in p.parts:
            continue
        out=ARCHIVE/p.relative_to(root)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p,out)
    receipt={"status":"complete" if outcome["technical_pass"] else "diagnostic_incomplete",
             "results_sha256":file_digest(root/"results.json"), "report_sha256":file_digest(REPORT),
             "worker_exit":exit_record, "new_model_calls":len(charged), "automatic_next_experiment":False}
    write_json(root/"complete.json",receipt)
    write_json(ARCHIVE/"complete.json",receipt)
    atomic(root/"status.json",{"phase":receipt["status"],"attempts":len(charged),"time":time.time()})
    print(json.dumps(receipt,ensure_ascii=False),flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode",choices=["prepare","freeze","launch","worker","summarize"])
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--gpu-uuid")
    args=parser.parse_args()
    if args.mode == "launch":
        if not args.gpu_uuid:
            parser.error("--gpu-uuid is required")
        launch(args.root.resolve(),args.gpu_uuid)
    else:
        globals()[args.mode](args.root.resolve())


if __name__ == "__main__":
    main()
