"""Full QV1550 / available Mr1888 event comparisons, reusing all completed results."""

import argparse
import concurrent.futures
import json
import multiprocessing
import os
import shutil
import time
import traceback
from pathlib import Path

from .campaign import atomic, read
from .contracts import digest, file_digest, write_json
from .event_rank import comparison_question
from .event_rank_experiment import BASELINE, WEIGHTS
from .event_rank_full_core import assemble_events, guarded_result, identity_plan, merge_plan, reachable_audit
from .event_rank_full_pixels import prepare_pixels
from .l2_pilot import load_l1
from .official import OfficialCachedBackend, add_vendor, load_processor, make_batch, tensor_digest
from .qa_weighted_full import window_scores
from .tg_full import verify_prior
from .tg_m2m4_pilot import visual_prefix

VERSION = "EVENT_RELATIVE_FULL_20261117_V1"
PROJECT = Path("/home/linyifei/MERIT")
PILOT = WEIGHTS.parent / "event_rank_qv20_mr20_20261117_v1"
ARCHIVE = PROJECT / "docs/artifacts/highlightjev_event_rank_full_2026-11-17/v1"
PROTOCOL = PROJECT / "docs/highlightjev_event_rank_full_protocol_2026-11-17.md"
REPORT = PROJECT / "docs/highlightjev_event_rank_full_results_2026-11-17.md"
PRIMARY = "QA_event_relative"


def check_plan(spec):
    original = read(WEIGHTS / "scope.json")
    if [(r["key"], r["dataset"]) for r in spec["cases"]] != [
        (r["key"], r["dataset"]) for r in original["cases"]
    ]:
        raise ValueError("Require the entire fixed full scope in original order")
    reused = {r["key"] for r in read(PILOT / "scope.json")["cases"]}
    if {r["key"] for r in spec["cases"] if r["reuse_event"]} != reused:
        raise ValueError("Reuse exactly all forty completed cases")
    limits = {
        "version": VERSION,
        "total_cases": 3438,
        "reused_cases": 40,
        "execution_authorized": True,
        "max_worker_starts": 4,
        "max_concurrent_gpus": 4,
        "max_worker_seconds": 21600,
        "max_gpu_seconds": 86400,
        "retries": 0,
        "new_L1_calls": 0,
        "new_weight_calls": 0,
        "new_TG_calls": 0,
        "generated_tokens": 0,
    }
    if any(spec[k] != v for k, v in limits.items()):
        raise ValueError("Full-scope independent limits changed")
    counts = [sum(r["max_new_attempts"] for r in spec["cases"] if r["shard"] == i) for i in range(4)]
    if counts != spec["max_attempts_per_shard"] or sum(counts) != spec["max_attempts"]:
        raise ValueError("Per-shard attempt bounds changed")
    if spec["max_logical_input_tokens"] != spec["max_attempts"] * spec["context"]:
        raise ValueError("Absolute logical token limit changed")


def prepare(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU preparation only")
    root.mkdir(parents=True, exist_ok=False)
    old = read(WEIGHTS / "scope.json")
    prior = dict(read(WEIGHTS / "prior_predictions.json")["files"])

    def protect(p):
        prior[str(p)] = file_digest(p)

    for source in (WEIGHTS, PILOT):
        done = read(source / "complete.json")
        if done["status"] != "complete" or file_digest(source / "results.json") != done["results_sha256"]:
            raise ValueError("Completed baseline/pilot changed")
        for name in ("scope.json", "results.json", "complete.json", "frozen_curves.json"):
            protect(source / name)
    prefixes = {}
    for p in WEIGHTS.glob("shard_*/requests.jsonl"):
        protect(p)
        with p.open() as f:
            for line in f:
                x = json.loads(line)
                if x["status"] == "complete":
                    key = x["question"]["id"].split(":")[1]
                    value = {"prefix_tokens": x["prefix_tokens"], "prefix_sha256": x["prefix_sha256"]}
                    if key in prefixes and prefixes[key] != value:
                        raise ValueError("Old independent-question video prefix changed")
                    prefixes[key] = value
    small = {r["key"]: r for r in read(PILOT / "scope.json")["cases"]}
    curves = read(WEIGHTS / "frozen_curves.json")
    rows, risk, safe_states, index = [], [], 0, 0
    for pos, row0 in enumerate(old["cases"], 1):
        key = row0["key"]
        reuse = key in small
        row = row0 | {"reuse_event": reuse, "shard": None if reuse else index % 4}
        index += int(not reuse)
        dst = root / "inputs" / key
        dst.mkdir(parents=True)
        src = WEIGHTS / "inputs" / key
        for name in ("input.json", "reference_cpu_complete.json"):
            protect(src / name)
            shutil.copy2(src / name, dst / name)
        if (
            file_digest(dst / "input.json")
            != read(dst / "reference_cpu_complete.json")["files"]["input.json"]
        ):
            raise ValueError("Original input identity changed")
        l1path = Path(row["qa_source"]) / "l1.json"
        l1 = read(l1path)
        items = load_l1(l1path)
        weights = read(WEIGHTS / "cases" / key / "weights.json")
        for folder in (Path(row["qa_source"]), WEIGHTS / "cases" / key):
            done = read(folder / "complete.json")
            if done["status"] != "complete":
                raise ValueError("Original score/weight incomplete")
            for name, sha in done["files"].items():
                if file_digest(folder / name) != sha:
                    raise ValueError("Frozen old prediction changed")
                prior[str(folder / name)] = sha
            protect(folder / "complete.json")
        protect(l1path)
        scores = {w["interval"]["id"]: window_scores(w, weights)[BASELINE] for w in l1}
        mp = merge_plan(row, items)
        audit = reachable_audit(mp, scores)
        safe_states += audit["states"]
        if not audit["unknown_floor_safe"]:
            risk.append(key)
        write_json(dst / "merge_plan.json", mp)
        write_json(dst / "local_scores.json", scores)
        write_json(dst / "reference_curves.json", curves[key])
        write_json(dst / "reachable_audit.json", audit)
        unmerged = assemble_events(mp, {q["question"]["id"]: [0.0, 1.0, 0.0] for q in mp["questions"]})
        identity_plan(row, l1, unmerged, scores, curves[key][BASELINE])
        if reuse:
            event_source = Path(small[key]["event_source"])
            previous = read(event_source / "l2.json")
            protect(event_source / "l2.json")
            ans = {
                q["question"]["id"]: d["probabilities"]
                for q, d in zip(mp["questions"], previous["decisions"], strict=True)
            }
            rebuilt = assemble_events(mp, ans)

            def canon(ev):
                return sorted([e["interval"] for e in ev], key=lambda interval: interval["start"])

            if (
                canon(rebuilt["events"]) != canon(previous["events"])
                or rebuilt["selected_ids"] != previous["selected_ids"]
            ):
                raise ValueError("Structural merger differs from completed L2")
            for q in mp["questions"]:
                old_plan = read(Path(small[key]["event_input_source"]) / "l2_plan.json")
                short_id = q["question"]["id"][len(key) + 1 :]
                if q["question"] != old_plan["questions"][short_id]["question"]:
                    raise ValueError("Merge question text differs from completed pilot")
            plan = identity_plan(row, l1, rebuilt, scores, curves[key][BASELINE])
            if plan != {
                k: v
                for k, v in read(PILOT / "inputs" / key / "event_plan.json").items()
                if k != "all_permutation_score_envelope"
            }:
                raise ValueError("Relative plan differs from completed pilot")
            out = root / "cases" / key
            out.mkdir(parents=True)
            oldout = PILOT / "cases" / key
            for name, sha in read(oldout / "complete.json")["files"].items():
                if file_digest(oldout / name) != sha:
                    raise ValueError("Pilot prediction changed")
                protect(oldout / name)
                shutil.copy2(oldout / name, out / name)
            protect(oldout / "complete.json")
            write_json(out / "event_plan.json", plan)
            write_json(
                out / "reuse.json",
                {
                    "source": str(oldout),
                    "new_model_calls": 0,
                    "old_attempts": read(oldout / "complete.json")["attempts"],
                },
            )
            write_json(
                out / "complete.json",
                {
                    "status": "complete",
                    "key": key,
                    "reused": True,
                    "new_attempts": 0,
                    "files": {p.name: file_digest(p) for p in out.iterdir() if p.is_file()},
                },
            )
            row["max_new_attempts"] = 0
        else:
            prefix = prefixes[key]
            # Upper bound over all reachable timestamps: text bytes + fixed chat/control overhead.
            t = {"start": row["duration"], "end": row["duration"]}
            longest = comparison_question(row, t, t, "bound", "ab")
            texts = [longest] + [q["question"] for q in mp["questions"]]
            bound = (
                prefix["prefix_tokens"]
                + max(len((q["query"] + "".join(q["options"])).encode()) for q in texts)
                + 512
            )
            if (bound + 63) // 64 * 64 > old["context"]:
                raise ValueError("Conservative complete-query context bound exceeded: " + key)
            write_json(
                dst / "question_contract.json",
                prefix | {"max_input_tokens_bound": bound, "options_merge": 3, "options_compare": 5},
            )
            row["max_new_attempts"] = len(mp["questions"]) + audit["max_comparison_calls"]
        row["merge_questions"] = 0 if reuse else len(mp["questions"])
        rows.append(row)
        if pos % 200 == 0:
            atomic(
                root / "preparing_status.json",
                {"processed": pos, "total": 3438, "new_model_calls": 0, "time": time.time()},
            )
            print("Prepared", pos, "/3438", flush=True)
    fields = (
        "model",
        "model_revision",
        "model_manifest_sha256",
        "vendor",
        "upstream_commit",
        "fps",
        "max_frames",
        "visual_tokens",
        "context",
        "max_pts_drift_seconds",
        "source_runs",
    )
    attempts = [sum(r["max_new_attempts"] for r in rows if r["shard"] == i) for i in range(4)]
    spec = {f: old[f] for f in fields} | {
        "version": VERSION,
        "cases": rows,
        "total_cases": 3438,
        "reused_cases": 40,
        "execution_authorized": True,
        "authorization": "User: 做一下全量测评; extend unchanged event-relative QV20/Mr20 method",
        "budget_owner": "Independent full event construction and relative ranking; no old balances transferred",
        "max_attempts": sum(attempts),
        "max_attempts_per_shard": attempts,
        "max_logical_input_tokens": sum(attempts) * old["context"],
        "new_merge_questions": sum(r["merge_questions"] for r in rows),
        "new_L1_calls": 0,
        "new_weight_calls": 0,
        "new_TG_calls": 0,
        "generated_tokens": 0,
        "retries": 0,
        "diagnostic_new_questions": 0,
        "max_worker_starts": 4,
        "max_concurrent_gpus": 4,
        "max_worker_seconds": 21600,
        "max_gpu_seconds": 86400,
        "max_queue_seconds": 7200,
        "max_stall_seconds": 600,
        "cpu_timeout_seconds": 300,
        "min_free_disk_bytes": 30 * 1024**3,
        "original_mr_test": 2000,
        "unavailable_mr": 112,
        "reuse_attempts": 670,
        "frozen_pilot_root": str(PILOT),
        "frozen_baseline_root": str(WEIGHTS),
        "export_guard": "Actual proposed known score <= -1: retain whole original curve and record abstention; all cases kept.",
        "failure_policy": "Stop owned run on technical failure; no retry; missing new condition gets zero full-denominator metric credit",
        "input_policy": "CPU exact old pixels/PTS before every new case; retain 26 audited QV tails, no synthetic frames",
        "cache_policy": "Separate official Cached merge and relative stages; reuse visual features only within video; no fresh/repeat calls",
    }
    check_plan(spec)
    write_json(root / "scope.json", spec)
    for name in ("model_manifest.json", "evaluation_binding.json", "metric_sources.json"):
        protect(WEIGHTS / name)
        shutil.copy2(WEIGHTS / name, root / name)
    write_json(
        root / "cpu_contracts.json",
        {
            "cases": 3438,
            "reused": 40,
            "identity_export_exact": True,
            "completed_pilot_plans_exact": True,
            "reachable_merge_states": safe_states,
            "potential_floor_risk_cases": risk,
            "model_calls": 0,
            "max_attempts": sum(attempts),
            "max_new_merge": spec["new_merge_questions"],
            "max_new_relative": sum(attempts) - spec["new_merge_questions"],
        },
    )
    write_json(root / "prior_predictions.json", {"files": prior, "old_inference_rerun": 0})
    verify_prior(root)
    print(json.dumps(read(root / "cpu_contracts.json")), flush=True)


def preflight(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU only")
    spec = read(root / "scope.json")
    check_plan(spec)
    add_vendor(spec["vendor"])
    rows = [next(r for r in spec["cases"] if r["shard"] == i) for i in range(4)]
    rows += [next(r for r in spec["cases"] if r["duration"] != r["annotation_duration"])]
    rows += [next(r for r in spec["cases"] if r["dataset"] == "mrhisum" and not r["reuse_event"])]
    new_rows = [r for r in spec["cases"] if not r["reuse_event"]]
    rows += [
        max(
            new_rows,
            key=lambda r: read(root / "inputs" / r["key"] / "question_contract.json")[
                "max_input_tokens_bound"
            ],
        )
    ]
    rows = list({r["key"]: r for r in rows}.values())
    processor = load_processor(spec["model"])
    markers = [processor.tokenizer.convert_tokens_to_ids(t) for t in ("<|vision_end|>", "<|video_pad|>")]
    qs = 0
    for row in rows:
        p = root / "inputs" / row["key"]
        mp = read(p / "merge_plan.json")
        record = read(p / "input.json")
        c = read(p / "question_contract.json")
        a, b = mp["intervals"][:2]
        samples = [q["question"] for q in mp["questions"]] + [
            comparison_question(row, a, b, "contract", "ab"),
            comparison_question(row, b, a, "contract", "ba"),
        ]
        for q in samples:
            batch = make_batch(processor, record, q, spec["context"])
            prefix = visual_prefix(batch["input_ids"][0].tolist(), *markers)
            if (
                tensor_digest(batch["input_ids"][0, : len(prefix)]) != c["prefix_sha256"]
                or len(prefix) != c["prefix_tokens"]
                or batch["input_ids"].numel() > c["max_input_tokens_bound"]
                or int(batch["score_mask"].sum()) != len(q["options"])
                or batch["decision_tasks"].tolist() != [1]
            ):
                raise ValueError("CPU complete native question contract differs")
            qs += 1
    with concurrent.futures.ProcessPoolExecutor(
        max_workers=4, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        results = list(pool.map(prepare_pixels, [str(root)] * len(rows), [r["key"] for r in rows]))
    write_json(
        root / "preflight.json",
        {"passed": True, "cases": results, "native_questions_checked": qs, "new_model_calls": 0},
    )


def freeze(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "" or not read(root / "preflight.json")["passed"]:
        raise RuntimeError("CPU preflight required")
    check_plan(read(root / "scope.json"))
    review = read(root / "cpu_review.json")
    if not review["passed"] or any(file_digest(p) != h for p, h in review["checked_sources"].items()):
        raise ValueError("Reviewed source changed")
    verify_prior(root)
    for name in ("event_rank.py", "official.py", "run.py", "prompts.py", "pipeline.py", "l2_pilot.py"):
        if file_digest(Path(__file__).parent / name) != file_digest(
            PILOT / "source_snapshot/highlightjev" / name
        ):
            raise ValueError("Pilot comparator/merger/backend changed")
    shutil.copy2(PROTOCOL, root / "PROTOCOL.md")
    target = root / "source_snapshot/highlightjev"
    target.mkdir(parents=True, exist_ok=False)
    for p in Path(__file__).parent.glob("*.py"):
        shutil.copy2(p, target / p.name)
    files = {
        str(p.relative_to(root)): file_digest(p)
        for p in root.rglob("*.json")
        if "source_snapshot" not in p.parts and p.name != "preparing_status.json"
    }
    for n in ("PROTOCOL.md", "cpu_tests.log", "cpu_lint.log"):
        files[n] = file_digest(root / n)
    write_json(
        root / "preparation.json",
        {
            "files": files,
            "sources": {str(p.relative_to(root)): file_digest(p) for p in target.glob("*.py")},
            "new_model_calls": 0,
        },
    )


def verify(root):
    for group in ("files", "sources"):
        for name, h in read(root / "preparation.json")[group].items():
            if file_digest(root / name) != h:
                raise ValueError("Frozen preparation changed: " + name)
    spec = read(root / "scope.json")
    check_plan(spec)
    add_vendor(spec["vendor"])
    return spec


def worker(root, index):
    import numpy as np
    import torch

    from .full_l1 import release_new_pixels
    from .run import Ledger

    spec = verify(root)
    if os.environ.get("CUDA_VISIBLE_DEVICES") != read(root / f"launch_{index}.json")["gpu_uuid"]:
        raise RuntimeError("Bounded queue only")
    shard = root / f"shard_{index}"
    shard.mkdir(exist_ok=False)
    count = spec["max_attempts_per_shard"][index]
    ledger = Ledger(
        shard / "requests.jsonl",
        None,
        spec | {"max_attempts": count, "max_logical_input_tokens": count * spec["context"]},
    )
    rows = [r for r in spec["cases"] if r["shard"] == index and not r["reuse_event"]]
    pool = concurrent.futures.ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    )
    completed = []
    backend = None
    current = None
    ids = set()

    def progress(phase):
        atomic(
            shard / "progress.json",
            {
                "phase": phase,
                "case": current,
                "completed": len(completed),
                "total": len(rows),
                "attempts": ledger.attempts,
                "time": time.time(),
            },
        )

    try:
        progress("loading_processor")
        processor = load_processor(spec["model"])
        future = pool.submit(prepare_pixels, str(root), rows[0]["key"])
        for pos, row in enumerate(rows):
            current = row["key"]
            progress("cpu_input")
            future.result(timeout=spec["cpu_timeout_seconds"])
            if pos + 1 < len(rows):
                future = pool.submit(prepare_pixels, str(root), rows[pos + 1]["key"])
            inp = root / "inputs" / current
            out = root / "cases" / current
            out.mkdir(parents=True, exist_ok=False)
            record = read(inp / "input.json")
            contract = read(inp / "question_contract.json")
            mp = read(inp / "merge_plan.json")
            if file_digest(inp / "pixels.npy") != read(inp / "cpu_complete.json")["files"]["pixels.npy"]:
                raise ValueError("Pixels changed")
            pixels = torch.from_numpy(np.load(inp / "pixels.npy", allow_pickle=False))
            progress("encoding")
            if tensor_digest(pixels) != record["pixels_sha256"]:
                raise ValueError("Pixel tensor changed")
            if backend is None:
                backend = OfficialCachedBackend(spec["model"], processor, record, pixels, spec["context"])
                write_json(shard / "model_load_receipt.json", backend.load_audit)
            else:
                backend.set_video(record, pixels)
            del pixels
            ledger.backend = backend
            before = ledger.attempts

            def cpu_contract(q, backend=backend, contract=contract):
                batch, audit = backend.cpu_batch(q)
                if (
                    audit["prefix_sha256"] != contract["prefix_sha256"]
                    or audit["prefix_tokens"] != contract["prefix_tokens"]
                    or audit["input_tokens"] > contract["max_input_tokens_bound"]
                    or batch["decision_tasks"].tolist() != [1]
                    or int(batch["score_mask"].sum()) != len(q["options"])
                ):
                    raise ValueError("Original prefix or new question contract differs")
                return {
                    "question_sha256": digest(q),
                    "input_ids_sha256": tensor_digest(batch["input_ids"]),
                    **audit,
                }

            def ask_stage(questions, phase, expected, backend=backend, cpu_contract=cpu_contract):
                answers = {}
                if not questions:
                    return answers, {"queries": 0, "misses": 0, "hits": 0, "evictions": 0}
                progress(phase)
                with torch.no_grad(), backend.model.video_cache(max_tokens=spec["context"]) as stats:
                    for q in questions:
                        if q["id"] in ids:
                            raise ValueError("Repeated question forbidden")
                        if cpu_contract(q) != expected[q["id"]]:
                            raise ValueError("Exact pre-forward input contract changed")
                        ids.add(q["id"])
                        answers[q["id"]] = ledger(q, phase)
                        progress(phase)
                    cache = dict(stats)
                if (
                    cache["queries"] != len(questions)
                    or cache["misses"] != 1
                    or cache["hits"] != len(questions) - 1
                    or cache["evictions"]
                ):
                    raise ValueError("Official cache lifecycle differs")
                return answers, cache

            merge_questions = [q["question"] for q in mp["questions"]]
            merge_contracts = {q["id"]: cpu_contract(q) for q in merge_questions}
            write_json(out / "merge_contracts.json", merge_contracts)
            merges, mc = ask_stage(merge_questions, "event_merge", merge_contracts)
            structure = assemble_events(mp, merges)
            write_json(out / "merge_responses.json", merges)
            write_json(out / "event_structure.json", structure)
            l1 = read(Path(row["qa_source"]) / "l1.json")
            scores = read(inp / "local_scores.json")
            plan = identity_plan(row, l1, structure, scores, read(inp / "reference_curves.json")[BASELINE])
            if len(plan["questions"]) > read(inp / "reachable_audit.json")["max_comparison_calls"]:
                raise ValueError("Adaptive comparison count exceeded bound")
            contracts = {q["id"]: cpu_contract(q) for q in plan["questions"]}
            write_json(out / "event_plan.json", plan)
            write_json(out / "comparison_contracts.json", contracts)
            write_json(
                out / "events_frozen_before_comparison.json",
                {
                    "event_plan_sha256": file_digest(out / "event_plan.json"),
                    "contracts_sha256": file_digest(out / "comparison_contracts.json"),
                    "merge_attempts_so_far": ledger.attempts - before,
                    "labels_accessed": False,
                },
            )
            responses, rc = ask_stage(plan["questions"], "event_relative", contracts)
            result = guarded_result(plan, responses, l1, row)
            write_json(out / "responses.json", responses)
            write_json(out / "ranking.json", result)
            write_json(
                out / "cache_receipt.json",
                {
                    "merge": mc,
                    "relative": rc,
                    "feature_id": backend.feature_id,
                    "prefix_sha256": backend.prefix_sha256,
                },
            )
            actual = ledger.attempts - before
            if actual != len(merges) + len(responses) or actual > row["max_new_attempts"]:
                raise ValueError("Unexpected per-case call count")
            write_json(
                out / "complete.json",
                {
                    "status": "complete",
                    "key": current,
                    "reused": False,
                    "new_attempts": actual,
                    "files": {p.name: file_digest(p) for p in out.iterdir() if p.is_file()},
                },
            )
            release_new_pixels(root, current)
            completed.append(current)
            ledger.answers.clear()
            progress("case_complete")
        write_json(
            shard / "complete.json",
            {
                "status": "complete",
                "completed": len(completed),
                "attempts": ledger.attempts,
                "successes": ledger.successes,
                "logical_input_tokens": ledger.tokens,
                "keys": completed,
                "peak_allocated_bytes": torch.cuda.max_memory_allocated(),
                "ledger_sha256": file_digest(ledger.path),
            },
        )
        progress("complete")
    except BaseException as exc:
        write_json(
            shard / "failure.json",
            {
                "case": current,
                "completed": len(completed),
                "error": repr(exc),
                "traceback": traceback.format_exc(),
                "attempts": ledger.attempts,
                "tokens": ledger.tokens,
                "retry": False,
            },
        )
        raise
    finally:
        pool.shutdown(wait=True, cancel_futures=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["prepare", "preflight", "freeze", "queue", "worker", "evaluate"])
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--shard", type=int)
    a = p.parse_args()
    if a.action == "queue":
        from .tg_full import queue

        queue(a.root, verify_fn=verify, module="highlightjev.event_rank_full")
    elif a.action == "worker":
        worker(a.root, a.shard)
    elif a.action == "evaluate":
        from .event_rank_full_analysis import evaluate

        evaluate(a.root)
    else:
        globals()[a.action](a.root)


if __name__ == "__main__":
    main()
