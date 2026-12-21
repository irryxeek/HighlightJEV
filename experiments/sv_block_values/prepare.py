"""Fix exact temporal scope and input packets without any annotation input."""

import copy
import hashlib
import json
import math
import os
import sys
from collections import Counter
from pathlib import Path

from svh_fixed5_asr_transcripts import target_transcript

from highlightjev.contracts import digest

HERE = Path(__file__).resolve().parent
SRC = HERE.parent / "sv_commentary_recovery"
ROOT = Path(os.environ.get("JEV_MODEL_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/runs/sv_block_values_318_20261212_v1")
PLAN = HERE.parent / "sv_full_tg_inventory" / "plan128.json"
PINS = {
    PLAN: "97b41c92c190307ebcc507a8582e34bf697d4c6533abbaf615a2bbf2269b78ad",
    SRC / "seal.json": "4c72de9d2a7758d66b50367d2b852a7c5bd3a0b1097240890799b1f9ee7fe717",
    HERE / "protocol.md": "3e43a5fb947dc5485b124bf520b1c6c8fc0f0af81243d9e942aab22c2b4449a3",
    HERE.parents[1]
    / "diagnostics/svh_fixed5_asr_transcripts.py": "2fe1aa2cf0327dc21c67f41fe9bbf3fb3c5c00d75ff8b32a657035b0c2ea80db",
}


def need(x, text):
    if not x:
        raise ValueError(text)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def get(path, h):
    data = Path(path).read_bytes()
    need(sha(data) == h, path)
    return data


def save(p, obj):
    data = (json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()
    p.parent.mkdir(exist_ok=True, parents=True)
    if not p.exists():
        tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
        with tmp.open("xb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, p)
        finally:
            tmp.unlink()
    need(p.read_bytes() == data, p)
    return sha(data)


def safe(event, args):
    if event == "open" and isinstance(args[0], str):
        p = Path(args[0])
        if (
            p.name
            in (
                "summary.json",
                "label.json",
                "all_filtered_frame_idx.json",
                "per_game.csv",
                "evaluation_receipt.json",
            )
            or "annotations" in p.parts
            or p.suffix in (".h5", ".tsv", ".csv", ".mp4")
        ):
            raise PermissionError(p)
    if event.startswith("socket."):
        raise PermissionError(event)


def read_case(v, h):
    c = json.loads(get(SRC / "cases" / (v + ".json"), h))
    need(c["vid"] == v and c["labels_read"] is False, c["vid"])
    return c


def words(c):
    at = c["word_source"]
    if "offset" in at:
        with Path(at["path"]).open("rb") as f:
            f.seek(at["offset"])
            raw = f.read(at["bytes"])
        need(len(raw) == at["bytes"] and sha(raw) == at["member_sha256"], "word member")
        return json.loads(raw)
    doc = json.loads(get(at["path"], at["sha256"]))
    need(doc["source_video_id"] == c["source"] and doc["n_clips"] == c["row"]["n_clips"], "word identity")
    return doc["whisper_words"]


def select(frames, start, end):
    ids = [i for i, q in enumerate(frames) if start <= q["pts"] < end]
    n = len(ids)
    need(n > 0, (start, end))
    if n <= 6:
        return ids
    return [ids[(2 * j + 1) * n // 12] for j in range(6)]


def question(q, start, end):
    out = copy.deepcopy(q)
    for item in out.values():
        txt = item["instructions"]
        need(txt.startswith("Event [") and ") seconds of this " in txt, txt[:70])
        item["instructions"] = (
            f"Event [{start:.3f}, {end:.3f}) seconds of this " + txt.split(") seconds of this ", 1)[1]
        )
    return out


def build(c, g):
    v = c["vid"]
    row = c["row"]
    ov = json.loads(get(c["overview_path"], c["overview_sha256"]))
    frames = ov["frames"]
    need(
        g["vid"] == v
        and g["media_sha256"] == row["media_sha256"] == ov["source_sha256"]
        and g["source"] == c["source"] == row["source_video_id"],
        v,
    )
    need(
        row["n_clips"] == g["n_clips"] and len(frames) == 512 and ov["pixel_sha256"] == c["pixel_sha256"],
        "archive",
    )
    need(all(math.isfinite(j["pts"]) and j["pts"] > i["pts"] for i, j in zip(frames, frames[1:])), v)
    old = next(e for e in c["events"] if not e["dense"])
    q = old["questions"]
    need(
        list(q) == ["overall", "enough"]
        and q["overall"]["type"] == "score"
        and q["enough"]["type"] == "noul",
        v,
    )
    w = words(c)
    items = []
    last = 0
    for i, b in enumerate(g["blocks"]):
        begin, end = 2 * b["start_bin"], min(2 * b["end_bin"], g["video_end"])
        need(last == begin and end > begin and i == b["index"], (v, i))
        last = end
        indices = select(frames, begin, end)
        text = target_transcript(w, begin, end)
        p = dict(
            mode="event_view_full",
            audio_input=False,
            source_sha256=row["media_sha256"],
            overview_sha256=c["pixel_sha256"],
            overview_pts_count=512,
            spans=[[begin, end]],
            text=text["prompt_text"],
            frames=[frames[i] for i in indices],
        )
        p["id"] = digest(p)
        questions = question(q, begin, end)
        items.append(
            dict(
                index=i,
                indices=indices,
                question=questions,
                packet=p,
                words=text["word_count"],
                chars=len(p["text"]),
            )
        )
    need(last == min(g["n_clips"] * 2, g["video_end"]), "tail")
    need(len(set(i for x in items for i in x["indices"])) == sum(len(x["indices"]) for x in items), "overlap")
    return items


def lock():
    for path, h in PINS.items():
        get(path, h)
    filename = HERE / "prepare.sha256"
    for line in filename.read_text().splitlines():
        h, n = line.split()
        get(HERE / n, h)
    return sha(filename.read_bytes())


def main():
    sys.addaudithook(safe)
    code = lock()
    p = json.loads(PLAN.read_bytes())
    s = json.loads((SRC / "seal.json").read_bytes())
    games = p["games"]
    need(
        not p["labels"] and not s["labels_read"] and games.keys() == s["cases"].keys() and len(games) == 318,
        "scope",
    )
    count = Counter()
    rows = {}
    longest = []
    first = {}
    for v, g in sorted(games.items()):
        ch = s["cases"][v]
        c = read_case(v, ch)
        b = build(c, g)
        h = save(
            ROOT / "packets" / (v + ".json"), dict(vid=v, source=c["source"], case=ch, labels=False, blocks=b)
        )
        count["blocks"] += len(b)
        first.setdefault(g["sport"], v)
        for x in b:
            count["frames"] += len(x["indices"])
            count["short"] += int(len(x["indices"]) != 6)
            count["empty_asr"] += int(x["words"] == 0)
            longest.append((x["chars"], v, x["index"]))
        rows[v] = dict(source=c["source"], sport=g["sport"], case=ch, hash=h, n=len(b))
        if len(rows) % 20 == 0:
            print(len(rows), dict(count), flush=True)
    need(
        count["blocks"] == 9117 and code == lock() and len({x["source"] for x in rows.values()}) == 317, "all"
    )
    top = sorted(longest, reverse=True)[:10]
    probe = sorted(set((v, 0) for v in first.values()) | {(v, i) for _, v, i in top})
    print(
        save(
            HERE / "plan.json",
            dict(labels=False, code=code, games=rows, total=count, probe=probe, longest=top),
        ),
        dict(count),
        flush=True,
    )


if __name__ == "__main__":
    main()
