"""Label-free inference. Every cache identity binds the exact image bytes, prompts and model."""

import argparse
import os
from pathlib import Path
from time import perf_counter

from sv_joint_transfer.prepare import checked, manifest
from sv_joint_visible.base import MANIFEST, RUN, cached, games
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.inference import LocalValen
from highlightjev.joint_videojev import NativeVideoJev, coverage, decisions, questions

EXP = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/joint_videojev_20261216_v1")
MODEL = Path(os.environ.get("JEV_MODEL_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/models/VideoJev-4B")
PROTOCOL = "8d9e190a2e2934d3d9c79e14d9c00b3de8eac56eb87a5adabe41cc3eea5aaeac"


def check_env():
    if file_digest(EXP / "protocol.md") != PROTOCOL:
        raise ValueError("Protocol changed")
    import torch

    if (
        os.environ.get("CUDA_VISIBLE_DEVICES") != "GPU-ad65fcb4-2ea3-97af-810d-0fd7a4c9c433"
        or torch.cuda.device_count() != 1
        or torch.cuda.mem_get_info()[0] < 17 * 1024**3
    ):
        raise RuntimeError("Local device 6 unavailable")
    from highlightjev import joint_videojev

    meta = dict(
        protocol=PROTOCOL,
        backend=file_digest(joint_videojev.__file__),
        torch=torch.__version__,
        checkpoint={
            p.name: file_digest(p)
            for p in sorted(MODEL.iterdir())
            if p.is_file() and p.suffix in (".safetensors", ".py", ".json", ".jinja")
        },
    )
    save(EXP / "model.json", meta)
    return digest(meta)


def batches(stage):
    if stage in ("debug", "eval"):
        old = LocalValen("cuda")
        for g in games(MANIFEST, stage):
            for e in g["events"]:
                if not (RUN / cached(g, e)).is_file():
                    raise FileNotFoundError("Never repeat a Valen run here")
                row = old.decide(g, e, RUN)
                yield g, e, row["frames"], row["signature"]
    else:
        for g in manifest():
            if str(g["group"]) != stage:
                continue
            for e in g["events"][:3]:
                row = checked(g, e)
                yield g, e, row["frames"], row["sha256"]


def key_for(model_id, spec, frames):
    return digest([model_id, spec, [[f["sha256"], f["pts"]] for f in frames]])


def checked_reply(record, spec, frames):
    result = record["result"]
    if result["cost"]["input_sha256"] != digest([spec, [f["sha256"] for f in frames]]):
        raise ValueError("Evidence no longer matches")
    scores = {
        q: [item["probabilities"][k] for k in spec["options"][q]] for q, item in result["answers"].items()
    }
    answers, traces = decisions(spec, dict(scores, **result["traces"]))
    if result["answers"] != answers or result["traces"] != traces:
        raise ValueError("Corrupt answers")
    if traces:
        coverage(spec, traces)
    if record["sha256"] != digest([record["key"], result]):
        raise ValueError("Changed result")
    return result


def run(stages):
    start = perf_counter()
    model_id = check_env()
    model = None
    seen = set()
    for stage in stages:
        index = []
        calls = 0
        for g, e, frames, proof in batches(stage):
            orders = ["normal"]
            if stage == "eval" and len(frames) == 14:
                orders.append("swap")
            for order in orders:
                spec = questions(g, e, frames, order=order)
                key = key_for(model_id, spec, frames)
                dest = ROOT / "records" / (key + ".json")
                if not dest.exists():
                    if stage == "debug" and not index and (ROOT / "probe.json").exists():
                        result = read(ROOT / "probe.json")["results"][-1]
                    else:
                        if model is None:
                            model = NativeVideoJev(MODEL)
                        result = model.predict(spec, frames)
                        calls += 1
                    record = dict(key=key, spec=spec, result=result, sha256=digest([key, result]))
                    checked_reply(record, spec, frames)
                    save(dest, record)
                record = read(dest)
                if record["key"] != key or record["spec"] != spec:
                    raise ValueError("Mismatched cache record")
                checked_reply(record, spec, frames)
                index.append(
                    dict(
                        vid=g["vid"],
                        event=e["id"],
                        t=e["core_start"],
                        proof=proof,
                        order=order,
                        key=key,
                        signature=record["sha256"],
                    )
                )
                seen.add(key)
                if len(index) % 20 == 0:
                    print(
                        stage,
                        len(index),
                        "new",
                        calls,
                        "seconds",
                        round(perf_counter() - start, 1),
                        flush=True,
                    )
        if len(index) != {"debug": 48, "eval": 286, "64": 192, "211": 633}[stage]:
            raise ValueError("Incomplete sample")
        save(ROOT / f"index_{stage}.json", index)
        save(EXP / f"index_{stage}.json", dict(n=len(index), digest=digest(index), model=model_id))
        print("sealed", stage, len(index), calls, len(seen), perf_counter() - start, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("stages", nargs="+", choices=["debug", "eval", "64", "211"])
    run(parser.parse_args().stages)
