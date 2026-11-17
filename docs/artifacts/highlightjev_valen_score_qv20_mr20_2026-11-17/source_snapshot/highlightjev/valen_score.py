"""Valen native score adapter: frozen five-value rubrics, no generated text."""

import importlib
import math
import sys
import types
from pathlib import Path

from .contracts import DIMENSIONS, Interval, ScoredInterval, dense_export, probabilities, windows
from .prompts import ANCHORS, score_question

MODEL_REVISION = "9b0cacc976d7fb72f252ee1adb1564f5f15e462c"
CONTEXT = 16384
VISUAL_TOKENS = 8192


def native_module(model_path, module):
    """Import the inspected, pinned local release without downloading executable code."""
    name = "highlightjev_valen_release"
    path = str(Path(model_path).resolve())
    if name not in sys.modules:
        package = types.ModuleType(name)
        package.__path__ = [path]
        sys.modules[name] = package
    elif sys.modules[name].__path__ != [path]:
        raise ValueError("Conflicting local Valen release")
    return importlib.import_module(name + "." + module)


def load_processor(model_path):
    from transformers import Qwen3VLProcessor

    config_cls = native_module(model_path, 'configuration_valen').ValenQwenConfig
    config = config_cls.from_pretrained(model_path, local_files_only=True)
    return Qwen3VLProcessor.from_pretrained(model_path, config=config, local_files_only=True,
                                          trust_remote_code=False)


def questions(row, intervals):
    result = {}
    for interval in intervals:
        for dim in DIMENSIONS:
            original = score_question(interval, dim, query=row['query'] if row['dataset'] == 'qv' else None)
            instruction = original['query'].replace(
                "If relevance cannot be judged from the visual context, select U. ",
                "Assess only the available sampled visual evidence. ")
            result[f"{interval.id}:{dim}"] = {
                "type": "score", "instructions": instruction,
                "criteria": [f"{i}: {text}" for i, text in enumerate(ANCHORS[dim])],
            }
    return result


class PreparedProcessor:
    """Reuse native preprocessing tensors only; all trained inference stays upstream."""

    def __init__(self, tokenizer, base, expected_messages):
        self.tokenizer = tokenizer
        self.base = base
        self.expected_messages = expected_messages

    def apply_chat_template(self, messages, **kwargs):
        if messages != self.expected_messages or not kwargs.get('tokenize'):
            raise ValueError("Prepared media does not match the requested state")
        return dict(self.base)


def state_messages(row, native=False):
    media = ({"type": "video", "path": str(Path(row['video_path']).resolve())} if native else
             {"type": "video_url", "video_url": {"url": row['video_path']}})
    return [{"role": "user", "content": [media, {"type": "text", "text":
        f"This is the full video, duration {row['duration']:.3f} seconds. "
        "Timestamps refer to this video's time axis."}]}]


def compiler_for(model_path, tokenizer, base, row):
    cls = native_module(model_path, 'compiler').Compiler
    return cls(PreparedProcessor(tokenizer, base, state_messages(row, native=True)),
               max_length=CONTEXT, execution='shared_state',
               verified_media_hashes={str(Path(row['video_path']).resolve()): row['media_sha256']})


def compile_questions(compiler, row, interval_list):
    request = {"state": {"messages": state_messages(row)}, "questions": questions(row, interval_list)}
    state = compiler.compile({"request": request})
    if state.inputs is None or len(state.questions) != 5 * len(interval_list):
        raise ValueError("Incomplete shared-state compilation")
    if any(q.kind != 'score' or q.keys != [str(i) for i in range(6)] for q in state.questions):
        raise ValueError("Expected six ordered grades with native score readouts")
    return request, state


def groups(row, compiler, max_windows=3):
    """Deterministic length-only packing; never split a window's five questions."""
    pending = windows(row['duration'], 3.0)
    result = []
    while pending:
        count = min(max_windows, len(pending))
        while count:
            try:
                request, state = compile_questions(compiler, row, pending[:count])
                break
            except ValueError as exc:
                if 'tokens exceed max_length=' not in str(exc):
                    raise
                count -= 1
        if not count:
            raise ValueError("One complete five-dimension window exceeds native context")
        result.append((pending[:count], request, state))
        pending = pending[count:]
    return result


def checked_answers(response, expected):
    if set(response) != set(expected):
        raise ValueError("Missing, duplicate, or additional score answers")
    values = {}
    for key, question in expected.items():
        item = response[key]
        if item['type'] != 'score' or set(item['probabilities']) != set(map(str, range(6))):
            raise ValueError("Wrong native score output type or grade keys")
        p = probabilities([item['probabilities'][str(i)] for i in range(6)], 6)
        mean = sum(i * value for i, value in enumerate(p))
        if not math.isfinite(item['score']) or abs(item['score'] - mean) > 1e-9:
            raise ValueError("Native score is not the zero-based grade expectation")
        if item.get('legend') != {str(i): v for i, v in enumerate(question['criteria'])}:
            raise ValueError("Native score criteria/order changed")
        values[key] = {"score": mean, "probabilities": list(p), "unknown": None,
                       "unknown_available": False, "confidence": item['confidence']}
    return values


def export(row, answers):
    expected = questions(row, windows(row['duration'], 3.0))
    if set(answers) != set(expected):
        raise ValueError("Incomplete full-video score coverage")
    items = [ScoredInterval(interval, {d: answers[f'{interval.id}:{d}'] for d in DIMENSIONS})
             for interval in windows(row['duration'], 3.0)]
    dense = {'Valen_score_max': dense_export(items, row['duration'], row['grid_seconds'])}
    for name in ['Valen_score_mean', *DIMENSIONS]:
        alternative = []
        for item in items:
            score = (sum(item.dimensions[d]['score'] for d in DIMENSIONS) / 5
                     if name == 'Valen_score_mean' else item.dimensions[name]['score'])
            alternative.append(ScoredInterval(item.interval, {'aggregate': {'score': score}}))
        dense[name] = dense_export(alternative, row['duration'], row['grid_seconds'])
    return [item.as_dict() for item in items], dense


def interval_list(stored):
    return [Interval(**entry) for entry in stored]
