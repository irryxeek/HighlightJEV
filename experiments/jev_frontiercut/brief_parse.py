"""Extract textual predicates. The only per-request content is the raw instruction."""

import os
import argparse
import json
import time
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from .access import CATALOG, check_file

BASE = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")))
DATA = BASE / "FrontierCutBench"
OUT = BASE / "jev_frontiercut_brief_v1"
REVISION = "c202236235762e1c871ad0ccb60c8ee5ba337b9a"
MODEL = Path(os.environ.get("JEV_AUX_ROOT", os.path.expanduser("~/.local/share/highlightjev/auxiliary")) + "/hf_cache/models--Qwen--Qwen3.5-9B/snapshots") / REVISION
SYSTEM = """Read one editing request. You have only the request, no footage. Fill one short JSON form, in English, no commentary. Do not invent facts, scores, source locations, time limits or edits. The next model will verify each statement on ONE candidate. Each value inside checks must be a short, affirmative, individually verifiable declarative sentence of at most 24 words. Use specific content from the request. A sentence is a test condition, NOT a claim that you have watched the video.
Output {"goal":"one sentence summarizing the edit","exclude":"explicit omissions only or empty string","duration_quote":"exact verbatim substring for required FINAL output duration or empty string when unspecified","mode":"events or topics or narrative","checks":{...}}.
Never infer output duration from the input duration or aspect ratio. Select the checks object by intent; return ONLY the applicable object with the exact keys below, replacing the descriptions with claims.
For extraction of all qualifying events, mode events:
{"action":"The excerpt shows the target type of action, specifying acceptable alternatives.","result":"The action has the requested valid outcome.","origin":"The action is a genuine eligible occurrence, not a replay or excluded kind.","keep":"The excerpt contains a qualifying event worth including in this edit."}
For thematic soundbites, mode topics:
{"speaker":"The named guest speaks in their own voice without the interviewer, regardless of topic.","topics":["One sentence specifying what the guest explains for requested topic 1.","Repeat with each subsequent requested topic in order."],"loss":"Deleting this passage would remove a distinct reason, example or qualification."}
Keep the speaker statement independent of content. The topics array must start at the FIRST topic. Use exactly one element per numbered topic.
For coherent story summaries, mode narrative:
{"identity":"A central character and their situation are introduced.","goal":"A central character's motivation is clear.","conflict":"An obstacle or the stakes are shown.","choice":"A significant decision takes place.","consequence":"The impact of an earlier action is shown.","ending":"The final outcome of the whole story is presented.","playable":"A viewer can follow the moment on its own.","story":"The clip contains substantive story content, not filler."}
Do not add extra fields. Use sentence strings (only topics is a list). Do not put any particular topic in the speaker field."""
ROLES = {
    "events": ["action", "result", "origin", "keep"],
    "topics": ["speaker", "topics", "loss"],
    "narrative": ["identity", "goal", "conflict", "choice", "consequence", "ending", "playable", "story"],
}
STEM = "Does the evidence inside this excerpt support the following statement? "
OPTIONS = {
    "yes": "Yes, the visible action or words in this excerpt support the statement.",
    "no": "No, this is different content or the statement does not apply.",
    "unclear": "The available evidence is too ambiguous to decide.",
}


def parse(answer, instruction=None):
    raw = answer.strip()
    if raw.startswith("```"):
        raw = raw.split("\n", 1)[1].removesuffix("```").strip()
    obj = json.loads(raw)
    if not isinstance(obj, dict) or set(obj) != {"goal", "exclude", "mode", "checks", "duration_quote"}:
        raise ValueError("Missing or extra top-level fields")
    if not isinstance(obj["mode"], str) or obj["mode"] not in ROLES:
        raise ValueError("Unknown mode")
    fields = ROLES[obj["mode"]]
    tests = obj["checks"]
    if not isinstance(tests, dict) or set(tests) != set(fields):
        raise ValueError("Missing or extra slots")
    checks = []
    for field in fields:
        item = tests[field]
        if field == "topics":
            if not isinstance(item, list) or not item:
                raise ValueError("Expected topic list")
            checks.extend(dict(role="topic", claim=c) for c in item)
        else:
            checks.append(dict(role=field, claim=item))
    obj["checks"] = checks
    if any(not isinstance(x, str) or not x.strip() for x in [obj["goal"]] + [t["claim"] for t in checks]):
        raise ValueError("Missing text")
    if not isinstance(obj["exclude"], str) or not isinstance(obj["duration_quote"], str):
        raise ValueError("Invalid exclusions or duration")
    if instruction is not None and obj["duration_quote"] not in instruction:
        raise ValueError("Duration must be quoted verbatim")
    if any(len(item["claim"].split()) > 24 for item in checks):
        raise ValueError("Overlong claim")
    return obj


def messages(instruction):
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": instruction}]


def main(measure):
    failed = []
    model = None
    catalog = read(CATALOG)
    for code in ("P01", "P05", "P08"):
        key = code + "-0001"
        src = DATA / "tasks/en" / key
        if check_file(DATA, src, catalog["tasks"][key]["instructions"]["en"]) != "ok":
            raise ValueError("Instruction changed")
        path = src / "instruction.md"
        spec = dict(
            system=SYSTEM,
            instruction_sha256=file_digest(path),
            model=REVISION,
            do_sample=False,
            enable_thinking=False,
            max_new_tokens=1050,
            stem=STEM,
            options=OPTIONS,
        )
        dest = OUT / code / "generation.json"
        if not dest.exists():
            if not measure:
                raise FileNotFoundError(dest)
            if model is None:
                import torch
                from transformers import AutoTokenizer, Qwen3_5ForConditionalGeneration

                if torch.cuda.device_count() != 1:
                    raise RuntimeError("Expect one local GPU")
                tok = AutoTokenizer.from_pretrained(MODEL, local_files_only=True)
                model = Qwen3_5ForConditionalGeneration.from_pretrained(
                    MODEL,
                    local_files_only=True,
                    dtype=torch.bfloat16,
                    attn_implementation="sdpa",
                    device_map={"": "cuda:0"},
                ).eval()
            prompt = tok.apply_chat_template(
                messages(path.read_text()), enable_thinking=False, add_generation_prompt=True, tokenize=False
            )
            batch = tok(prompt, add_special_tokens=False, return_tensors="pt").to("cuda:0")
            size = batch.input_ids.size(1)
            start = time.perf_counter()
            with torch.inference_mode():
                output = model.generate(**batch, do_sample=False, max_new_tokens=1050, use_cache=True)
            result = output[0, size:].tolist()
            elapsed = time.perf_counter() - start
            save(
                dest,
                dict(
                    spec=spec,
                    input_tokens=size,
                    output_tokens=len(result),
                    seconds=elapsed,
                    answer=tok.decode(result, skip_special_tokens=True),
                ),
            )
        data = read(dest)
        if data["spec"] != spec:
            raise ValueError("Mismatch in cached request")
        print(code, data["input_tokens"], data["output_tokens"], data["seconds"], flush=True)
        try:
            brief = parse(data["answer"], path.read_text())
        except (ValueError, KeyError, TypeError) as error:
            print("Invalid", code, error, flush=True)
            failed.append(code)
            continue
        save(dest.with_name("brief.json"), dict(generation=digest(data), brief=brief))
    if failed:
        raise ValueError(f"Invalid Qwen outputs for {failed}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--measure", action="store_true")
    main(parser.parse_args().measure)
