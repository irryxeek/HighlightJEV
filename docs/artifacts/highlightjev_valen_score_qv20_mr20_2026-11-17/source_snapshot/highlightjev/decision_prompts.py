"""Render the reviewed L1 Decision prompt templates without generated reasoning."""

import json

from .contracts import DIMENSIONS


def questions(row, windows, templates):
    if templates["dimension_order"] != list(DIMENSIONS) or row["dataset"] not in {"qv", "mrhisum"}:
        raise ValueError("Unexpected dimension order or dataset")
    query = row["query"]
    if not isinstance(query, str) or not query.strip() or "<|" in query:
        raise ValueError("Invalid original request")
    items = []
    for window in windows:
        if window["case_key"] != row["key"]:
            raise ValueError("Cross-video target window")
        binding = templates["binding_template"].format(
            video_id=row["vid"], start_seconds=window["start_seconds"], end_seconds=window["end_seconds"],
            user_query_json=json.dumps(query, ensure_ascii=False), provided_modalities="sampled visual frames only")
        for family in templates["families"]:
            if row["dataset"] not in family["datasets"]:
                continue
            dimensions = DIMENSIONS if family["repeat"] == "each_dimension" else (None,)
            for dimension in dimensions:
                parts = [templates["common"], binding]
                if "value_rule" in family["context"]:
                    parts.append(templates["value_rule"])
                    if row["dataset"] == "qv":
                        parts.append(templates["query_condition_for_value_questions"])
                if dimension is not None:
                    definition = templates["dimensions"][dimension]
                    parts.append(f"Dimension: {definition['label']}. Definition: {definition['definition']}")
                    if "grade_anchors" in family["context"]:
                        parts.append("Grade rubric: " + " ".join(
                            f"{i}: {text}" for i, text in enumerate(definition["anchors_0_to_4"])))
                    question = family["question"].format(dimension_label=definition["label"])
                else:
                    question = family["question"]
                if "all_dimension_definitions" in family["context"]:
                    parts.extend(f"{d['label']}: {d['definition']}" for d in templates["dimensions"].values())
                parts.append(question)
                options = family["options_by_dimension"][dimension] if family["business_type"] == "score" else family["options"]
                qid = f"decision4:{window['window_id']}:{family['id']}" + (f":{dimension}" if dimension else "")
                items.append({"window_id": window["window_id"], "family": family["id"],
                              "dimension": dimension, "business_type": family["business_type"],
                              "question": {"id": qid, "task": "choice", "query": " ".join(parts),
                                           "options": list(options)}})
    return items
