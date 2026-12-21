"""Prepare anonymous, local-only paired viewing pages and validate returned responses."""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import p01_attribution, pilot, story_choice
from .local_p01_arms import check_time

WORK = story_choice.DEST.parent
ROOT = WORK / "local_review"
PROTOCOL = Path(__file__).with_name("reader_protocol_1220.md")
TEMPLATE = PROTOCOL.with_name("reader_pack.html")
PAIRS = {
    "P01": (("veto", "manual_quota"), ("lead", "manual_context")),
    "P05": (("story", "single"), ("story", "manual")),
    "P08": (("story", "manual"), ("boundary", "manual_jev")),
}
TITLES = dict(P01="篮球集锦", P05="口述访谈", P08="电影摘要")
RECALL = {
    "P01": "举一个你看清的回合，描述球怎样到篮下、如何出手、结果如何。也请记下看不清的地方。",
    "P05": "请用自己的话说出每章听到了什么解释，指出没有交代清楚的地方。",
    "P08": "人物想做什么、遇到什么困难、做了什么选择，最后怎样了？请写出仍然不明白的地方。",
}
DIMENSIONS = {
    "P01": ["符合投篮要求", "起因与结果完整", "重复或无关片段少"],
    "P05": ["回答对应章节问题", "例子和限定条件充分", "听感连贯、重复少"],
    "P08": ["目标与冲突清楚", "选择与结果衔接", "人物与结局清楚"],
}
REASONS = ("familiar", "language", "media", "other")
PREF = ("A", "B", "equal", "neither", "unsure")


def materials(code):
    directory = pilot.DATA / f"tasks/en/{code}-0001"
    task = read(pilot.CATALOG)["tasks"][f"{code}-0001"]
    if pilot.check_file(pilot.DATA, directory, task["instructions"]["en"]) != "ok":
        raise ValueError("Changed task description")
    brief = (directory / "instruction.md").read_text().strip()
    media = []
    for group, tag in PAIRS[code]:
        if code == "P01":
            movie = p01_attribution.lookup(group, tag)
            path, sha = Path(movie["file"]), movie["sha"]
        else:
            folder = WORK / group / code
            movie = read(folder / "movies.json")[tag]
            path, sha = Path(movie["path"]), movie["sha256"]
            report = read(folder / "evidence.json")
            if report["official"] or sha != report["results"][tag]["physical"]["sha256"]:
                raise ValueError("Not a verified local movie")
        if path.suffix != ".mp4" or file_digest(path) != sha:
            raise ValueError("Wrong file or hash")
        details = json.loads(
            subprocess.check_output(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-show_entries",
                    "stream=codec_type:stream_tags=title,comment:format_tags=title,comment:format=duration",
                    "-of",
                    "json",
                    str(path),
                ]
            )
        )
        if sorted(s["codec_type"] for s in details["streams"]) != ["audio", "video"] or any(
            t.get("tags") for t in [*details["streams"], details["format"]]
        ):
            raise ValueError("Check streams and identifying tags")
        media.append(
            dict(
                tag=group + "/" + tag, source=str(path), sha=sha, seconds=float(details["format"]["duration"])
            )
        )
    if media[0]["sha"] == media[1]["sha"]:
        raise ValueError("Same video twice")
    return dict(brief=brief, media=media)


def assignments(sources):
    readers = {"1": {}, "2": {}}
    for code, task in sources.items():
        flip = secrets.randbelow(2)
        for j, items in enumerate(readers.values()):
            order = (flip + j) % 2
            items[code] = dict(
                token=secrets.token_hex(12),
                films=dict(zip("AB", task["media"][:: 1 - 2 * order], strict=True)),
            )
    return readers


def validate_orders(sources, readers):
    if set(readers) != {"1", "2"} or any(set(x) != set(sources) for x in readers.values()):
        raise ValueError("Incomplete orders")
    keys = set()
    for code, task in sources.items():
        a, b = [reader[code] for reader in readers.values()]
        for entry in (a, b):
            if (
                set(entry["films"]) != {"A", "B"}
                or entry["token"] in keys
                or {digest(m) for m in entry["films"].values()} != {digest(m) for m in task["media"]}
            ):
                raise ValueError("Unmatched pairing")
            keys.add(entry["token"])
        if a["films"]["A"] != b["films"]["B"] or a["films"]["B"] != b["films"]["A"]:
            raise ValueError("Orders must be reversed")


def local_copy(record, target):
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not target.exists():
        with tempfile.NamedTemporaryFile(dir=target.parent) as tmp:
            with open(record["source"], "rb") as src:
                shutil.copyfileobj(src, tmp)
            tmp.flush()
            if file_digest(tmp.name) != record["sha"]:
                raise ValueError("Incomplete copy")
            os.chmod(tmp.name, 0o400)
            os.link(tmp.name, target)
    if target.is_symlink() or file_digest(target) != record["sha"]:
        raise ValueError("Broken or replaced package")


def write_once(path, content):
    if path.exists():
        if path.read_text() != content:
            raise ValueError("Package changed")
    else:
        path.write_text(content)
        path.chmod(0o600)


def page(data):
    raw = json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")
    return TEMPLATE.read_text().replace("__REVIEW_DATA__", raw)


def generate():
    check_time()
    os.umask(0o077)
    sources = {k: materials(k) for k in PAIRS}
    private = ROOT / "private" / "manifest.json"
    readers = read(private)["readers"] if private.exists() else assignments(sources)
    validate_orders(sources, readers)
    save(
        private,
        dict(
            sources=digest(sources),
            protocol=file_digest(PROTOCOL),
            template=file_digest(TEMPLATE),
            readers=readers,
        ),
    )
    for slot, entries in readers.items():
        folder = ROOT / f"reader_{slot}"
        deck = []
        for code, entry in entries.items():
            check_time()
            for key, record in entry["films"].items():
                local_copy(record, folder / f"{code}_{key}.mp4")
            deck.append(
                dict(
                    code=code,
                    title=TITLES[code],
                    token=entry["token"],
                    brief=sources[code]["brief"],
                    recall=RECALL[code],
                    criteria=DIMENSIONS[code] + ["整体更适合交付"],
                )
            )
        write_once(folder / "index.html", page(deck))
        print(folder / "index.html")
    print("Local packages verified. Preparing materials does not collect ratings.")


def nonempty(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 4000


def validate(response, code, token):
    base = {"code", "token", "status"}
    if not isinstance(response, dict) or response.get("code") != code or response.get("token") != token:
        raise ValueError("Unrecognized response")
    if response.get("status") == "skip":
        if set(response) != base | {"reason"} or response["reason"] not in REASONS:
            raise ValueError("Unknown reason")
        return
    if response.get("status") != "complete" or set(response) != base | {"views", "choices", "reason"}:
        raise ValueError("Incomplete record")
    if not isinstance(response["views"], list) or len(response["views"]) != 2:
        raise ValueError("Missing viewing record")
    for key, item in zip("AB", response["views"], strict=True):
        if (
            not isinstance(item, dict)
            or set(item) != {"side", "suitable", "recall", "watched"}
            or item["side"] != key
            or item["watched"] is not True
            or not nonempty(item["recall"])
            or item["suitable"] not in ("yes", "no", "unsure")
        ):
            raise ValueError("Invalid viewing record")
    votes = response["choices"]
    if (
        not isinstance(votes, list)
        or len(votes) != 4
        or any(v not in PREF for v in votes)
        or not nonempty(response["reason"])
    ):
        raise ValueError("Missing preference or rationale")


def decide(entries, answers):
    if any(x["status"] == "skip" for x in answers):
        return dict(result="insufficient")
    details = []
    for e, r in zip(entries, answers, strict=True):
        lookup = {s: record["tag"] for s, record in e["films"].items()}
        details.append(
            dict(
                first=lookup["A"],
                views={lookup[q["side"]]: q for q in r["views"]},
                choices=[lookup.get(v, v) for v in r["choices"]],
                reason=r["reason"],
            )
        )
    a, b = details
    x, y = a["choices"][-1], b["choices"][-1]
    if all(m["suitable"] == "no" for d in details for m in d["views"].values()):
        result = "neither"
    elif x == y == "equal":
        result = "equal"
    elif x == y and x in a["views"] and all(d["views"][x]["suitable"] == "yes" for d in details):
        result = "agreed"
    else:
        result = "unresolved"
    return dict(result=result, preferred=x if result == "agreed" else None, details=details)


def validate_all(readers, records):
    expected = {s["token"]: (slot, k) for slot, entries in readers.items() for k, s in entries.items()}
    by_id = {}
    for response in records:
        token = response.get("token") if isinstance(response, dict) else None
        if not isinstance(token, str) or token not in expected or token in by_id:
            raise ValueError("Extra, duplicate or unknown response")
        slot, code = expected[token]
        validate(response, code, readers[slot][code]["token"])
        by_id[token] = response
    if len(by_id) != len(expected):
        raise ValueError("Wait for every viewing record before decoding")
    return by_id


def decode(folder):
    generate()
    manifest = read(ROOT / "private/manifest.json")
    readers = manifest["readers"]
    records = validate_all(readers, [read(p) for p in sorted(folder.glob("*.json"))])
    items = {}
    for code in PAIRS:
        entries = [r[code] for r in readers.values()]
        items[code] = decide(entries, [records[e["token"]] for e in entries])
    save(
        ROOT / "private" / "readout.json",
        dict(
            official=False,
            scope="local development only",
            manifest=digest(manifest),
            records=records,
            results=items,
        ),
    )
    print("Verified and stored locally. No automatic winner across tasks.")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--read", type=Path, metavar="RESPONSE_DIRECTORY")
    args = cli.parse_args()
    if args.read is None:
        generate()
    else:
        decode(args.read)
