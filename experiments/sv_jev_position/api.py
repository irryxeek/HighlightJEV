"""One local decision request with a complete content hash. No labels or paid services."""

from time import perf_counter

from sv_joint_visible.probes import check_answers
from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest

from .panels import ROOT


def request_key(tag, state, images, qs):
    paths = [c["image_url"]["url"] for c in state["messages"][0]["content"] if c["type"] == "image_url"]
    if paths != [x["path"] for x in images] or not paths:
        raise ValueError("Missing frame or wrong presentation order")
    return digest(
        [
            tag,
            state,
            [f["sha256"] for f in images],
            [(k, v["instructions"], list(v["criteria"].items())) for k, v in qs.items()],
        ]
    )


def call(cache, state, images, qs):
    request = {"state": state, "questions": qs}
    sig = request_key(cache.tag, state, images, qs)
    target = ROOT / "raw" / (sig + ".json")
    if not target.exists():
        if not cache.measure:
            raise FileNotFoundError(target)
        net = cache.load()
        start = perf_counter()
        responses, cost = net.predict(request, images)
        cost["elapsed_s"] = perf_counter() - start
        check_answers(request, responses)
        data = dict(key=sig, questions=qs, answers=responses, cost=cost)
        save(target, dict(sha256=digest(data), output=data))
        cache.added += 1
    record = read(target)
    out = record["output"]
    if out["key"] != sig or digest(out) != record["sha256"] or out["questions"] != qs:
        raise ValueError("Inconsistent cache")
    check_answers(request, out["answers"])
    return out["answers"], dict(key=sig, n=len(qs), cost=out["cost"])
