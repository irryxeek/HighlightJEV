"""Score the two displayed options with local decisions and two fixed continuity baselines."""

import argparse
import math
import re
from functools import lru_cache

import numpy as np
from PIL import Image
from sv_jev_direct.run import Cache
from sv_joint_visible.replay import save

from highlightjev.contracts import digest, file_digest

from . import story_replace_decide, story_replace_order
from . import story_restore as job
from .local_p01_arms import check_time

BASELINES = ("color", "words")
METHODS = (*BASELINES, *job.QUESTIONS)


def vocabulary(text):
    return set(re.findall("[a-z]+", text.lower()))


def similarity(first, second):
    left, right = vocabulary(first), vocabulary(second)
    return len(left & right) / len(left | right) if left or right else 0.0


@lru_cache(maxsize=1024)
def histogram(path, sha):
    if file_digest(path) != sha:
        raise ValueError("Altered source frame")
    with Image.open(path) as image:
        pix = np.asarray(image.convert("RGB").convert("HSV"), dtype=np.int16).reshape(-1, 3)
    ids = 16 * (pix[:, 0] // 32) + 4 * (pix[:, 1] // 64) + pix[:, 2] // 64
    return np.bincount(ids, minlength=128) / len(pix)


def edge(left, right):
    x, y = left["frames"][-1], right["frames"][0]
    a, b = (histogram(v["path"], v["sha256"]) for v in [x, y])
    return dict(
        color=float(np.minimum(a, b).sum()), words=similarity(left["asr"]["inside"], right["asr"]["inside"])
    )


def rules(lead, one, two, follow):
    pairs = [(edge(lead, opt), edge(opt, follow)) for opt in (one, two)]
    out = {}
    for k in BASELINES:
        a, b = [(left[k] + right[k]) / 2 for left, right in pairs]
        pick = (
            "abstain"
            if math.isclose(a, b, rel_tol=0, abs_tol=1e-12)
            else ("original" if a > b else "alternate")
        )
        out[k] = dict(decision=pick, first=a, second=b, preference=a - b)
    return out


def decide(pair):
    result = story_replace_decide.verdict(pair)
    val = story_replace_order.separate(pair)
    # Report preference for the same physical candidate even when A/B order changes.
    return dict(**result, preference=-val["common"], order_effect=val["second"])


def build(code):
    check_time()
    folder = job.ROOT / code
    raw = job.axes.unseal(folder / "record.json")
    obs = job.inputs(code)
    if raw["proof"] != job.proof(obs, Cache(False).tag):
        raise ValueError("Prior evidence changed")
    outputs = []
    for slot, record in zip(job.positions(len(obs)), raw["records"], strict=True):
        check_time()
        if set(record) != set(job.QUESTIONS):
            raise ValueError("One criterion missing")
        verdicts = {k: decide(v) for k, v in record.items()}
        blocks = [obs[slot[k][0]] for k in ("before", "original", "alternate", "after")]
        # Only the frames and in-block speech are used by rules. No source times or review marks.
        verdicts.update(rules(*blocks))
        outputs.append(verdicts)
    result = dict(decisions=outputs, source=digest(raw), implementation=file_digest(__file__), code=code)
    save(folder / "choices.json", result)
    print(code, len(outputs), "positions locked")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code", choices=job.axes.task.prev.CODES)
    build(parser.parse_args().code)
