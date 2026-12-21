"""Conservative post-review speech boundary repair. Never change the original selection."""

import os
import argparse
import re
from copy import deepcopy
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p05_edit

BASE = Path(os.environ.get("JEV_DATA_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/jev_frontiercut_official_pilot_v1")
SOURCE = BASE.parent / "FrontierCutBench/tasks/en/P05-0001/environment/Input/interview.mp4"
BASELINE = BASE / "P05"
OUTPUT = BASE / "P05_boundary"
END = re.compile(r'[.!?]["”]?$')
DECADE = re.compile(r"^(?:and|or|to|through)(?: (?:the|early|late|mid)){0,2} ['’]?\d{2}['’]?s\b")
START = re.compile(r"^(?:and |but |so )?(?:it(?:'s|’s)?|this|these|they|that)\b", re.I)


def guest(row):
    p = row["scores"]["guest"]
    return p["yes"] > max(p["no"], p["unclear"])


def segment(words, a, b):
    return [w for w in words if a <= (w[0] + w[1]) / 2 < b]


def text(words):
    return " ".join(w[2].strip() for w in words)


def lead(words, prev, current, title):
    """Require a complete, adjacent first-person antecedent naming a topic in the card."""
    if not (guest(current) and guest(prev)):
        return None
    core = segment(words, current["start"], current["end"])
    lead_words = segment(words, prev["start"], prev["end"])
    if not core or not lead_words or not START.match(text(core)):
        return None
    if not END.search(lead_words[-1][2]) or core[0][0] - lead_words[-1][1] > 3:
        return None
    first = max([i + 1 for i, w in enumerate(lead_words[:-1]) if END.search(w[2])] or [0])
    selected = lead_words[first:]
    line = text(selected)
    named = {t.lower() for t in re.findall("[a-zA-Z]{5,}", title)} & set(re.findall("[a-z]+", line.lower()))
    if (
        not named
        or "?" in line
        or not re.search(r"\b(I|we|my|our)\b", line, re.I)
        or re.search(r"\b(it|these|those|earlier|them)\b", line, re.I)
    ):
        return None
    if selected[-1][1] - selected[0][0] > 8:
        return None
    a = prev["start"] if not first else max(lead_words[first - 1][1], selected[0][0] - 0.12)
    if a > selected[0][0] or prev["end"] > current["start"]:
        return None
    return [round(a, 5), prev["end"]]


def tail(words, current, nxt):
    """Only extend a number followed immediately by a lowercase continuation naming a decade."""
    if not guest(current) or not guest(nxt):
        return None
    core = segment(words, current["start"], current["end"])
    following = segment(words, nxt["start"], nxt["end"])
    if not core or not following or not re.fullmatch(r"\d{1,4}\.", core[-1][2].strip()):
        return None
    if following[0][0] - core[-1][1] > 1 or not DECADE.match(text(following)):
        return None
    last = next((i for i, w in enumerate(following) if END.search(w[2])), None)
    if last is None or "?" in text(following[: last + 1]) or following[last][1] - current["end"] > 8:
        return None
    end = following[last][1]
    if last + 1 < len(following):
        gap = following[last + 1][0] - end
        if gap < 0:
            return None
        end += min(gap / 2, 0.16)
    else:
        end = nxt["end"]
    return round(end, 5)


def repair(plan, rows, words):
    new = deepcopy(plan)
    changes = []
    remaining = 359.9 - plan["seconds"]
    allcuts = plan["cuts"]
    for ch in new["chapters"]:
        first = ch["rows"][0][0]
        if first:
            intro = lead(words, rows[first - 1], rows[first], ch["title"])
            if intro and not any(a < intro[1] and b > intro[0] for a, b in allcuts):
                extra = intro[1] - intro[0]
                if 0 < extra <= remaining:
                    changes.append(
                        dict(kind="antecedent", chapter=ch["id"], range=deepcopy(intro), row=first - 1)
                    )
                    ch["cuts"].insert(0, intro)
                    ch["rows"].insert(0, [first - 1, first - 1])
                    remaining -= extra
        for (_a, b), cut in zip(ch["rows"], ch["cuts"], strict=True):
            if b + 1 >= len(rows) or cut[1] != rows[b]["end"]:
                continue
            finish = tail(words, rows[b], rows[b + 1])
            if (
                not finish
                or finish - cut[1] > remaining
                or finish <= cut[1]
                or any(cut[1] <= k < finish for k, _ in allcuts)
            ):
                continue
            changes.append(dict(kind="decade", chapter=ch["id"], range=[cut[1], finish], row=b + 1))
            remaining -= finish - cut[1]
            cut[1] = finish
    new["cuts"] = [c for chapter in new["chapters"] for c in chapter["cuts"]]
    new["seconds"] = round(sum(b - a for a, b in new["cuts"]) + new["card_seconds"] * len(new["chapters"]), 5)
    if not 300 <= new["seconds"] <= 360 or not all(
        any(x <= a < b <= y for x, y in new["cuts"]) for a, b in allcuts
    ):
        raise ValueError("Edit lost an original interval or changed duration beyond the budget")
    return new, changes


def main(export):
    seal = read(BASELINE / "inputs.json")
    score = read(BASELINE / "scores.json")
    edl = read(BASELINE / "plan.json")
    asr = read(BASE / "words/P05.json")
    previous = read(BASELINE / "delivery.json")["trace"]
    if not (
        digest(seal) == score["seal"] == edl["seal"]
        and digest(asr) == seal["meta"]["asr"]
        and digest(score["rows"]) == edl["decisions"]
        and edl["policy"] == file_digest(p05_edit.__file__)
        and edl["plan"] == previous["plan"]
        and file_digest(SOURCE) == previous["source_sha256"] == seal["meta"]["source"]
    ):
        raise ValueError("Baseline inputs changed")
    plan, changes = repair(edl["plan"], score["rows"], asr["words"])
    print(changes, plan["seconds"], flush=True)
    if not export:
        return
    result = p05_edit.export(SOURCE, plan, OUTPUT / "submission/result.mp4")
    save(OUTPUT / "delivery.json", dict(trace=result, official_score=None))
    save(
        OUTPUT / "changes.json",
        dict(
            parent=digest(edl),
            code=file_digest(__file__),
            changes=changes,
            original=edl["plan"]["seconds"],
            repaired=plan["seconds"],
            added=round(plan["seconds"] - edl["plan"]["seconds"], 5),
            note="Post-review development repair on P05-0001. The first-person lead and split decade checks were motivated by these clips. Guest identity uses original JEV scores, without speaker diarization. Chapter 2 lacks a clear self-contained preceding antecedent. No official score.",
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--export", action="store_true")
    main(parser.parse_args().export)
