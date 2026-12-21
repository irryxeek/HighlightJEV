"""Paired JEV evidence probes. Original frame identifiers survive physical removal."""

import argparse
import math
import time
from itertools import permutations

from PIL import Image

from highlightjev.campaign import atomic, read
from highlightjev.contracts import digest
from highlightjev.joint_edit.e1 import games
from highlightjev.joint_edit.inference import CAP, CONTEXT, LocalValen, PreparedProcessor
from highlightjev.joint_edit.protocol import OFFSETS

from .base import MANIFEST, RUN, cached, payment_free_gpu

ACTION = {
    "visible": "The cut directly shows the decisive move or attempt in progress, live or on a replay of this play.",
    "reaction": "Only its aftermath, a reaction, or a score is visible. The action itself is missing.",
    "other": "The images show a setup, a different play, or unrelated content without this action.",
    "unknown": "The sampled images are insufficient to tell.",
}
RESULT = {
    "visible": "The immediate result is observable from play, an official signal, or a clear score change for this play.",
    "reaction": "The result can only be guessed from celebration or another reaction.",
    "other": "This cut ends before the result or shows something else.",
    "unknown": "The sampled images are insufficient to tell.",
}
WORDS = (
    "Can a new viewer actually see the decisive action of the target play and its direct result in this cut? "
    "A replay of the same play counts. Celebration alone cannot replace the action. "
    "Do not count evidence from outside this cut."
)


def make_request(row, kind, cut=None, restrict=False):
    template = row["request"]
    if restrict and not cut:
        raise ValueError("Need a designated cut")
    if kind not in ("original", "wording", "split"):
        raise ValueError(kind)
    ids = list(range(len(row["frames"])))
    if restrict:
        left, right = OFFSETS[cut]
        t = row["meta"]["t"]
        ids = [i for i, f in enumerate(row["frames"]) if t + left <= f["pts"] < t + right]
        if not ids or len(ids) != (right - left) * row["meta"]["fps"]:
            raise ValueError("Missing evidence")
    content = template["state"]["messages"][0]["content"]
    if len(content) != 1 + 2 * len(row["frames"]):
        raise ValueError("Unexpected frame labels")
    visible = [content[0]]
    for i in ids:
        label, image = content[2 * i + 1 : 2 * i + 3]
        if image["image_url"]["url"] != row["frames"][i]["path"] or not label["text"].startswith(
            f"Frame {i + 1} at "
        ):
            raise ValueError("Media mismatch")
        visible.extend([label, image])
    questions = {}
    for name, q in template["questions"].items():
        if cut and name != cut:
            continue
        if name == "value" or kind == "original":
            questions[name] = q
            continue
        prefix = q["instructions"].split("inclusive. ")[0] + "inclusive. "
        if kind == "wording":
            questions[name] = dict(q, instructions=prefix + WORDS)
        else:
            for axis, criteria, ask in (
                (
                    "action",
                    ACTION,
                    "Is the decisive action of the target play itself visible in these frames?",
                ),
                (
                    "result",
                    RESULT,
                    "Is the immediate result of that same target play visible in these frames?",
                ),
            ):
                questions[name + "_" + axis] = dict(
                    type="choice",
                    criteria=criteria,
                    instructions=prefix + ask + " Do not use evidence from outside this cut.",
                )
    if not questions:
        raise ValueError("No questions")
    return {"state": {"messages": [{"role": "user", "content": visible}]}, "questions": questions}, [
        row["frames"][i] for i in ids
    ]


def processor(engine, req, frames):
    native = [
        dict(
            role="user",
            content=[
                dict(type="image", path=i["image_url"]["url"]) if i["type"] == "image_url" else i
                for i in req["state"]["messages"][0]["content"]
            ],
        )
    ]
    p = engine.processor
    text = p.apply_chat_template(native, tokenize=False, add_generation_prompt=False)
    images = []
    for f in frames:
        with Image.open(f["path"]) as im:
            images.append(im.convert("RGB"))
    batch = p(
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
    if len(frames) != len(base["image_grid_thw"]) or int(base["image_grid_thw"].prod(-1).sum()) // 4 != int(
        (base["input_ids"] == p.image_token_id).sum()
    ):
        raise ValueError("Bad visual prefix")
    return engine.compiler(
        PreparedProcessor(p.tokenizer, base, native),
        max_length=CONTEXT,
        execution="shared_state",
        verified_media_hashes={f["path"]: f["sha256"] for f in frames},
    )


def compile_states(compiler, req, mode):
    q = req["questions"]
    batches = [q] if mode == "shared" else [{k: v} for k, v in q.items()]
    states = [compiler.compile({"request": dict(req, questions=b)}) for b in batches]
    if any(st.logical_tokens > CONTEXT for st in states) or [
        a.qid for s in states for a in s.questions
    ] != list(q):
        raise ValueError("Malformed state")
    return states


def predict(engine, req, compiler, mode="shared"):
    import torch

    start = time.perf_counter()
    states = compile_states(compiler, req, mode)
    torch.cuda.synchronize()
    torch.cuda.reset_peak_memory_stats()
    begin = time.perf_counter()
    with torch.inference_mode():
        if mode == "batch":
            predictions = engine.model.forward_state_batch(states)
        else:
            predictions = [engine.model.forward_state(state) for state in states]
    torch.cuda.synchronize()
    end = time.perf_counter()
    answers = {}
    for state, logits in zip(states, predictions, strict=True):
        for q, z in zip(state.questions, logits, strict=True):
            answers[q.qid] = engine.answer(q, z, 1.0)
    return dict(
        answers=answers,
        compile_s=begin - start,
        forward_s=end - begin,
        compute_tokens=sum(st.compute_tokens for st in states),
        peak_mib=torch.cuda.max_memory_allocated() / 2**20,
        readout_s=time.perf_counter() - end,
    )


def check_answers(req, answers):
    if list(answers) != list(req["questions"]):
        raise ValueError("Question order mismatch")
    for name, a in answers.items():
        p = a["probabilities"]
        if (
            set(p) != set(req["questions"][name]["criteria"])
            or a["choice"] != max(p, key=p.get)
            or not math.isclose(sum(p.values()), 1.0)
            or not all(0 <= v <= 1 for v in p.values())
        ):
            raise ValueError("Invalid answer")


def directory(g, e):
    return RUN / "probes" / g["vid"] / e["id"]


def signature(req, frames):
    return digest(
        [
            req["state"],
            [(k, list(q["criteria"].items()), q["instructions"]) for k, q in req["questions"].items()],
            [f["sha256"] for f in frames],
        ]
    )


def record(g, e):
    ref = RUN / cached(g, e)
    if not ref.exists():
        raise FileNotFoundError(ref)
    return LocalValen("cuda").decide(g, e, RUN)


def event_probe(engine, g, e, idx, timing):
    row = record(g, e)
    dest = directory(g, e)
    dest.mkdir(parents=True, exist_ok=True)
    compilers = {}

    def compute(key, req, frames, mode):
        path = dest / (key + ".json")
        sig = digest([row["signature"], signature(req, frames), mode])
        if not path.exists():
            before = time.perf_counter()
            media = tuple(f["sha256"] for f in frames)
            if media not in compilers:
                compilers[media] = processor(engine, req, frames)
            prep = time.perf_counter() - before
            item = predict(engine, req, compilers[media], mode)
            check_answers(req, item["answers"])
            atomic(
                path,
                dict(
                    signature=sig,
                    source=row["signature"],
                    mode=mode,
                    prepare_s=prep,
                    order=list(req["questions"]),
                    frames=len(frames),
                    **item,
                ),
            )
        data = read(path)
        if data["signature"] != sig:
            raise ValueError(f"Stale output {path}")
        check_answers(req, data["answers"])
        return data

    original, frames = make_request(row, "original")
    if original != row["request"]:
        raise ValueError("Changed original request")
    if timing:
        modes = list(permutations(("shared", "batch", "serial")))[idx % 6]
        if idx == 0:
            for mode in modes:
                compute("warm_" + mode, original, frames, mode)
        for mode in modes:
            compute("time_" + mode, original, frames, mode)
    for kind in ("wording", "split"):
        req, frames = make_request(row, kind)
        compute(kind, req, frames, "shared")
    for k in row["order"][1:]:
        for kind in ("original", "split"):
            if not (timing and kind == "original"):
                req, frames = make_request(row, kind, k)
                compute(kind + "_" + k + "_all", req, frames, "shared")
            # The widest allowed cut has exactly the same images and question as its 'all' control.
            req, frames = make_request(row, kind, k, True)
            if len(frames) != len(row["frames"]):
                compute(kind + "_" + k + "_cut", req, frames, "shared")
    print(idx, g["vid"], e["id"], len(list(dest.glob("*.json"))), flush=True)


def run():
    p = argparse.ArgumentParser()
    p.add_argument("split", choices=["debug", "eval"])
    p.add_argument("--limit", type=int, default=None)
    args = p.parse_args()
    engine = payment_free_gpu()
    items = [(g, e) for g in games(MANIFEST, args.split) for e in g["events"]]
    for i, (g, e) in enumerate(items[: args.limit]):
        event_probe(engine, g, e, i, args.split == "debug")


if __name__ == "__main__":
    run()
