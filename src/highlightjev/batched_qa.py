"""Independent, equal-length QA batches over the official immutable video cache.

The video encoder, prefix builder, trained weights, native DeltaNet kernels and
choice head are unchanged. Only independent suffixes gain a batch dimension.
No question is concatenated after another question, and no padding is introduced.
"""

import copy
from collections import defaultdict
from types import MethodType

from .contracts import grade, probabilities
from .official import tensor_digest


def length_batches(batches, size):
    if type(size) is not int or size < 1:
        raise ValueError("Positive batch size required")
    buckets = defaultdict(list)
    for index, batch in enumerate(batches):
        buckets[int(batch["input_ids"].shape[1])].append(index)
    return [indices[start:start + size] for indices in buckets.values()
            for start in range(0, len(indices), size)]


def join_independent(batches):
    import torch

    if not batches or len({b["input_ids"].shape[1] for b in batches}) != 1:
        raise ValueError("Use equal-length complete independent questions, without padding")
    if any(b["input_ids"].shape[0] != 1 or b["score_mask"].shape != (1, 7) for b in batches):
        raise ValueError("Original L1 requires one seven-option question per row")
    out = {k: torch.cat([b[k] for b in batches], dim=0) for k in batches[0] if k != "rows"}
    out["rows"] = [b["rows"][0] for b in batches]
    if len({r["video"] for r in out["rows"]}) != 1:
        raise ValueError("A suffix batch must belong to one video")
    return out


def fork_batched_cache(original, count):
    """Share read-only full-attention KV; privately repeat mutable native states."""
    import torch

    if count < 1:
        raise ValueError("Positive cache batch required")
    result = copy.copy(original)
    result.layers = []
    for layer in original.layers:
        duplicate = copy.copy(layer)
        for name, value in vars(layer).items():
            if isinstance(value, dict):
                setattr(duplicate, name, {
                    key: item.repeat_interleave(count, dim=0) if torch.is_tensor(item) else item
                    for key, item in value.items()})
        if hasattr(layer, "keys"):
            if layer.keys.shape[0] != 1 or layer.values.shape[0] != 1:
                raise ValueError("Expected a single immutable video prefix")
            duplicate.keys = layer.keys.expand(count, *layer.keys.shape[1:])
            duplicate.values = layer.values.expand(count, *layer.values.shape[1:])
        result.layers.append(duplicate)
    result._timejev_prefix_continuation = True
    return result


def install_batched_suffix(model):
    """Enable a bounded batch extension without altering the upstream checkout."""
    import torch
    from timejev.asymmetric_video_memory import AsymmetricQwenAttention, _varlen_attention
    from transformers.integrations.flash_attention import get_target_dtype
    from transformers.modeling_flash_attention_utils import fa_peft_integration_check
    from transformers.models.qwen3_5.modeling_qwen3_5 import apply_rotary_pos_emb

    class BatchedPrefixAttention(AsymmetricQwenAttention):
        def forward(self, hidden_states, position_embeddings, attention_mask=None,
                    past_key_values=None, **kwargs):
            if hidden_states.shape[0] == 1:
                return super().forward(hidden_states, position_embeddings, attention_mask,
                                       past_key_values=past_key_values, **kwargs)
            if attention_mask is not None or not getattr(past_key_values, "_timejev_prefix_continuation", False):
                raise ValueError("Batched extension only accepts unpadded cached suffixes")
            shape = hidden_states.shape[:-1]
            hidden_shape = (*shape, -1, self.head_dim)
            query, gate = torch.chunk(self.q_proj(hidden_states).view(*shape, -1, self.head_dim * 2), 2, dim=-1)
            gate = gate.reshape(*shape, -1)
            query = self.q_norm(query.view(hidden_shape)).transpose(1, 2)
            key = self.k_norm(self.k_proj(hidden_states).view(hidden_shape)).transpose(1, 2)
            value = self.v_proj(hidden_states).view(hidden_shape).transpose(1, 2)
            query, key = apply_rotary_pos_emb(query, key, *position_embeddings)
            cached = past_key_values.layers[self.layer_idx]
            key = torch.cat((cached.keys, key), dim=-2)
            value = torch.cat((cached.values, value), dim=-2)
            batch, length = shape
            q, k, v = (x.transpose(1, 2).reshape(-1, x.shape[1], x.shape[-1]).contiguous()
                       for x in (query, key, value))
            q, k, v = fa_peft_integration_check(q, k, v, get_target_dtype(q, self))
            out = _varlen_attention(q, k, v, [length] * batch, [key.shape[-2]] * batch,
                                   self.scaling, 0., causal=True)
            return self.o_proj(out.reshape(*shape, -1) * torch.sigmoid(gate)), None

    for layer in model.backbone.language_model.layers:
        if layer.block_type == "full_attention":
            layer.self_attn.__class__ = BatchedPrefixAttention
    original = model._cached_logits

    def batched_logits(self, samples, memories, score_mask):
        if len(samples) == 1:
            return original(samples, memories, score_mask)
        if not samples or any(m is not memories[0] for m in memories):
            raise ValueError("Only independent questions sharing one official cache are batched")
        lengths = [len(x.ids) - x.split for x in samples]
        if len(set(lengths)) != 1:
            raise ValueError("No padding or altered target positions allowed")
        ids = torch.stack([x.ids[x.split:] for x in samples])
        positions = torch.cat([x.positions[:, :, x.split:] for x in samples], dim=1)
        hidden = self.backbone.get_input_embeddings()(ids)
        cache = fork_batched_cache(memories[0].native_cache, len(samples))
        text = self.backbone.language_model
        text_positions = positions[0] if positions.shape[0] == 4 else None
        if positions.shape[0] == 4:
            positions = positions[1:]
        with torch.autocast("cuda", dtype=torch.bfloat16):
            rotary = text.rotary_emb(hidden, positions)
            for layer in text.layers:
                hidden = layer(hidden, position_embeddings=rotary, attention_mask=None,
                               position_ids=text_positions, past_key_values=cache, use_cache=True)
            hidden = text.norm(hidden)
        candidates = [hidden[i, x.pairs - x.split] for i, x in enumerate(samples)]
        queries = [hidden[i, x.query - x.split] for i, x in enumerate(samples)]
        return self._score_hidden(samples, candidates, queries, score_mask)

    model._cached_logits = MethodType(batched_logits, model)


class PreparedQA:
    """Compile once, validate every original input hash, reuse the CPU tensors."""
    def __init__(self, backend, items, contracts):
        self.backend = backend
        self.questions = [i["question"] for i in items]
        self.batches, self.audits = [], []
        for question, contract in zip(self.questions, contracts, strict=True):
            batch, audit = backend.cpu_batch(question)
            if (question["id"] != contract["id"] or audit["input_tokens"] != contract["tokens"]
                    or tensor_digest(batch["input_ids"]) != contract["input_ids_sha256"]):
                raise ValueError("Original independent QA input contract changed")
            self.batches.append(batch)
            self.audits.append(audit)

    def predict(self, indices):
        torch, backend = self.backend.torch, self.backend
        if backend.features._version != backend.feature_version:
            raise ValueError("Visual features changed")
        combined = join_independent([self.batches[i] for i in indices])
        batch = {k: v.to(backend.device) if torch.is_tensor(v) else v for k, v in combined.items()}
        # The official resolver checks every sample and immutable cache. Only an
        # initial cache miss needs the real video feature tensor.
        active = backend.model._active_video_cache
        features = None if active is not None and active["entries"] else backend.features.repeat(len(indices), 1)
        with torch.no_grad():
            output = backend.model(**batch, visual_features=features,
                                   feature_cache_ids=[backend.feature_id] * len(indices))
        return [probabilities(p, 7) for p in output["probabilities"].float().cpu().tolist()]


def compare_outputs(reference, candidate, max_abs=1e-3, max_score=0.005):
    if len(reference) != len(candidate) or not reference:
        raise ValueError("Complete paired probabilities required")
    errors, score_errors, unknown_flips, choice_flips = [], [], [], []
    for index, (a, b) in enumerate(zip(reference, candidate, strict=True)):
        ga, gb = grade(a), grade(b)
        errors.append(max(abs(x - y) for x, y in zip(a, b, strict=True)))
        if ga["unknown"] != gb["unknown"]:
            unknown_flips.append(index)
        if max(range(7), key=a.__getitem__) != max(range(7), key=b.__getitem__):
            choice_flips.append(index)
        if ga["score"] is not None and gb["score"] is not None:
            score_errors.append(abs(ga["score"] - gb["score"]))
    return {"passed": max(errors) <= max_abs and max(score_errors, default=0) <= max_score
            and not unknown_flips and not choice_flips,
            "max_abs_probability_error": max(errors), "max_score_error": max(score_errors, default=0),
            "unknown_flips": unknown_flips, "choice_flips": choice_flips, "pairs": len(reference),
            "probability_tolerance": max_abs, "score_tolerance": max_score,
            "bitwise_equal": max(errors) == 0, "all_dataset_equivalence_claimed": False}
