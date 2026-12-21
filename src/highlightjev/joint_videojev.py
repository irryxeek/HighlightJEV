"""Ask VideoJev about playable cuts and their temporal evidence in one native video call."""

from math import fsum, isfinite, prod
from pathlib import Path
from time import perf_counter

from .contracts import digest, file_digest
from .joint_edit.inference import CAP, request
from .joint_edit.protocol import cuts, validate

LOCALIZE = {
    "setup": "The onset or setup of the decisive action in the target play.",
    "result": "The immediate visible result of the decisive action in the target play.",
    "action": "The decisive action of the target play.",
}


def questions(game, event, frames, fps=1, order="normal"):
    """Preserve all native choice options. Give local coordinates for the video timestamp tokens."""
    if fps not in (1, 3) or order not in ("normal", "swap", "choice"):
        raise ValueError("Unsupported frame rate or question order")
    t = event["core_start"]
    spans = cuts(t, game["duration"])
    if not spans:
        raise ValueError("No admissible clip")
    left = min(a for a, _ in spans.values())
    right = max(b for _, b in spans.values())
    if len(frames) != (right - left) * fps or any(
        not left + i / fps <= f["pts"] < left + (i + 1) / fps for i, f in enumerate(frames)
    ):
        raise ValueError("Missing frame or timestamp outside its original bin")
    spec = request(game, event, frames)["questions"]
    prefix = (
        f"Sport: {game['sport'].replace('_', ' ')}. In this video the target play is around "
        f"seconds {t-left} to {t-left+2}. "
    )
    tasks = []
    options = {}
    for name, question in spec.items():
        text = question["instructions"]
        if name in spans:
            a, b = spans[name]
            text = f"Clip from {a-left} to {b-left} seconds. " + text
        options[name] = list(question["criteria"])
        tasks.append(dict(id=name, task="choice", query=prefix + text, options=list(question["criteria"].values())))
    if order != "choice":
        names = list(LOCALIZE)
        if order == "swap":
            names[:2] = names[1::-1]
        tasks.extend(dict(id=k, task="grounding", query=prefix + LOCALIZE[k]) for k in names)
    return dict(left=left, right=right, fps=fps, spans={k: list(x) for k, x in spans.items()},
                tasks=tasks, options=options)


def decisions(spec, probabilities):
    """Grounding is independent sigmoid evidence. Do not normalize it as a choice."""
    n = (spec["right"] - spec["left"]) * spec["fps"] // 2
    if [r["id"] for r in spec["tasks"]] != list(probabilities):
        raise ValueError("Wrong output order")
    answers, traces = {}, {}
    for name, values in probabilities.items():
        if any(not isfinite(v) or not 0 <= v <= 1 for v in values):
            raise ValueError("Invalid probability")
        if name in spec["options"]:
            p = dict(zip(spec["options"][name], values, strict=True))
            answers[name] = dict(type="choice", choice=max(p, key=p.get), probabilities=p)
        elif name in LOCALIZE and len(values) == n:
            traces[name] = values
        else:
            raise ValueError("Missing or extra temporal scores")
    validate(answers, spec["spans"])
    return answers, traces


def coverage(spec, traces):
    """Fraction of each temporal response contained by each candidate cut."""
    fps = spec["fps"]
    length = (spec["right"] - spec["left"]) * fps
    if set(traces) != set(LOCALIZE) or any(
        len(v) * 2 != length or not all(0 <= p <= 1 for p in v) for v in traces.values()
    ):
        raise ValueError("Bad temporal evidence")
    out = {}
    for name, (a, b) in spec["spans"].items():
        i, j = (a - spec["left"]) * fps, (b - spec["left"]) * fps
        if not 0 <= i < j <= length or i % 2 or j % 2:
            raise ValueError("Cut does not contain complete video pairs")
        row = {}
        for k, x in traces.items():
            mass = fsum(x)
            row[k] = fsum(x[i // 2 : j // 2]) / mass if mass > 0 else 0.0
        row["joint"] = min(row["setup"], row["result"])
        out[name] = row
    return out


class CenteredVideo:
    """Map the native zero-based frame clock to the centers of our original sampling bins."""

    def __init__(self, processor, length, fps):
        self.processor = processor
        self.length = length
        self.fps = fps

    def __call__(self, *args, **kwargs):
        return self.processor(*args, **kwargs)

    def __getattr__(self, key):
        return getattr(self.processor, key)

    def offsets(self, indices, fps, merge=2):
        if list(indices) != list(range(self.length)) or fps != self.fps or merge != 2:
            raise ValueError("Unexpected temporal sampling")
        return list(range(1, self.length * 2, 2))

    def replace_video_token(self, video_inputs, video_idx):
        from transformers.video_utils import VideoMetadata

        m = video_inputs["video_metadata"][video_idx]
        offsets = self.offsets(m.frames_indices, m.fps)
        shifted = VideoMetadata(total_num_frames=2 * self.length, fps=2 * self.fps, frames_indices=offsets)
        return self.processor.replace_video_token({**video_inputs, "video_metadata": [shifted]}, video_idx)

    def _calculate_timestamps(self, indices, video_fps, merge_size):
        offsets = self.offsets(indices, video_fps, merge_size)
        return self.processor._calculate_timestamps(offsets, 2 * video_fps, merge_size)


class NativeVideoJev:
    """Offline model. The matching local VideoJev repository must be on PYTHONPATH."""

    def __init__(self, checkpoint, device="cuda"):
        import torch
        from transformers import Qwen3VLProcessor
        from videojev_hf import modeling_videojev as native
        from videojev_hf.configuration_videojev import VideoJevConfig

        self.device = device
        if device not in ("cpu", "cuda") or (device == "cuda" and torch.cuda.device_count() != 1):
            raise ValueError("Select CPU or expose a single local GPU")
        checkpoint = Path(checkpoint).resolve(strict=True)
        implementation = Path(native.__file__).parent
        for f in checkpoint.glob("*.py"):
            if file_digest(implementation / f.name) != file_digest(f):
                raise ValueError("Mismatched VideoJev implementation")
        cfg = VideoJevConfig.from_pretrained(checkpoint, local_files_only=True)
        self.processor = Qwen3VLProcessor.from_pretrained(checkpoint, config=cfg, local_files_only=True)
        self.model, info = native.VideoJevForVideoUnderstanding.from_pretrained(
            checkpoint, dtype=torch.bfloat16 if device == "cuda" else torch.float32,
            attn_implementation="sdpa", local_files_only=True, output_loading_info=True,
        )
        if any(info.get(k) for k in ("missing_keys", "unexpected_keys", "mismatched_keys", "error_msgs")):
            raise ValueError("Checkpoint not loaded exactly")
        self.model.prepare_for_inference().to(device)
        if device == "cpu":
            self.model.float()

    def predict(self, spec, frames):
        import numpy as np
        import torch
        from PIL import Image
        from transformers.video_utils import VideoMetadata
        from videojev_hf.processing_videojev import prepare_query_groups
        from videojev_hf.videojev_temporal import pair_timeline

        start = perf_counter()
        n, fps = len(frames), spec["fps"]
        rgb = []
        for f in frames:
            if file_digest(f["path"]) != f["sha256"]:
                raise ValueError("Source frame changed")
            with Image.open(f["path"]) as im:
                rgb.append(np.asarray(im.convert("RGB")))
        vp = self.processor.video_processor
        m = VideoMetadata(total_num_frames=n, fps=float(fps), frames_indices=list(range(n)))
        pixels = vp(videos=[np.stack(rgb)], video_metadata=[m], do_sample_frames=False,
                    size=dict(shortest_edge=vp.size["shortest_edge"], longest_edge=n * CAP * 1024),
                    return_tensors="pt")
        grid = pixels["video_grid_thw"][0].tolist()
        if grid[0] * 2 != n:
            raise ValueError("Unexpected frame resampling")
        times, bounds = pair_timeline((np.arange(n) + 0.5) / fps, n / fps)
        record = dict(frames=n, fps=float(fps), grid_thw=grid, tokens=prod(grid) // 4,
                      score_times=times.tolist(), score_bounds=bounds.tolist(), sampled_duration=n / fps)
        groups = list(prepare_query_groups(CenteredVideo(self.processor, n, fps), record, spec["tasks"], 8192))
        if len(groups) != 1 or groups[0][1] != spec["tasks"]:
            raise ValueError("Must answer all questions in one pass")
        batch, tasks = groups[0]
        if self.device == "cuda":
            torch.cuda.synchronize()
        before = perf_counter()
        with torch.inference_mode():
            out = self.model(**batch, pixel_values_videos=pixels["pixel_values_videos"])
        if self.device == "cuda":
            torch.cuda.synchronize()
        end = perf_counter()
        if not torch.equal(batch["score_mask"], out.score_mask.cpu()):
            raise ValueError("Incomplete decision evidence")
        values = out.probabilities.float().cpu()
        scores = {task["id"]: values[i, mask].tolist() for i, (task, mask) in enumerate(
            zip(tasks, batch["score_mask"], strict=True))}
        answers, traces = decisions(spec, scores)
        cost = dict(preprocess_s=before - start, forward_s=end - before, grid=grid, tokens=record["tokens"],
                    total_tokens=batch["input_ids"].shape[1], n_questions=len(tasks), device=self.device,
                    forward_calls=1, input_sha256=digest([spec, [f["sha256"] for f in frames]]))
        return dict(answers=answers, traces=traces, clock=record, cost=cost)
