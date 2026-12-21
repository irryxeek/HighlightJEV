"""Controlled neighboring content on CPU. Identical text and frames, independent request identity."""

import argparse
import os
from pathlib import Path

from sv_jev_direct.measure import trace_summary
from sv_jev_direct.run import MODEL, Cache
from sv_jev_position import api
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest
from highlightjev.joint_edit.inference import LocalValen

from . import story_delta as delta
from . import story_replace_ask as ask
from .local_p01_arms import check_time

PROTOCOL = Path(__file__).with_name("story_copy_1221.md")
ROOT = delta.ROOT.parent / "story_copy_cpu"
KINDS = {
    "unique": delta.STEMS["unique"],
    "copy": "Does the retained lead-in or retained follow-up already play the exact footage and speech of option {side}? Count only the same excerpt being played again. The same speaker, characters or location at another moment do not count. Ignore the other option.",
}
VARIANTS = ("actual", "original", "alternate")


class CpuCache(Cache):
    def __init__(self, measure):
        super().__init__(measure)
        self.tag = digest(
            [self.tag, "cpu-fp32-sdpa-16threads", file_digest(Path(LocalValen.predict.__code__.co_filename))]
        )

    def load(self):
        if self.engine is None:
            if os.environ.get("CUDA_VISIBLE_DEVICES") != "":
                raise RuntimeError("This test requires an isolated CPU process")
            import torch

            if torch.cuda.is_available() or torch.get_num_threads() != 16:
                raise RuntimeError("CPU probe requires exactly 16 threads")
            weights = Path(os.environ["HIGHLIGHTJEV_VALEN_PATH"])
            if any(file_digest(weights / name) != sha for name, sha in read(MODEL)["files"].items()):
                raise ValueError("Bad checkpoint")
            self.engine = LocalValen(device="cpu", model_path=weights)
            self.engine.load()
            self.engine.model.full_attention_mask = "bbox_blocks"
        return self.engine


def samples(code, doc):
    positions = {}
    seen = set()
    for where in ("before", "after"):
        for k in sorted(doc["slots"], key=lambda k: digest([code, k])):
            s = doc["slots"][k]
            if not s["alternate"] or s[where] is None:
                continue
            pair = digest(sorted([s["original"], s["alternate"]]))
            if pair in seen:
                continue
            seen.add(pair)
            positions[where] = k
            break
    if len(positions) != 2:
        raise ValueError("No different candidates at the two context locations")
    return positions


def spec():
    return {
        kind + side: (text.format(side=side), delta.ANSWERS)
        for kind, text in KINDS.items()
        for side in delta.SIDES
    }


def alter(slot, where, version):
    if where not in ("before", "after") or not slot[where] or version not in VARIANTS:
        raise ValueError("Invalid control")
    return dict(slot, **{where: slot[where] if version == "actual" else slot[version]})


def fingerprint(item, obs):
    out = {}
    for key in ("before", "after", "original", "alternate"):
        if item[key]:
            words, imgs = ask.block(obs, item[key])
            out[key] = dict(words=digest(words), frames=[r["sha256"] for r in imgs])
    return out


def run(code, cache):
    check_time()
    doc = delta.task.locked(code)
    positions = samples(code, doc)
    _, source, obs, _ = delta.story_choice.load(code, Cache(False))
    goal = (source.parent.parent.parent / "instruction.md").read_text().strip()
    delta.story_axes.verify_old(code, doc, obs, goal, Cache(False).tag)
    questions = delta.pilot.tasks(spec())
    proof = dict(
        protocol=file_digest(PROTOCOL),
        implementation=file_digest(__file__),
        prior=digest(doc),
        model=cache.tag,
        questions=questions,
        observations=digest(obs),
        goal=goal,
        positions=positions,
    )
    records = {}
    traces = {}
    for where, k in positions.items():
        records[where] = {}
        for version in VARIANTS:
            slot = alter(doc["slots"][k], where, version)
            record = dict(material=fingerprint(slot, obs), responses=[])
            for order in ask.ORDERS:
                check_time()
                state, frames = ask.packet(goal, obs, slot, order)
                ans, tr = api.call(cache, state, frames, questions)
                if (
                    tr["cost"]["device"] != "cpu"
                    or tr["cost"]["threads"] != 16
                    or tr["cost"]["visual_tokens"] != dict(P05=672, P08=896)[code]
                ):
                    raise ValueError("Unexpected model or media budget")
                traces[tr["key"]] = tr
                record["responses"].append(dict(key=tr["key"], scores=delta.pilot.combine(ans, spec())))
                print(
                    code,
                    k,
                    where,
                    version,
                    order[0],
                    round(tr["cost"]["elapsed_s"], 2),
                    cache.added,
                    flush=True,
                )
            records[where][version] = record
    cost = trace_summary(list(traces.values()))
    if cost["calls"] != 12 or cost["questions"] != 144:
        raise ValueError("Unexpected request count")
    result = dict(code=code, records=records, proof=proof, traces=traces, cost=cost)
    save(ROOT / code / "record.json", dict(result, seal=digest(result)))
    print(code, cost, flush=True)
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("mode", choices=["measure", "replay"])
    args = cli.parse_args()
    cpu = CpuCache(args.mode == "measure")
    for name in ("P05", "P08"):
        run(name, cpu)
