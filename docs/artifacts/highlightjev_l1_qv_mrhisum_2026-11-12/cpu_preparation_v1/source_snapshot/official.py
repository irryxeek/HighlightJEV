"""Released HF weights + upstream native Cached executor (no custom cache implementation)."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from .contracts import UPSTREAM_COMMIT, digest, loading_receipt, probabilities


def add_vendor(path):
    path = Path(path).resolve()
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True).strip()
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"],
                                    cwd=path, text=True).strip()
    if commit != UPSTREAM_COMMIT or dirty:
        raise ValueError("Expected the clean, pinned official VideoJev checkout")
    sys.path.insert(0, str(path))


def tensor_digest(tensor):
    value = tensor.detach().cpu().contiguous()
    return hashlib.sha256(value.view(__import__("torch").uint8).numpy().tobytes()).hexdigest()


def load_processor(model_path):
    from transformers import Qwen3VLProcessor
    from videojev_hf.configuration_videojev import VideoJevConfig

    config = json.loads((Path(model_path) / "processor_config.json").read_text())
    if config.get("processor_class") != "Qwen3VLProcessor":
        raise ValueError("Expected the official native Qwen3VLProcessor")
    # This is the exact processor declared in the release, without executing remote code.
    native_config = VideoJevConfig.from_pretrained(model_path, local_files_only=True)
    return Qwen3VLProcessor.from_pretrained(model_path, config=native_config, local_files_only=True)


def make_batch(processor, record, question, context):
    """One full question per call, retaining official prefix/options/tokenization."""
    import torch
    from videojev_hf.processing_videojev import prepare_query_groups

    groups = list(prepare_query_groups(processor, record, [question], context))
    if len(groups) != 1 or len(groups[0][1]) != 1:
        raise ValueError("Independent Cached QA requires exactly one complete question")
    batch = groups[0][0]
    batch["attention_mask"] = torch.ones_like(batch["input_ids"])
    batch["rows"] = [{"video": record["video_sha256"]}]
    return batch


def load_cached_model(model_path, processor, device):
    """Only adapt executor wiring; preserve every trained backbone/head tensor."""
    import torch
    from timejev.asymmetric_video_memory import AsymmetricQwenAttention
    from timejev.timestamp_option_memory import TimestampOptionMemoryTimeJev
    from transformers.models.qwen3_5.modeling_qwen3_5 import is_fast_path_available
    from videojev_hf.modeling_videojev import VideoJevForVideoUnderstanding

    if not is_fast_path_available:
        raise RuntimeError("Official Cached requires native FLA and causal-conv1d; no fallback is enabled")
    released, loading = VideoJevForVideoUnderstanding.from_pretrained(
        model_path, dtype=torch.bfloat16, attn_implementation="flash_attention_2",
        local_files_only=True, output_loading_info=True,
    )
    loading = loading_receipt(loading)
    if released.is_moe or released.config.backbone_config.model_type != "qwen3_5":
        raise ValueError("This adapter supports the released dense VideoJev-4B only")
    released.prepare_for_inference().to(device)
    last = released.backbone.language_model.layers[-1]
    if hasattr(last, "mlp") or hasattr(last, "post_attention_layernorm"):
        raise ValueError("Expected the official attention-only final layer")
    ids = {s: processor.tokenizer.convert_tokens_to_ids(s)
           for s in ("<|decide|>", "<|option_end|>", "<|vision_end|>", "<|video_pad|>")}
    if (ids["<|decide|>"] != released.config.decide_token_id
            or ids["<|option_end|>"] != released.config.option_end_token_id):
        raise ValueError("Trained decision token IDs and processor differ")
    trained_markers = released.backbone.get_input_embeddings().weight[
        [ids["<|decide|>"], ids["<|option_end|>"]]].detach().clone()

    # Calling the training constructor would reset trained decision token embeddings
    # and require a base-model download. Attach the already strictly loaded modules.
    class ReleasedCachedExecutor(TimestampOptionMemoryTimeJev):
        def __init__(self):
            torch.nn.Module.__init__(self)
            self.backbone = released.backbone
            self.head = released.head
            self.freeze_visual = True
            self.attention_mode = "causal"
            self.query_placement = "last"
            self.readout_mode = "last_attention"
            self.soft_iou_weight = 0.0
            self.grounding_candidates = "timestamp_options"
            self.option_end_id = ids["<|option_end|>"]
            self.decide_id = ids["<|decide|>"]
            self.vision_end_id = ids["<|vision_end|>"]
            self.video_token_id = ids["<|video_pad|>"]
            self.feature_cache_id = None
            self.feature_cache_ids = set()
            self._packed_kernels_available = bool(is_fast_path_available and
                self.backbone.config.text_config._attn_implementation == "flash_attention_2")
            if not self._packed_kernels_available:
                raise RuntimeError("Native Cached kernel prerequisites are not satisfied")
            self._active_video_cache = None
            self._video_cache_generation = 0
            self.last_video_cache_stats = {}
            self.backbone.language_model._timejev_attention_mode = "causal"
            for layer in self.backbone.language_model.layers:
                if layer.block_type == "full_attention":
                    layer.self_attn.__class__ = AsymmetricQwenAttention
                    layer.self_attn._timejev_fully_causal = True
            self.eval().requires_grad_(False)

    executor = ReleasedCachedExecutor()
    if not torch.equal(trained_markers, executor.backbone.get_input_embeddings().weight[
            [ids["<|decide|>"], ids["<|option_end|>"]]]):
        raise ValueError("Adapter changed trained decision token embeddings")
    audit = {"strict_load": True, "decision_tokens_preserved": True,
             "executor": "timejev.timestamp_option_memory.TimestampOptionMemoryTimeJev",
             "additional_parameters": 0, "loading_info": loading,
             "cache_implementation": "official per-layer KV + conv/recurrent state fork"}
    return released, executor, audit


class OfficialCachedBackend:
    def __init__(self, model_path, processor, record, pixels, context, device="cuda:0"):
        import torch

        self.torch = torch
        self.processor, self.record, self.context, self.device = processor, record, context, device
        self.released, self.model, self.load_audit = load_cached_model(model_path, processor, device)
        self.set_video(record, pixels)

    def set_video(self, record, pixels):
        """Reuse frozen weights across videos, never their prefix or visual features."""
        torch = self.torch
        device = self.device
        if self.model._active_video_cache is not None:
            raise RuntimeError("Exit the old video's cache context before changing video")
        self.record = record
        self.features = None
        with torch.no_grad():
            grid = torch.tensor([record["grid_thw"]], device=device)
            # Official encode_video uses inference_mode. Clone outside that scope
            # so native cache mutation checks can read a normal tensor version counter.
            self.features = self.released.encode_video(pixels.to(device), grid).clone()
        if (self.features.shape != (record["tokens"], self.model.backbone.config.text_config.hidden_size)
                or not torch.isfinite(self.features).all()):
            raise ValueError("Native visual features have an invalid shape or values")
        self.feature_sha256 = tensor_digest(self.features)
        self.feature_version = self.features._version
        self.feature_id = digest({"pixels": record["pixels_sha256"], "model": record["model_manifest_sha256"],
                                  "features": self.feature_sha256, "grid": record["grid_thw"]})
        # Features were computed in-process by the exact frozen loaded encoder.
        self.model.feature_cache_id = self.feature_id
        self.model.feature_cache_ids = {self.feature_id}
        self.prefix_sha256 = None

    def cpu_batch(self, question):
        batch = make_batch(self.processor, self.record, question, self.context)
        ids = batch["input_ids"][0]
        ends = ((ids == self.model.vision_end_id)
                & (self.torch.roll(ids, 1) == self.model.video_token_id)).nonzero().flatten()
        split = int(ends[-1]) + 1
        prefix_hash = tensor_digest(ids[:split])
        if self.prefix_sha256 is not None and prefix_hash != self.prefix_sha256:
            raise ValueError("Question modified the frozen video prefix")
        self.prefix_sha256 = prefix_hash
        return batch, {"input_tokens": int(ids.numel()), "prefix_tokens": split,
                       "suffix_tokens": int(ids.numel()) - split, "prefix_sha256": prefix_hash}

    def predict(self, question):
        batch, info = self.cpu_batch(question)
        if self.features._version != self.feature_version:
            raise ValueError("Frozen visual features changed")
        batch = {k: v.to(self.device) if isinstance(v, self.torch.Tensor) else v for k, v in batch.items()}
        with self.torch.no_grad():
            output = self.model(**batch, visual_features=self.features, feature_cache_ids=[self.feature_id])
        self.torch.cuda.synchronize()
        return probabilities(output["probabilities"][0].float().cpu().tolist(), len(question["options"])), info
