"""Frozen-input, single-prompt-treatment preparation and paired CPU comparison."""

import argparse
import concurrent.futures
import copy
import json
import multiprocessing
import os
import shutil
from pathlib import Path

from .contracts import digest, file_digest, write_json
from .dataset_input import question_items
from .evaluate_l1 import paired_interval
from .official import add_vendor, load_processor, make_batch, tensor_digest
from .package_value_prompts import VERSION, apply_guidance, specification
from .prepare import source_manifest

REFERENCE = Path(__file__).resolve().parents[2] / "docs/references/m2_m6_simplified_20261112"


def read(path):
    return json.loads(Path(path).read_text())


def transferred_items(row, old_items):
    expected = question_items(row)
    if digest(expected) != digest(old_items):
        raise ValueError("The original L1 prompts changed; reject an unpaired comparison")
    result = copy.deepcopy(old_items)
    for item in result:
        item["question"] = apply_guidance(item["question"], item["dimension"])
    return result


def prefix_digest(batch, processor):
    import torch

    ids = batch["input_ids"][0]
    end = processor.tokenizer.convert_tokens_to_ids("<|vision_end|>")
    video = processor.tokenizer.convert_tokens_to_ids("<|video_pad|>")
    positions = ((ids == end) & (torch.roll(ids, 1) == video)).nonzero().flatten()
    if not len(positions):
        raise ValueError("Missing native video prefix")
    return tensor_digest(ids[:int(positions[-1]) + 1])


def prepare_case(root, baseline, key):
    import torch

    torch.set_num_threads(2)
    root, baseline = Path(root), Path(baseline)
    spec = read(root / "scope.json")
    row = next(r for r in spec["cases"] if r["key"] == key)
    old, new = baseline / "inputs" / key, root / "inputs" / key
    new.mkdir(parents=True, exist_ok=False)
    old_receipt = read(old / "cpu_complete.json")
    for name, sha in old_receipt["files"].items():
        if file_digest(old / name) != sha:
            raise ValueError("Baseline input bytes changed")
    for name in ("pixels.npy", "input.json"):
        if name == "pixels.npy":
            os.link(old / name, new / name)
        else:
            shutil.copy2(old / name, new / name)
    record = read(new / "input.json")
    old_items = read(old / "questions.json")
    items = transferred_items(row, old_items)
    add_vendor(spec["vendor"])
    processor = load_processor(spec["model"])
    old_contract = read(old / "input_contract.json")
    first_old = make_batch(processor, record, old_items[0]["question"], spec["context"])
    if tensor_digest(first_old["input_ids"]) != old_contract[0]["input_ids_sha256"]:
        raise ValueError("Original tokenizer contract changed")
    prefix = prefix_digest(first_old, processor)
    contracts = []
    for item in items:
        batch = make_batch(processor, record, item["question"], spec["context"])
        if prefix_digest(batch, processor) != prefix:
            raise ValueError("Prompt treatment modified the visual prefix")
        contracts.append({"id": item["question"]["id"], "tokens": batch["input_ids"].shape[1],
                          "input_ids_sha256": tensor_digest(batch["input_ids"])})
    write_json(new / "questions.json", items)
    write_json(new / "input_contract.json", contracts)
    receipt = {"key": key, "question_count": len(items), "windows": old_receipt["windows"],
        "max_tokens": max(x["tokens"] for x in contracts), "frames": record["frames"], "visual_tokens": record["tokens"],
        "files": {name: file_digest(new / name) for name in
                  ("pixels.npy", "input.json", "questions.json", "input_contract.json")},
        "baseline_input_receipt_sha256": file_digest(old / "cpu_complete.json"),
        "visual_prefix_sha256": prefix, "same_pixels_and_pts": True, "same_options_and_intervals": True,
        "added_tokens_per_question": sorted({a["tokens"] - b["tokens"] for a, b in zip(contracts, old_contract, strict=True)}),
        "new_model_calls": 0, "cuda_initialized": torch.cuda.is_initialized()}
    if receipt["cuda_initialized"]:
        raise RuntimeError("CPU preparation initialized CUDA")
    write_json(new / "cpu_complete.json", receipt)
    return receipt


def prepare(root, baseline):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("Prepare with explicit CPU-only visibility")
    if read(baseline / "all_workers_exited.json")["status"] != "complete":
        raise ValueError("Baseline is not finished")
    for p, sha in read(baseline / "preparation.json")["source_files"].items():
        if file_digest(p) != sha:
            raise ValueError("Original inference/evaluation code changed")
    reference = read(REFERENCE / "source_manifest.json")
    for name, item in reference["files"].items():
        if file_digest(REFERENCE / name) != item["sha256"]:
            raise ValueError("Attachment content changed")
    if file_digest(REFERENCE / "original.zip") != reference["archive_sha256"]:
        raise ValueError("Attachment archive changed")
    spec = read(baseline / "scope.json")
    spec.update(version="highlightjev_l1_" + VERSION, treatment="append M2/M4 value definitions only",
                authorization="User asked to test the value prompts supplied in the M2-M6 attachment",
                budget_owner="independent M2/M4 L1 prompt comparison; no earlier allowances transferred",
                baseline_run=str(baseline), prompt_spec_sha256=specification()["sha256"],
                archive_sha256=reference["archive_sha256"])
    root.mkdir(parents=True, exist_ok=False)
    write_json(root / "scope.json", spec)
    write_json(root / "prompt_spec.json", specification())
    write_json(root / "reference_manifest.json", reference)
    baseline_files = {"results.json": file_digest(baseline / "results.json"),
                      "scope.json": file_digest(baseline / "scope.json"),
                      "prediction_freeze.json": file_digest(baseline / "prediction_freeze.json"),
                      "audit_summary.json": file_digest(baseline / "audit_summary.json")}
    for row in spec["cases"]:
        p = baseline / f"shard_{row['shard']}" / row["key"] / "complete.json"
        for name, sha in read(p)["files"].items():
            artifact = p.parent / name
            if file_digest(artifact) != sha:
                raise ValueError("Old prediction changed")
            baseline_files[str(artifact.relative_to(baseline))] = sha
    write_json(root / "baseline_binding.json", {"root": str(baseline), "files_sha256": baseline_files})
    for name in ("model_manifest.json", "evaluation_binding.json"):
        shutil.copy2(baseline / name, root / name)
    with concurrent.futures.ProcessPoolExecutor(max_workers=4, mp_context=multiprocessing.get_context("spawn")) as pool:
        jobs = [pool.submit(prepare_case, str(root), str(baseline), row["key"]) for row in spec["cases"]]
        receipts = []
        for job in concurrent.futures.as_completed(jobs):
            receipts.append(job.result())
            print(json.dumps({"prepared": receipts[-1]["key"], "count": len(receipts)}), flush=True)
    write_json(root / "input_audit.json", {"cases": receipts, "prepared": len(receipts),
        "baseline_inputs_reused": True, "new_frames_decoded": 0, "model_calls": 0, "gpu_allocations": 0})
    files = {str(p.relative_to(root)): file_digest(p) for p in root.rglob("*") if p.is_file()}
    frozen = {"files": files, "source_files": source_manifest(), "prepared": len(receipts),
              "new_model_calls": 0, "gpu_allocations": 0}
    write_json(root / "preparation.json", frozen)
    snapshot = root / "source_snapshot"
    snapshot.mkdir()
    for p in frozen["source_files"]:
        shutil.copy2(p, snapshot / Path(p).name)
    print(json.dumps({"prepared": len(receipts), "attempt_cap": spec["max_attempts"],
                      "max_context": max(r["max_tokens"] for r in receipts)}), flush=True)


def compare_results(current, old):
    """Full paired denominator; missing cases or metrics must not disappear."""
    output = {}
    for dataset, n in (("qv", 20), ("mrhisum", 10)):
        new_cases, old_cases = current["per_case"][dataset], old["per_case"][dataset]
        if set(new_cases) != set(old_cases) or len(new_cases) != n:
            raise ValueError("Changed full paired denominator")
        keys = list(old_cases)
        names = list(old_cases[keys[0]]["L1_4B"])
        output[dataset] = {
            "baseline_L1": old["summary"][dataset]["L1_4B"],
            "M2_M4_L1": current["summary"][dataset]["L1_4B"],
            "historical_REZE": old["summary"][dataset]["REZE_8B"],
            "paired_M2_M4_minus_baseline": {m: paired_interval([
                new_cases[k]["L1_4B"][m] - old_cases[k]["L1_4B"][m] for k in keys]) for m in names},
            "per_case": {k: {"baseline": old_cases[k]["L1_4B"], "M2_M4": new_cases[k]["L1_4B"],
                             "delta": {m: new_cases[k]["L1_4B"][m] - old_cases[k]["L1_4B"][m] for m in names}}
                         for k in keys}}
    return output


def compare(root):
    if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
        raise RuntimeError("CPU-only comparison required")
    binding = read(root / "baseline_binding.json")
    baseline = Path(binding["root"])
    for p, sha in binding["files_sha256"].items():
        if file_digest(baseline / p) != sha:
            raise ValueError("Frozen baseline changed")
    current, old = read(root / "results.json"), read(baseline / "results.json")
    result = {"version": VERSION, "results": compare_results(current, old),
        "single_intervention": "append reference-derived value definitions; longer prompt is inseparable from this change",
        "baseline_sha256": file_digest(baseline / "results.json"), "current_sha256": file_digest(root / "results.json"),
        "posthoc_label_filtering": False, "denominator": 30, "extra_model_calls": 0}
    write_json(root / "prompt_comparison.json", result)
    print(json.dumps({d: {k: v for k, v in x.items() if k != "per_case"} for d, x in result["results"].items()}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "compare"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    if args.action == "prepare":
        if args.baseline is None:
            parser.error("--baseline is required for preparation")
        prepare(args.root, args.baseline)
    else:
        compare(args.root)
