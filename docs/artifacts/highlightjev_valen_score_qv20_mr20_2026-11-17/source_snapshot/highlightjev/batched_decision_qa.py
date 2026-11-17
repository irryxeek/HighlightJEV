"""2/6/8-option independent QA batches; reuse the validated cache fork mechanism."""

from collections import defaultdict

from .contracts import probabilities
from .official import tensor_digest


def decision_batches(batches, size=4):
    if type(size) is not int or size < 1:
        raise ValueError("Positive batch size required")
    buckets = defaultdict(list)
    for i, batch in enumerate(batches):
        n = batch["score_mask"].shape[1]
        if n not in (2, 6, 8):
            raise ValueError("Require a reviewed 2/6/8-option question")
        buckets[(batch["rows"][0]["video"], batch["input_ids"].shape[1], n)].append(i)
    return [ids[start:start+size] for ids in buckets.values() for start in range(0, len(ids), size)]


def join_decisions(batches):
    import torch

    if not batches:
        raise ValueError("Empty independent batch")
    n = batches[0]["score_mask"].shape[1]
    if n not in (2, 6, 8) or any(b["input_ids"].shape[0] != 1
                                  or b["score_mask"].shape != (1, n) for b in batches):
        raise ValueError("Equal supported option counts required")
    if len({b["input_ids"].shape[1] for b in batches}) != 1:
        raise ValueError("Equal complete token lengths required; no padding")
    if len({b["rows"][0]["video"] for b in batches}) != 1:
        raise ValueError("Independent suffixes must share one video")
    if any(not b["score_mask"].all() or b["decision_tasks"].tolist() != [1] for b in batches):
        raise ValueError("Every option must be a valid QA choice")
    combined = {k: torch.cat([b[k] for b in batches], dim=0) for k in batches[0] if k != "rows"}
    combined["rows"] = [b["rows"][0] for b in batches]
    return combined


class PreparedDecisions:
    def __init__(self, backend, items, contracts):
        self.backend = backend
        self.questions = [i["question"] for i in items]
        self.batches, self.audits = [], []
        for q, contract in zip(self.questions, contracts, strict=True):
            batch, audit = backend.cpu_batch(q)
            if (q["id"] != contract["id"] or audit["input_tokens"] != contract["input_tokens"]
                    or tensor_digest(batch["input_ids"]) != contract["input_ids_sha256"]
                    or tensor_digest(batch["score_mask"]) != contract["score_mask_sha256"]
                    or audit["prefix_sha256"] != contract["prefix_sha256"]
                    or batch["score_mask"].shape != (1, len(q["options"]))):
                raise ValueError("Frozen independent Decision input changed")
            self.batches.append(batch)
            self.audits.append(audit)

    def predict(self, indices):
        backend, torch = self.backend, self.backend.torch
        if backend.features._version != backend.feature_version:
            raise ValueError("Visual features mutated")
        combined = join_decisions([self.batches[i] for i in indices])
        batch = {k: v.to(backend.device) if torch.is_tensor(v) else v for k, v in combined.items()}
        active = backend.model._active_video_cache
        features = None if active is not None and active["entries"] else backend.features.repeat(len(indices), 1)
        with torch.no_grad():
            out = backend.model(**batch, visual_features=features,
                                feature_cache_ids=[backend.feature_id] * len(indices))
        torch.cuda.synchronize()
        return [list(probabilities(p, len(self.questions[i]["options"]))) for i, p in zip(
            indices, out["probabilities"].float().cpu().tolist(), strict=True)]
