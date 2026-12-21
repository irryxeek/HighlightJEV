"""Local Valen joint questions over the union of cut versions. No generation or network."""

import os
import time
from pathlib import Path

from PIL import Image

from ..campaign import atomic, read
from ..contracts import digest, file_digest
from ..valen_flow_backend import MODEL, decoded_frames
from ..valen_score import CONTEXT, MODEL_REVISION, PreparedProcessor, load_processor, native_module
from .protocol import cuts, questions, validate

CAP = 32


def observation(game, event, directory, fps):
    variants = cuts(event["core_start"], game["duration"])
    left = min(a for a, _ in variants.values())
    right = max(b for _, b in variants.values())
    directory.mkdir(parents=True, exist_ok=True)
    n = int(right - left) * fps
    frames = decoded_frames(game["video_path"], [(left, right)], n, directory, "joint")
    if len(frames) != n or any(
        not (left + i / fps <= f["pts"] < left + (i + 1) / fps) for i, f in enumerate(frames)
    ):
        raise ValueError(f"Incomplete or shifted evidence in {game['vid']} at {left}")
    return frames


def request(game, event, frames):
    t = event["core_start"]
    variants = cuts(t, game["duration"])
    content = [
        {
            "type": "text",
            "text": (
                f"Sport: {game['sport'].replace('_', ' ')}. The target play is around seconds {t} to {t + 2}. "
                "Numbered frames are in playback order. Assess the same play in every question."
            ),
        }
    ]
    for i, frame in enumerate(frames, 1):
        content.extend(
            [
                {"type": "text", "text": f"Frame {i} at {frame['pts']:.2f}s"},
                {"type": "image_url", "image_url": {"url": frame["path"]}},
            ]
        )
    qs = questions(game["vid"], event, variants, frames)
    return {"state": {"messages": [{"role": "user", "content": content}]}, "questions": qs}


class LocalValen:
    def __init__(self, device="cpu", model_path=None):
        self.device = device
        self.path = Path(model_path or os.environ.get("HIGHLIGHTJEV_VALEN_PATH", MODEL)).resolve()
        self.model = None

    def load(self):
        import torch

        if self.device == "cuda" and torch.cuda.device_count() != 1:
            raise RuntimeError("Expose one available GPU with CUDA_VISIBLE_DEVICES")
        self.processor = load_processor(self.path)
        self.compiler = native_module(self.path, "compiler").Compiler
        self.answer = native_module(self.path, "responses").answer
        cls = native_module(self.path, "modeling_valen").ValenQwenForDecisionMaking
        cfg = native_module(self.path, "configuration_valen").ValenQwenConfig
        model, info = cls.from_pretrained(
            self.path,
            config=cfg.from_pretrained(self.path, local_files_only=True),
            local_files_only=True,
            dtype="auto",
            attn_implementation="sdpa",
            output_loading_info=True,
        )
        if any(info.values()) or any(p.dtype != torch.float32 for p in model.head.parameters()):
            raise ValueError("Invalid Valen checkpoint or decision head")
        if self.device == "cpu":
            model.float()
            model.backbone_autocast_dtype = None
        self.model = model.to(self.device).eval().requires_grad_(False)

    def predict(self, req, frames):
        import torch

        if self.model is None:
            self.load()
        started = time.perf_counter()
        native = [
            {
                "role": "user",
                "content": [
                    {"type": "image", "path": i["image_url"]["url"]} if i["type"] == "image_url" else i
                    for i in req["state"]["messages"][0]["content"]
                ],
            }
        ]
        text = self.processor.apply_chat_template(native, tokenize=False, add_generation_prompt=False)
        images = []
        for f in frames:
            with Image.open(f["path"]) as im:
                images.append(im.convert("RGB"))
        batch = self.processor(
            images=images,
            text=[text],
            images_kwargs={"size": {"shortest_edge": 4096, "longest_edge": CAP * 1024}},
            return_tensors="pt",
        )
        base = {
            k: v
            for k, v in batch.items()
            if k in ("input_ids", "attention_mask", "mm_token_type_ids", "pixel_values", "image_grid_thw")
        }
        nvision = int(base["image_grid_thw"].prod(-1).sum()) // 4
        if len(base["image_grid_thw"]) != len(frames) or nvision != int(
            (base["input_ids"] == self.processor.image_token_id).sum()
        ):
            raise ValueError("Mismatched visual tokens")
        compiler = self.compiler(
            PreparedProcessor(self.processor.tokenizer, base, native),
            max_length=CONTEXT,
            execution="shared_state",
            verified_media_hashes={f["path"]: f["sha256"] for f in frames},
        )
        state = compiler.compile({"request": req})
        if state.logical_tokens > CONTEXT or [q.qid for q in state.questions] != list(req["questions"]):
            raise ValueError("Incorrect shared state")
        if self.device == "cuda":
            torch.cuda.synchronize()
        begin = time.perf_counter()
        with torch.inference_mode():
            logits = self.model.forward_state(state)
        if self.device == "cuda":
            torch.cuda.synchronize()
        end = time.perf_counter()
        answers = {q.qid: self.answer(q, z, 1.0) for q, z in zip(state.questions, logits, strict=True)}
        return answers, {
            "forward_s": end - begin,
            "preprocess_s": begin - started,
            "visual_tokens": nvision,
            "input_tokens": int(state.inputs["input_ids"].numel()),
            "logical_tokens": state.logical_tokens,
            "device": self.device,
            "threads": torch.get_num_threads(),
            "torch": torch.__version__,
        }

    def decide(self, game, event, root, fps=1):
        if fps not in (1, 3):
            raise ValueError("The editing protocol uses only 1 or 3 fps")
        variants = cuts(event["core_start"], game["duration"])
        folder = Path(root) / "decisions" / game["vid"] / event["id"]
        target = folder / f"fps{fps}.json"
        meta = {
            "vid": game["vid"],
            "source": game["media_sha256"],
            "event": event["id"],
            "t": event["core_start"],
            "fps": fps,
            "revision": MODEL_REVISION,
            "checkpoint": str(self.path),
            "cap": CAP,
            "device": self.device,
        }
        if target.exists():
            result = read(target)
            req = request(game, event, result["frames"])
            if (
                meta != result["meta"]
                or result["request"] != req
                or any(
                    list(q["criteria"]) != list(result["request"]["questions"][qid]["criteria"])
                    for qid, q in req["questions"].items()
                )
                or result["signature"]
                != digest(
                    [
                        list(req["questions"].items()),
                        result["order"],
                        result["frames"],
                        result["answers"],
                        meta,
                    ]
                )
                or result["order"] != list(req["questions"])
                or any(file_digest(f["path"]) != f["sha256"] for f in result["frames"])
            ):
                raise ValueError(f"Stale evidence or configuration in {target}. Use a new output directory.")
            validate(result["answers"], variants)
            return result
        start = time.perf_counter()
        frames = observation(game, event, folder / "frames", fps)
        elapsed = time.perf_counter() - start
        req = request(game, event, frames)
        order = list(req["questions"])
        answers, stats = self.predict(req, frames)
        validate(answers, variants)
        result = {
            "meta": meta,
            "frames": frames,
            "request": req,
            "order": order,
            "answers": answers,
            "signature": digest([list(req["questions"].items()), order, frames, answers, meta]),
            "cost": {"decode_s": elapsed, **stats},
        }
        atomic(target, result)
        print(game["vid"], event["id"], fps, stats, flush=True)
        return result
