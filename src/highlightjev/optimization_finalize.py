"""CPU-only final accounting, preserving the runner's pre-finalization receipts."""

import argparse
import hashlib
import json
import time
from pathlib import Path


def load(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temporary.replace(path)


def finalize(root):
    receipt = root / "optimization_finalized.json"
    if receipt.exists():
        done = load(root / "complete.json")
        if done["results_sha256"] != sha(root / "results.json") or done["report_sha256"] != sha(root / "REPORT.md"):
            raise ValueError("Finalized results/report changed")
        return load(receipt)
    if load(root / "status.json")["phase"] != "complete":
        raise ValueError("Wait for the entire runner, including CPU evaluation, to finish")
    result, validation, spec = (load(root / n) for n in ("results.json", "batch_validation.json", "scope.json"))
    complete = load(root / "complete.json")
    if complete["results_sha256"] != sha(root / "results.json"):
        raise ValueError("Scientific result hash changed")
    # Input failures have zero model calls: the original formal ceiling is not
    # the actual number of requests. Keep both explicitly in the final receipt.
    costs = {"formal_attempts_actual": sum(r["attempts"] for r in result["new_costs"]),
        "formal_attempt_limit": spec["max_attempts"],
        "formal_input_tokens_actual": sum(r["logical_input_tokens"] for r in result["new_costs"]),
        "diagnostic_attempts_actual": validation["diagnostic_attempts"],
        "diagnostic_input_tokens_actual": validation["diagnostic_tokens"],
        "reused_pilot_attempts": result["reused_successes"],
        "gpu_seconds_including_predecessor_validation_continuation": complete["gpu_seconds"],
        "selected_batch_size": validation["selected_batch_size"],
        "input_failures": result["input_failures"], "date": "2026-11-13"}
    costs["cumulative_actual_excluding_pilot"] = costs["formal_attempts_actual"] + costs["diagnostic_attempts_actual"]
    for name in ("complete.json", "optimization_costs.json", "REPORT.md"):
        path = root / name
        if path.exists():
            target = root / (name + ".runner_snapshot")
            with target.open("xb") as f:
                f.write(path.read_bytes())
    save(root / "optimization_costs.json", costs)
    with (root / "REPORT.md").open("a") as f:
        f.write(f"\n最终逐账本核算：正式实际 {costs['formal_attempts_actual']:,} 次，"
                f"额外优化诊断 {costs['diagnostic_attempts_actual']:,} 次；"
                f"正式上限 {costs['formal_attempt_limit']:,} 次不是实际消耗。"
                "旧小样本复用另列；零调用输入失败保留完整分母。\n")
    complete.update(report_sha256=sha(root / "REPORT.md"), optimization_costs_sha256=sha(root / "optimization_costs.json"),
                    metadata_finalized=True, pre_finalization_receipt="complete.json.runner_snapshot")
    save(root / "complete.json", complete)
    value = {"formal_predictions_modified": False, "results_sha256": complete["results_sha256"],
             "costs": costs, "complete_sha256": sha(root / "complete.json"), "time": time.time()}
    save(receipt, value)
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--wait", action="store_true")
    args = parser.parse_args()
    deadline = time.monotonic() + 136800
    while args.wait and load(args.root / "status.json")["phase"] != "complete":
        state = load(args.root / "status.json")
        exits = args.root / "all_workers_exited.json"
        if state["phase"] == "evaluation_failed" or (exits.exists() and load(exits)["status"] != "complete"):
            save(args.root / "optimization_finalizer_stopped.json", {"reason": "run_not_complete", "time": time.time()})
            raise SystemExit(0)
        if time.monotonic() > deadline:
            raise TimeoutError("Bounded CPU finalizer wait expired")
        time.sleep(15)
    print(json.dumps(finalize(args.root), ensure_ascii=False))
