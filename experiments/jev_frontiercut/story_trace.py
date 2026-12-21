"""Change a single semantic field in old/new scores. No references, decoding or rendering."""

import argparse
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import local_p05, story_choice, story_null, story_position
from .local_p01_arms import check_time

PROTOCOL = Path(__file__).with_name("story_trace_1220.md")


def replace_role(base, donor, role):
    result = []
    for x, y in zip(base, donor, strict=True):
        if any(x[k] != y[k] for k in ("start", "end", "asr")) or set(x["scores"]) != set(y["scores"]):
            raise ValueError("Different inputs")
        result.append(dict(x, scores={**x["scores"], role: y["scores"][role]}))
    return result


def diff(old, new):
    def remainder(a, b):
        return [x for x in a["cuts"] if x not in b["cuts"]]

    ov = local_p05.overlap(old["cuts"], new["cuts"])
    return dict(
        iou=ov["iou"],
        replaced=round(ov["union_seconds"] - ov["intersection_seconds"], 5),
        old=remainder(old, new),
        new=remainder(new, old),
        changed_chapters=[
            a["id"]
            for a, b in zip(old.get("chapters", []), new.get("chapters", []), strict=True)
            if a["cuts"] != b["cuts"]
        ],
    )


def classify(mod, source, other, role, old, new):
    try:
        changed = mod.pick(replace_role(source, other, role))
    except ValueError as exc:
        if str(exc) not in (
            "No eligible three-chapter plan in the requested duration",
            "No feasible 180-300 second story. Inspect coverage and source quality.",
        ):
            raise
        return dict(state="infeasible")
    fields = story_null.fields(changed)
    state = (
        "original"
        if fields == story_null.fields(old)
        else ("new" if fields == story_null.fields(new) else "other")
    )
    return dict(state=state, old=diff(old, changed), new=diff(new, changed))


def run(code):
    root = story_position.ROOT / code
    archive = read(root / "plans.json")
    config = read(root / "inputs.json")
    mod = story_choice.TASKS[code]
    if archive["inputs"] != digest(config) or file_digest(mod.__file__) != config["policy"]:
        raise ValueError("Changed inputs or selection program")
    records = {}
    for tag, entry in archive["plans"].items():
        check_time()
        doc = read(root / (tag + ".json"))
        if doc.pop("seal") != archive["inputs"] or digest(doc) != entry["answers"]:
            raise ValueError("Changed decisions")
        records[tag] = doc["rows"]
    results = {}
    for tag, entry in archive["plans"].items():
        kind, layout = tag.split("_")
        if layout == "old":
            continue
        key = kind + "_old"
        old, new = archive["plans"][key]["plan"], entry["plan"]
        if new is None:
            results[tag] = dict(changed=None, reason="infeasible")
            continue
        changed = story_null.fields(old) != story_null.fields(new)
        all_rows = {}
        for role in records[key][0]["scores"]:
            check_time()
            a = classify(mod, records[key], records[tag], role, old, new)
            b = classify(mod, records[tag], records[key], role, old, new)
            all_rows[role] = dict(
                replace=a, restore=b, explains=changed and a["state"] == "new" and b["state"] == "original"
            )
        results[tag] = dict(changed=changed, delta=diff(old, new), roles=all_rows)
        print(
            tag,
            results[tag]["delta"],
            [(k, x["replace"]["state"], x["restore"]["state"]) for k, x in all_rows.items()],
            flush=True,
        )
    save(
        root / "trace.json",
        dict(
            protocol=file_digest(PROTOCOL),
            input=digest(archive),
            scope="diagnosis only",
            official=False,
            results=results,
        ),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("code", choices=["P05", "P08"])
    run(cli.parse_args().code)
