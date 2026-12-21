"""Replay which half of a changed joint request matters for the selected cut list."""

from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local_p05, story_packet_eval
from . import story_channels as channels
from . import story_packet as packet
from .local_p01_arms import check_time

ROOT = packet.ROOT.parent / "story_coupling"
PROTOCOL = Path(__file__).with_name("story_coupling_1220.md")


def variants(old, changed, real, mask):
    if mask not in packet.SUBSETS.values():
        raise ValueError("Unknown question group")
    for batch in zip(old, changed, real, strict=True):
        if len({(r["start"], r["end"]) for r in batch}) != 1 or any(
            r["asr"] != batch[0]["asr"] or tuple(r["scores"]) != channels.ROLES for r in batch
        ):
            raise ValueError("Candidate or channel mismatch")
    assumed = channels.mixed(old, changed, mask)
    return {
        "assumed": assumed,
        "new_only": channels.mixed(assumed, real, mask),
        "unchanged_only": channels.mixed(assumed, real, channels.ALL ^ mask),
        "whole": real,
    }


def replay():
    measured = story_packet_eval.read_all()
    older, stamp = channels.inputs()
    control = read(channels.ROOT / "edits.json")
    meta = read(channels.ROOT / "inputs.json")
    if control["seal"] != digest(meta) or meta["base"] != stamp or digest(older) != meta["answers"]:
        raise ValueError("Different substitution control")
    plans = {}
    for key, entry in measured.items():
        check_time()
        tag, style = key.split("_")
        mask = packet.SUBSETS[style]
        rows = variants(older[tag], older[channels.PAIRS[tag]], entry["response"]["rows"], mask)
        chosen = {k: channels.story_recheck.decide(channels.p08_edit, v) for k, v in rows.items()}
        cuts = {k: v["cuts"] if v else None for k, v in chosen.items()}
        if cuts["assumed"] != control["tables"][tag][mask] or chosen["whole"] != entry["plan"]:
            raise ValueError("Archived endpoint did not reproduce")
        plans[key] = cuts
    payload = dict(
        protocol=file_digest(PROTOCOL),
        selector=file_digest(channels.p08_edit.__file__),
        measured=digest(measured),
        control=digest(control),
        plans=plans,
    )
    save(ROOT / "plans.json", payload)
    return payload


def evaluate(payload):
    from .story_evidence import examples, trace

    if read(ROOT / "plans.json") != payload:
        raise ValueError("Changed cut lists")
    marks = examples("P08")
    results = {}
    for key, plans in payload["plans"].items():
        actual = plans["whole"]
        results[key] = {
            k: dict(
                whole=trace(v, marks)["complete"] if v else [],
                exact=bool(v) and v == actual,
                feasible=bool(v),
                iou=local_p05.overlap(v or [], actual or [])["iou"],
            )
            for k, v in plans.items()
        }
        print(key, [(len(v["whole"]), round(v["iou"], 4), v["exact"]) for v in results[key].values()])
    save(
        ROOT / "diagnosis.json",
        dict(official=False, source="P08-0001", plan=digest(payload), marks=digest(marks), results=results),
    )


if __name__ == "__main__":
    evaluate(replay())
