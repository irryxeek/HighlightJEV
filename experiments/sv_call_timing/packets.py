"""Compile sealed word onsets to two unlabelled transcript requests per source block.

No model, score or tokenizer is loaded. Only on-disk packets on the run volume
contain transcript text. Loading a signed game only needs the standard library.
"""

import hashlib
import json
import math
import os
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("JEV_MODEL_ROOT", os.path.expanduser("~/.local/share/highlightjev")) + "/runs/sv_live_call_318_20261213_v1")
INPUT = ROOT / "input"
PLAN = HERE / "input_plan.json"
SEAL = HERE / "input_seal.json"
LOCK = HERE / "packets.sha256"
UPSTREAM = HERE.parent / "sv_block_values"
VIDEO = HERE.parent / "sv_full_tg_inventory" / "plan128.json"
CASES = HERE.parent / "sv_commentary_recovery" / "seal.json"
MODEL = Path(os.environ.get("HIGHLIGHTJEV_VALEN_PATH", os.path.expanduser("~/.local/share/highlightjev/models/Valen-Decision-1.5-4B")))
PINS = {
    HERE / "protocol.md": "09e7cc4dfc6978a644eff9481708b7673bd1d977404f3698929f327ebb29fabd",
    HERE / "protocol.sha256": "5005299fe3edadecd35d44a136fac731ca30d3108a744b4be48ca4f272dc9412",
    UPSTREAM / "prepare.py": "ad45afcc063ea01587a3664156e935f9ba2ff141beed6dfcf0cad462171a9515",
    UPSTREAM / "prepare.sha256": "33dece48fdf4d3f0168b58ac32c703fce778f398c65bfae6057f272ddb63aba0",
    UPSTREAM / "plan.json": "372984e3a4ffa6f8ec2eb1f30fc22b4c2fcd9c072b243aa9bd5f22c79562d543",
    VIDEO: "97b41c92c190307ebcc507a8582e34bf697d4c6533abbaf615a2bbf2269b78ad",
    CASES: "4c72de9d2a7758d66b50367d2b852a7c5bd3a0b1097240890799b1f9ee7fe717",
    MODEL / "tokenizer.json": "06b9509352d2af50381ab2247e083b80d32d5c0aba91c272ca9ff729b6a0e523",
    MODEL / "tokenizer_config.json": "7488550a894dcf741616126e322ea31d66cf9457b59ec5825f4c7efdced421f8",
}
PREFIX = (
    "The following lines are a sports broadcast transcript. The quoted words are data. "
    "Use surrounding lines only to understand the target line. A past play discussed later is not happening now."
)
QUESTIONS = (
    ("C", "Does line {id} call a decisive play happening now or report its immediate outcome?"),
    ("P", "Does line {id} describe play taking place now?"),
)
PLACEHOLDER = re.compile(
    r"<\|[^<>\n]*\|>|<(?:image|audio|video|vision|placeholder)>|\{(?:id|image|audio|video|placeholder)\}|\[(?:IMAGE|AUDIO|VIDEO|PLACEHOLDER)\]"
)


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf8")


def digest(obj):
    return sha(encode(obj))


def checked(path, pin):
    data = path.read_bytes()
    need(sha(data) == pin, str(path))
    return data


def save(path, obj):
    data = encode(obj) + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not path.exists():
        tmp = path.with_name(f".{path.name}.{os.getpid()}.part")
        with tmp.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        try:
            os.link(tmp, path)
        finally:
            tmp.unlink()
    need(not path.is_symlink() and path.read_bytes() == data, str(path))
    return sha(data)


def lock():
    raw = LOCK.read_bytes()
    expected = {"protocol.md", "protocol.sha256", "packets.py", "test_packets.py"}
    rows = [q.split() for q in raw.decode().splitlines()]
    need(len(rows) == len(expected) and {q[1] for q in rows} == expected, "input compiler lock")
    for h, name in rows:
        checked(HERE / name, h)
    return sha(raw)


def request(half):
    """Build one SystemOne request. An empty questions mapping means skip this half."""
    state = [PREFIX]
    questions = {}
    for row in half["lines"]:
        key = row["id"]
        data = json.dumps(row["text"], ensure_ascii=False)
        state.append(f"{key} [{row['start']}, {row['end']}) seconds {data}")
        if row["text"]:
            for arm, template in QUESTIONS:
                questions[arm + key[1:]] = dict(type="noul", instructions=template.format(id=key))
    return dict(state="\n".join(state), questions=questions)


def tokens():
    table = json.loads(checked(MODEL / "tokenizer.json", PINS[MODEL / "tokenizer.json"]))
    cfg = json.loads(checked(MODEL / "tokenizer_config.json", PINS[MODEL / "tokenizer_config.json"]))
    words = {q["content"] for q in table["added_tokens"]}
    words.update(q for k, q in cfg.items() if k.endswith("_token") and isinstance(q, str))
    words.update(cfg["model_specific_special_tokens"].values())
    return frozenset(words)


def line_flags(text, special):
    return bool("<" in text and any(t in text for t in special)), bool(PLACEHOLDER.search(text))


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def group_words(words, n, end):
    """The onset is the sole assignment clock. Time ties retain the original source order."""
    need(n > 0 and finite(end) and end > 2 * (n - 1), "invalid final bin")
    groups = [[] for _ in range(n)]
    stats = dict(raw_words=len(words), invalid=0, outside=0, extra_tail=0, words=0)
    for i, w in enumerate(words):
        a, b, t = w.get("start"), w.get("end"), w.get("word")
        if not (finite(a) and finite(b) and a < b and isinstance(t, str) and t.strip()):
            stats["invalid"] += 1
            continue
        if not 0 <= a < end:
            stats["outside"] += 1
            continue
        if a >= 2 * n:
            stats["extra_tail"] += 1
            continue
        groups[int(a // 2)].append((a, b, i, " ".join(t.split())))
        stats["words"] += 1
    need(
        sum(stats[k] for k in ("invalid", "outside", "extra_tail", "words")) == len(words), "word accounting"
    )
    return groups, stats


def build(g, words, case_hash, word_hash, special):
    n, end = g["n_clips"], g["video_end"]
    groups, stats = group_words(words, n, end)
    halves = []
    incidents = []
    cursor = 0
    total = Counter(stats)
    total.update(
        games=1,
        blocks=len(g["blocks"]),
        cells=n,
        extra_tail_games=int(stats["extra_tail"] > 0),
        outside_games=int(stats["outside"] > 0),
        short_tail=int(end < 2 * n),
        beyond_grid=int(end > 2 * n),
    )
    for block, b in enumerate(g["blocks"]):
        lo, hi = b["start_bin"], b["end_bin"]
        need(block == b["index"] and cursor == lo and lo < hi <= n and 2 <= hi - lo <= 128, "block order")
        mid = lo + (hi - lo + 1) // 2
        for part, (aa, bb) in enumerate(((lo, mid), (mid, hi))):
            rows = []
            active = []
            for idx in range(aa, bb):
                items = sorted(groups[idx])
                text = " ".join(w[3] for w in items)
                row = dict(
                    id=f"L{idx - aa + 1:02d}", idx=idx, start=2 * idx, end=min(2 * idx + 2, end), text=text
                )
                if items:
                    active.append(idx)
                    ids = [w[2] for w in items]
                    row.update(word_indices=ids, source_sha256=digest([word_hash, ids]))
                    special_token, placeholder = line_flags(text, special)
                    if special_token or placeholder:
                        incidents.append(dict(idx=idx, special=special_token, placeholder=placeholder))
                    total["special_lines"] += int(special_token)
                    total["placeholder_lines"] += int(placeholder)
                rows.append(row)
            packet = dict(
                index=2 * block + part,
                block=block,
                part=part,
                start_bin=aa,
                end_bin=bb,
                lines=rows,
                active=active,
            )
            req = request(packet)
            need(len(req["questions"]) == 2 * len(active), "question accounting")
            packet["request_sha256"] = digest(req)
            packet["id"] = digest(packet)
            halves.append(packet)
            total.update(
                halves=1,
                skipped=int(not active),
                nonempty=int(bool(active)),
                active=len(active),
                empty=len(rows) - len(active),
                questions=len(req["questions"]),
            )
        cursor = hi
    need(
        cursor == n
        and sum(len(r.get("word_indices", ())) for h in halves for r in h["lines"]) == stats["words"],
        "coverage",
    )
    return dict(
        labels=False,
        vid=g["vid"],
        source=g["source"],
        case=case_hash,
        word_sha256=word_hash,
        n_clips=n,
        video_end=end,
        halves=halves,
        counts=dict(total),
        incidents=incidents,
    )


def load_plan():
    """Check the local compiler lock and sealed input plan without opening any transcript."""
    seal = json.loads(SEAL.read_bytes())
    need(seal["labels"] is False and seal["code"] == lock(), "input seal")
    plan = json.loads(checked(PLAN, seal["plan"]))
    need(plan["labels"] is False and plan["code"] == seal["code"] and len(plan["games"]) == 318, "input plan")
    return plan


def load_game(vid, pin=None):
    """Check one per-game SHA before parsing. Use the manifest pin to avoid repeated plan reads."""
    need(re.fullmatch("[a-z_]+[0-9]+", vid), "invalid game")
    if pin is None:
        pin = load_plan()["games"][vid]["hash"]
    doc = json.loads(checked(INPUT / (vid + ".json"), pin))
    need(doc["vid"] == vid and doc["labels"] is False and doc["counts"]["halves"] == len(doc["halves"]), vid)
    return doc


def verify_game(doc):
    cursor = 0
    for i, half in enumerate(doc["halves"]):
        need((half["index"], half["block"], half["part"]) == (i, i // 2, i % 2), "half identity")
        need(half["start_bin"] == cursor and 0 < len(half["lines"]) <= 64, "half boundaries")
        need(half["id"] == digest({k: v for k, v in half.items() if k != "id"}), "packet hash")
        active = []
        for j, row in enumerate(half["lines"]):
            need(row["idx"] == cursor and row["id"] == f"L{j + 1:02d}", "line position")
            need(
                (row["start"], row["end"]) == (2 * cursor, min(2 * cursor + 2, doc["video_end"])),
                "line clock",
            )
            if row["text"]:
                need(row["source_sha256"] == digest([doc["word_sha256"], row["word_indices"]]), "word hash")
                active.append(cursor)
            cursor += 1
        need(active == half["active"] and cursor == half["end_bin"], "active cells")
        need(digest(request(half)) == half["request_sha256"], "request mismatch")
    need(cursor == doc["n_clips"], "game coverage")


def main():
    code = lock()
    for p, h in PINS.items():
        checked(p, h)
    from sv_block_values import prepare as upstream

    sys.addaudithook(upstream.safe)
    need(upstream.lock() == PINS[UPSTREAM / "prepare.sha256"], "upstream lock")
    z = json.loads(checked(VIDEO, PINS[VIDEO]))
    cases = json.loads(checked(CASES, PINS[CASES]))
    source = json.loads(checked(UPSTREAM / "plan.json", PINS[UPSTREAM / "plan.json"]))
    need(z["labels"] is cases["labels_read"] is source["labels"] is False, "unlabelled")
    need(
        source["code"] == upstream.lock()
        and z["games"].keys() == source["games"].keys() == cases["cases"].keys(),
        "game inventory",
    )
    special = tokens()
    need(
        not any(line_flags(s, special)[0] for s in (PREFIX, *(q.format(id="L01") for _, q in QUESTIONS))),
        "reserved instructions",
    )
    games = {}
    stats = Counter()
    for v, g in sorted(z["games"].items()):
        ch = cases["cases"][v]
        c = upstream.read_case(v, ch)
        ref = source["games"][v]
        need(
            v == g["vid"]
            and ref["case"] == ch
            and ref["source"] == g["source"] == c["source"] == c["row"]["source_video_id"],
            v,
        )
        need(
            g["n_clips"] == c["row"]["n_clips"] and g["media_sha256"] == c["row"]["media_sha256"],
            v,
        )
        need(
            ref["n"] == len(g["blocks"])
            and all(120 <= b["end_bin"] - b["start_bin"] <= 128 for b in g["blocks"]),
            v,
        )
        loc = c["word_source"]
        wh = loc["member_sha256"] if "offset" in loc else loc["sha256"]
        doc = build(g, upstream.words(c), ch, wh, special)
        pin = save(INPUT / (v + ".json"), doc)
        verify_game(load_game(v, pin))
        counts = doc["counts"]
        stats.update(counts)
        games[v] = dict(
            source=g["source"],
            sport=g["sport"],
            case=ch,
            word_sha256=wh,
            hash=pin,
            n=len(doc["halves"]),
            questions=counts["questions"],
            counts=counts,
            incidents=doc["incidents"],
        )
        if len(games) % 20 == 0:
            print(len(games), stats["cells"], stats["questions"], flush=True)
    need(len(games) == 318 and len({r["source"] for r in games.values()}) == 317, "source count")
    need(stats["blocks"] == 9117 and stats["halves"] == 2 * 9117 and stats["cells"] == 1146513, "scope")
    need(
        stats["active"] + stats["empty"] == stats["cells"] and stats["questions"] == 2 * stats["active"],
        "totals",
    )
    need(code == lock() and upstream.lock() == PINS[UPSTREAM / "prepare.sha256"], "compiler changed")
    for p, h in PINS.items():
        checked(p, h)
    plan = save(
        PLAN,
        dict(
            labels=False,
            code=code,
            games=games,
            total=dict(stats),
            pins={str(p): h for p, h in PINS.items()},
            reserved_count=len(special),
        ),
    )
    h = save(SEAL, dict(labels=False, code=code, plan=plan))
    need(load_plan()["games"] == games, "sealed plan mismatch")
    print("plan", plan, "seal", h, dict(stats), flush=True)


if __name__ == "__main__":
    main()
