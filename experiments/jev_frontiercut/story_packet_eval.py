"""Validate all actual requests before comparing frozen post-hoc channel substitutions."""

from statistics import mean

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local_p05, story_evidence, story_position, story_recheck
from . import story_channels as channels
from . import story_packet as run
from .local_p01_arms import check_time


def read_all():
    mod, obs, cfg, _ = run.exp.load("P08")
    result = {}
    for key in run.KEYS:
        check_time()
        path = run.ROOT / key
        proof = read(path / "inputs.json")
        record = read(path / "scores.json")
        copy = {name: x for name, x in record.items() if name != "seal"}
        plan = read(path / "plan.json")
        if (
            proof["protocol"] != file_digest(run.PROTOCOL)
            or proof["observations"] != digest(obs)
            or proof["base"] != digest(cfg)
            or proof["prompt"] != run.spec(key, cfg)
            or proof["policy"] != file_digest(mod.__file__)
            or proof["key"] != key
            or record["seal"] != digest(proof)
            or plan["scores"] != digest(copy)
            or record["order"] != proof["prompt"]["order"]
            or story_recheck.decide(mod, record["rows"]) != plan["plan"]
            or record["cost"]["calls"] != len(obs)
        ):
            raise ValueError("Mismatched real request")
        result[key] = dict(response=copy, plan=plan["plan"])
    return result


def aggregate(details, mask):
    groups = {}
    for key, changed in (("edited", True), ("untouched", False)):
        items = [details[role] for j, role in enumerate(channels.ROLES) if bool((1 << j) & mask) == changed]
        groups[key] = dict(
            n=sum(v["n"] for v in items),
            flips=sum(v["flips"] for v in items),
            mean_abs=mean(v["mae"] for v in items),
        )
    return groups


def evaluate():
    measured = read_all()
    older, stamp = channels.inputs()
    old_edits = read(channels.ROOT / "edits.json")
    meta = read(channels.ROOT / "inputs.json")
    if old_edits["seal"] != digest(meta) or meta["base"] != stamp or digest(older) != meta["answers"]:
        raise ValueError("Different substitution control")
    labels = story_evidence.examples("P08")
    table = {}
    for key, x in measured.items():
        tag, style = key.split("_")
        mask = run.SUBSETS[style]
        expected = old_edits["tables"][tag][mask]
        actual = x["plan"]["cuts"] if x["plan"] else []
        before = older[tag]
        rows = x["response"]["rows"]
        if any(any(a[k] != b[k] for k in ("start", "end", "asr")) for a, b in zip(before, rows, strict=True)):
            raise ValueError("Inputs differ")
        deltas = story_position.changes(before, rows)
        info = aggregate(deltas, mask)
        table[key] = dict(
            whole=story_evidence.trace(actual, labels)["complete"],
            assumed=story_evidence.trace(expected or [], labels)["complete"],
            same=bool(actual) and actual == expected,
            feasible=bool(actual),
            iou=local_p05.overlap(expected or [], actual)["iou"],
            seconds=sum(b - a for a, b in actual),
            cost=x["response"]["cost"],
            groups=info,
            roles=deltas,
        )
        r = table[key]
        print(key, len(r["assumed"]), len(r["whole"]), r["same"], r["iou"], info["untouched"], flush=True)
    save(
        run.ROOT / "diagnosis.json",
        dict(
            official=False,
            measured=digest(measured),
            cached=digest(old_edits),
            labels=digest(labels),
            results=table,
        ),
    )


if __name__ == "__main__":
    evaluate()
