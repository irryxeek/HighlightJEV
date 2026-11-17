"""Read-only, standard-library checks for this design bundle; no model execution."""

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def sha(path):
    value = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def validate():
    contract = read("design_contract.json")
    prompts = read("prompt_templates.json")
    scope = read("fixed_scope.json")
    timeline = read("fixed_windows.json")
    provenance = read("source_manifest.json")
    audit = read("cpu_sampling_audit.json")
    checks = []

    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        checks.append(name)

    version = contract["version"]
    check("shared_design_version", all(x["version"] == version for x in
          [prompts, scope, timeline, provenance, audit]))
    check("design_only_no_execution_authorization", contract["status"] == "design_only"
          and contract["execution_authorized"] is False and scope["execution_authorized"] is False)
    check("current_work_limits_zero", all(v == 0 for v in contract["current_turn_limits"].values()))
    check("future_budgets_not_authorized", all(p["execution_authorized"] is False
          for p in contract["future_budget_proposals"].values()))
    dims = prompts["dimension_order"]
    check("five_dimension_identity", dims == contract["scope"]["dimensions"]
          == ["outcome", "information", "affect", "kinetic", "sensory"])
    check("five_genuine_numeric_anchors", all(len(prompts["dimensions"][d]["anchors_0_to_4"]) == 5
          for d in dims))
    counts = Counter()
    option_counts = set()
    families = prompts["families"]
    check("unique_question_families", len({f["id"] for f in families}) == len(families))
    for family in families:
        multiplicity = len(dims) if family["repeat"] == "each_dimension" else family["repeat"]
        for dataset in family["datasets"]:
            counts[dataset] += multiplicity
        options_lists = list(family["options_by_dimension"].values()) if family["business_type"] == "score" else [family["options"]]
        for options in options_lists:
            check("unique_options_" + family["id"] + "_" + str(len(checks)), len(options) == len(set(options)))
            option_counts.add(len(options))
            if family["business_type"] == "score":
                check("six_score_options_U_last_" + str(len(checks)), len(options) == 6
                      and options[-1].startswith("U:")
                      and all(s.startswith(f"{i}:") for i, s in enumerate(options[:5])))
    check("2_6_8_options", option_counts == {2, 6, 8})
    check("17_19_questions_per_window", dict(counts) == contract["scope"]["families_per_window"])
    check("eight_primary_types", len(prompts["primary_type_order"]) == 8
          and prompts["primary_type_order"] == contract["parser"]["choice"]["order"])
    check("U_index_5", contract["parser"]["score"]["unknown_index"] == 5)

    cases = scope["cases"]
    windows = timeline["windows"]
    check("unique_case_ids", len(cases) == len({c["key"] for c in cases}) == 40)
    check("unique_window_ids", len(windows) == len({w["window_id"] for w in windows}) == 3459)
    check("20_each_dataset", Counter(c["dataset"] for c in cases) == {"qv": 20, "mrhisum": 20})
    check("QV_six_source_groups", len({c["source_video"] for c in cases if c["dataset"] == "qv"}) == 6)
    window_counts = Counter()
    limited = Counter()
    empty = Counter()
    for case in cases:
        observations = read(case["input_metadata_copy"])
        check("input_metadata_hash_" + case["key"], sha(ROOT / case["input_metadata_copy"]) ==
              case["input_metadata_sha256"])
        own = [w for w in windows if w["case_key"] == case["key"]]
        check("complete_window_grid_" + case["key"], len(own) == case["window_count"]
              == math.ceil(case["duration"] / 2))
        for i, window in enumerate(own):
            expected_start = 2.0 * i
            expected_end = min(expected_start + 2, case["duration"])
            check("window_identity_" + window["window_id"], window["index"] == i
                  and window["window_id"] == f"{case['key']}:c{i:04d}"
                  and window["start_seconds"] == expected_start
                  and window["end_seconds"] == expected_end)
            expected_indices = [j for j, t in enumerate(observations["decoded_pts"])
                                if expected_start <= t < expected_end]
            check("PTS_assignment_" + window["window_id"], window["target_frame_indices"] == expected_indices
                  and window["target_decoded_pts_seconds"] == [observations["decoded_pts"][j] for j in expected_indices])
            window_counts[case["dataset"]] += 1
            empty[case["dataset"]] += not expected_indices
            limited[case["dataset"]] += len(set(window["target_decoded_pts_seconds"])) < 2
    check("window_count_QV1488_MR1971", window_counts == {"qv": 1488, "mrhisum": 1971})
    check("no_empty_windows", all(v == 0 for v in empty.values()))
    check("limited_windows_QV0_MR3", limited == {"qv": 0, "mrhisum": 3})

    for selected in scope["functional_selection"]:
        eligible = [c for c in cases if c["dataset"] == selected["dataset"]]
        chosen = min(eligible, key=lambda c: hashlib.sha256((version + ":" + c["key"]).encode()).hexdigest())
        check("no_GT_hash_selection_" + selected["dataset"], chosen["key"] == selected["case_key"])
        indices = [math.floor(chosen["window_count"] * f) for f in (0.2, 0.5, 0.8)]
        check("functional_window_selection_" + selected["dataset"], selected["window_ids"] ==
              [f"{chosen['key']}:c{i:04d}" for i in indices])
    p1 = contract["future_budget_proposals"]["P1_functional"]
    p2 = contract["future_budget_proposals"]["P2_development40"]
    check("P1_question_budget", p1["formal_unique_questions"] == 3 * (17 + 19) == 108
          and p1["max_attempts"] == 2 * 108 == 216)
    check("P2_question_budget", p2["formal_unique_questions"] == 1488 * 19 + 1971 * 17 == 61779
          and p2["max_attempts"] == 61779 + 120 == 61899)
    check("P2_dataset_budgets", p2["max_attempts_by_dataset"] == {"qv": 1488 * 19 + 60, "mrhisum": 1971 * 17 + 60})
    check("token_caps", all(p["max_logical_input_tokens"] == p["max_attempts"] * 24576
          for p in [p1, p2]))
    check("GPU_lifecycle_caps", p1["max_gpu_seconds"] == p1["max_worker_seconds"] * p1["max_worker_starts"]
          and p2["max_gpu_seconds"] == p2["max_worker_seconds"] * p2["max_worker_starts"])
    check("zero_fault_retry_budgets", p1["max_fault_retries"] == p2["max_fault_retries"] == 0)
    check("zero_free_text_generation", p1["generated_tokens"] == p2["generated_tokens"] == 0)
    for source in provenance["read_only_sources"]:
        check("source_unchanged_" + source["path"], sha(source["path"]) == source["sha256"])
    doc = ROOT.parents[2] / "highlightjev_l1_decision_qa_implementation_plan_2026-11-16.md"
    for target in re.findall(r"\]\(([^)]+)\)", doc.read_text()):
        if not target.startswith(("http://", "https://", "#")):
            check("plan_link_" + target, (doc.parent / target).exists())
    for target in re.findall(r"\]\(([^)]+)\)", (ROOT / "README.md").read_text()):
        if not target.startswith(("http://", "https://", "#")):
            check("bundle_link_" + target, (ROOT / target).exists())
    manifest = ROOT / "manifest.json"
    if manifest.exists():
        for artifact in read("manifest.json")["files"]:
            check("bundle_hash_" + artifact["path"], sha(ROOT / artifact["path"]) == artifact["sha256"])
    return {
        "version": version,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "status": "pass",
        "check_count": len(checks),
        "method": "Pure Python standard-library document, arithmetic, metadata and SHA256 checks.",
        "summary": {
            "cases": len(cases), "windows": len(windows), "question_counts_per_window": dict(counts),
            "read_only_sources_unchanged": len(provenance["read_only_sources"]),
            "input_pixel_hashes": "reference assertions only, no pixel re-decoding",
            "no_GT_access_for_selection": True,
        },
        "design_preparation_activity": {
            "new_experiment_model_calls": 0, "new_experiment_tokens": 0,
            "new_gpu_allocations": 0, "new_gpu_seconds": 0, "new_experiment_workers": 0,
            "scope": "This design task only; not an audit of unrelated server processes."
        },
        "not_validated": ["Model judgments", "tokenized context fit", "GPU memory fit", "Cached batching numerical equivalence", "performance gain"],
        "execution_authorized": False,
    }


if __name__ == "__main__":
    print(json.dumps(validate(), ensure_ascii=False, indent=2))
