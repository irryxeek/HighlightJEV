"""0--4 Decision-style QA parsing and conditional L1 control (CPU only)."""

from .contracts import DIMENSIONS, probabilities

THRESHOLD = 0.70
PRIMARY_TYPES = (*DIMENSIONS, "multiple_close", "no_clear_value", "unknown")
TEMPORAL_DIMENSIONS = {"outcome", "affect", "kinetic"}


def binary(values):
    p = probabilities(values, 2)
    state = "yes" if p[0] >= THRESHOLD else "no" if p[1] >= THRESHOLD else "unresolved"
    return {"probabilities": list(p), "state": state}


def score4(values):
    p = probabilities(values, 6)
    unknown = p[5] >= max(p[:5])
    return {"probabilities": list(p), "unknown": unknown, "p_unknown": p[5],
            "score": None if unknown else sum(i * p[i] for i in range(5)) / sum(p[:5])}


def primary_type(values):
    p = probabilities(values, 8)
    winners = [i for i, v in enumerate(p) if v == max(p)]
    value = PRIMARY_TYPES[winners[0]] if len(winners) == 1 and max(p) >= THRESHOLD else "unresolved"
    return {"probabilities": list(p), "type": value, "maximum_indices": winners}


def route_dimension(presence, dimension, distinct_target_pts):
    if dimension not in DIMENSIONS or distinct_target_pts < 0:
        raise ValueError("Invalid dimension or observed frame count")
    if distinct_target_pts == 0:
        return "unobserved"
    if distinct_target_pts < 2 and dimension in TEMPORAL_DIMENSIONS:
        return "temporal_support_limited"
    return "skipped_negative" if binary(presence)["state"] == "no" else "continue"


def interpret_dimension(presence, sufficient, scores, dimension, distinct_target_pts, conditional):
    presence = binary(presence)
    route = route_dimension(presence["probabilities"], dimension, distinct_target_pts)
    result = {"presence": presence, "route": route, "sufficiency": None, "grade": None,
              "raw_score": None, "fusion_value": None, "conflict": False,
              "score_origin": "not_queried", "status": route}
    if conditional and route != "continue":
        # Never read later shadow judgments when producing the actual conditional output.
        if route == "skipped_negative":
            result.update(fusion_value=0.0, score_origin="presence_gate")
        return result
    if sufficient is None or scores is None:
        result["status"] = "technical_failure"
        return result
    sufficient, grade = binary(sufficient), score4(scores)
    p = grade["probabilities"]
    conflict = (presence["state"] == "yes" and p[0] >= THRESHOLD
                or presence["state"] == "no" and sum(p[1:5]) >= THRESHOLD)
    support_gap = route in {"unobserved", "temporal_support_limited"}
    status = (route if support_gap else "conflict" if conflict else "unknown"
              if sufficient["state"] != "yes" or grade["unknown"] else "scored")
    return result | {"sufficiency": sufficient, "grade": grade,
                     "raw_score": grade["score"] if route != "unobserved" else None,
                     "fusion_value": grade["score"] if status == "scored" else None,
                     "conflict": conflict, "score_origin": "model_score", "status": status}


def mean_known(values):
    known = [v for v in values if v is not None]
    return sum(known) / len(known) if known else None


def interpret_window(items, answers, window, dataset, conditional=False):
    own = [i for i in items if i["window_id"] == window["window_id"]]
    index = {(i["family"], i["dimension"]): i["question"]["id"] for i in own}

    def answer(family, dimension=None):
        return answers.get(index[(family, dimension)])

    dimensions = {
        d: interpret_dimension(answer("presence", d), answer("sufficient", d), answer("score", d),
                               d, len(set(window["target_decoded_pts_seconds"])), conditional)
        for d in DIMENSIONS
    }
    eligibility = "not_applicable"
    request = None
    if dataset == "qv":
        match, sufficient = binary(answer("query_match")), binary(answer("query_sufficient"))
        eligibility = ("unresolved" if sufficient["state"] != "yes" or match["state"] == "unresolved"
                       else "eligible" if match["state"] == "yes" else "ineligible")
        request = {"match": match, "model_assessed_sufficient": sufficient}
    fusion = mean_known([d["fusion_value"] for d in dimensions.values()])
    if eligibility == "ineligible":
        fusion = 0.0
    elif eligibility == "unresolved":
        fusion = None
    result = {"window_id": window["window_id"], "bounds": [window["start_seconds"], window["end_seconds"]],
              "candidate": binary(answer("candidate")), "request": request, "eligibility": eligibility,
              "primary_type": primary_type(answer("primary_type")), "dimensions": dimensions,
              "fusion": fusion, "conditional": conditional,
              "known_dimensions": [d for d, v in dimensions.items() if v["fusion_value"] is not None]}
    if not conditional:
        raw = [d["raw_score"] for d in dimensions.values()]
        known = [v for v in raw if v is not None]
        result.update(A_score_only=mean_known(raw), QA4_max=max(known) if known else None)
    return result


def required_followups(items, answers, windows):
    """Only consult first-stage presence answers; no GT, later answers or old scores."""
    by_id = {w["window_id"]: w for w in windows}
    presence = {(i["window_id"], i["dimension"]): answers[i["question"]["id"]]
                for i in items if i["family"] == "presence"}
    selected, skipped = [], []
    for i, item in enumerate(items):
        if item["family"] not in {"sufficient", "score"}:
            continue
        w = by_id[item["window_id"]]
        route = route_dimension(presence[(item["window_id"], item["dimension"])], item["dimension"],
                                len(set(w["target_decoded_pts_seconds"])))
        (selected if route == "continue" else skipped).append(i)
    return selected, skipped


def discrete_signature(item, values):
    if item["business_type"] == "noul":
        return binary(values)["state"]
    if item["business_type"] == "score":
        return score4(values)["unknown"]
    return primary_type(values)["type"]


def compare_decision_outputs(items, reference, candidate):
    if not items or set(reference) != set(candidate) or set(reference) != {i["question"]["id"] for i in items}:
        raise ValueError("Complete paired question outputs required")
    errors, score_errors, flips = [], [], []
    for item in items:
        key = item["question"]["id"]
        n = len(item["question"]["options"])
        a, b = probabilities(reference[key], n), probabilities(candidate[key], n)
        errors.append(max(abs(x-y) for x, y in zip(a, b, strict=True)))
        if discrete_signature(item, a) != discrete_signature(item, b):
            flips.append(key)
        if item["business_type"] == "score":
            sa, sb = score4(a)["score"], score4(b)["score"]
            if sa is not None and sb is not None:
                score_errors.append(abs(sa-sb))
    return {"passed": max(errors) <= 1e-3 and max(score_errors, default=0) <= 0.005 and not flips,
            "pairs": len(items), "max_probability_error": max(errors),
            "max_score_error": max(score_errors, default=0), "decision_flips": flips,
            "max_probability_tolerance": 1e-3, "score_tolerance": 0.005}
