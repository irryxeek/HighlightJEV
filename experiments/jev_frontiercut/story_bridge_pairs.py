"""Supplementary transcript witnesses. This module is never imported by the selector."""

import csv
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import file_digest

from . import pilot

PAIR_FILE = Path(__file__).with_name("story_bridge_pairs_1221.tsv")
SEAL = "2f3e1e1bfee5d384c630c7b289d6319cdadb84a2097d62aaee4e7e2d4881bfd8"
WORDS = {
    "P05": "46efacf4f095833310abddaf6fb9b0a06de4e4699f2b63b5defb266852feac6b",
    "P08": "43715eee1db40a111d73f91f20989bd98829dc3a9ca713797cd5c18652bdbcea",
}


def pairs(code):
    path = pilot.ROOT / "words" / (code + ".json")
    if file_digest(PAIR_FILE) != SEAL or file_digest(path) != WORDS[code]:
        raise ValueError("Changed reference or transcript")
    words = read(path)["words"]
    items = {}
    with PAIR_FILE.open() as handle:
        for row in csv.DictReader(handle, delimiter="\t"):
            if row["task"] != code:
                continue
            label = row["id"]
            if label in items:
                raise ValueError("Duplicate story")
            blocks = {}
            for name in ("from", "to"):
                i, j = int(row[name + "_first"]), int(row[name + "_last"])
                if not 0 <= i <= j < len(words):
                    raise ValueError("Bad quote interval")
                x = words[i : j + 1]
                blocks[name] = dict(
                    ids=[i, j],
                    start=min(t[0] for t in x),
                    end=max(t[1] for t in x),
                    text="".join(w[2] for w in x).strip(),
                )
            if blocks["from"]["end"] > blocks["to"]["start"]:
                raise ValueError("Explanations must precede next speech")
            items[label] = dict(
                group=row["group"],
                cue=row["cue"],
                result=row["result"],
                early=blocks["from"],
                late=blocks["to"],
            )
    if len(items) != {"P08": 9, "P05": 6}[code]:
        raise ValueError("Incomplete evidence")
    return items


def covers(cuts, span):
    start, end = span["start"], span["end"]
    if not 0 <= start < end:
        raise ValueError("Invalid support")
    cursor = start
    for a, b in cuts:
        if a <= cursor < b:
            cursor = b
        if cursor >= end:
            return True
    return False


def presence(plan, witnesses):
    groups = {c["id"]: c["cuts"] for c in plan["chapters"]} if "chapters" in plan else {"film": plan["cuts"]}
    return {
        k: [covers(groups[p["group"]], p[side]) for side in ("early", "late")] for k, p in witnesses.items()
    }


def changes(old, new):
    if set(old) != set(new):
        raise ValueError("Different witnesses")
    if any(any(a and not b for a, b in zip(old[k], new[k], strict=True)) for k in old):
        raise ValueError("Prior support was removed")

    def gained(key):
        return [k for k in old if old[k] == key and all(new[k])]

    return dict(
        restored=gained([False, True]), added_tail=gained([True, False]), new_pair=gained([False, False])
    )
