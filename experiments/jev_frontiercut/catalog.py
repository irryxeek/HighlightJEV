"""Inventory the three editing families. Only --refresh reads public HF metadata."""

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from urllib.request import urlopen

CATALOG = Path(__file__).with_name("catalog.json")
API = "https://huggingface.co/api/datasets/Einsia/FrontierCutBench?blobs=true"
REVISION = "39af0c3e51255699e267a65708d19b1ac5c4f7d8"
COUNTS = {"P01": 30, "P05": 30, "P08": 15}
EDITIONS = ("en", "zh")
INPUT = re.compile(r"environment/Input/(?:interview|source)\.(?:mp4|mkv|webm)")


def task_ids():
    return [f"{family}-{i:04d}" for family, n in COUNTS.items() for i in range(1, n + 1)]


def validate(catalog):
    """Reject drift, escaped paths, or a missing edition before accessing local files."""
    rows = catalog["tasks"]
    if catalog["revision"] != REVISION or sorted(rows) != task_ids():
        raise ValueError("Wrong revision or task list")
    for task, row in rows.items():
        media = row["media"]
        if not INPUT.fullmatch(media["path"]) or not re.fullmatch("[a-f0-9]{64}", media["sha256"]):
            raise ValueError(f"Invalid media descriptor for {task}")
        if media["size"] <= 0 or set(row["instructions"]) != set(EDITIONS):
            raise ValueError(f"Missing video or edition for {task}")
        for item in row["instructions"].values():
            if item["path"] != "instruction.md" or not re.fullmatch("[a-f0-9]{40}", item["git_blob"]):
                raise ValueError(f"Invalid instruction descriptor for {task}")
            if item["size"] <= 0:
                raise ValueError(f"Empty instruction for {task}")


def build(metadata):
    files = {}
    totals = {lang: Counter() for lang in EDITIONS}
    for item in metadata["siblings"]:
        parts = item["rfilename"].split("/", 3)
        if len(parts) != 4 or parts[0] != "tasks" or parts[1] not in EDITIONS:
            continue
        _, lang, task, path = parts
        if task[:3] not in COUNTS:
            continue
        group = files.setdefault((task, lang), {})
        totals[lang][task[:3]] += item["size"]
        if path == "instruction.md":
            key = "instruction"
            record = dict(path=path, size=item["size"], git_blob=item["blobId"])
        elif path.startswith("environment/Input/"):
            key = "media"
            if item["size"] != item["lfs"]["size"]:
                raise ValueError(f"Invalid LFS size for {task}")
            record = dict(path=path, size=item["size"], sha256=item["lfs"]["sha256"])
        else:
            continue
        if key in group:
            raise ValueError(f"Duplicate {key} for {task}/{lang}")
        group[key] = record
    if set(files) != {(task, lang) for task in task_ids() for lang in EDITIONS}:
        raise ValueError("Unexpected task or missing edition")
    tasks = {}
    for task in task_ids():
        editions = {lang: files[task, lang] for lang in EDITIONS}
        if any(set(d) != {"instruction", "media"} for d in editions.values()):
            raise ValueError(f"Incomplete input for {task}")
        if editions["en"]["media"] != editions["zh"]["media"]:
            raise ValueError(f"Edition media mismatch for {task}")
        tasks[task] = dict(
            media=editions["en"]["media"],
            instructions={lang: d["instruction"] for lang, d in editions.items()},
        )
    catalog = dict(api=API, revision=metadata["sha"], package_bytes=totals, tasks=tasks)
    validate(catalog)
    return catalog


def check_file(root, folder, item):
    """Check byte length before streaming an input. Git blob IDs include the object header."""
    try:
        path = (folder / item["path"]).resolve(strict=True)
        if not path.is_relative_to(root):
            # An HF cache snapshot links each file into its own repository's blobs directory.
            snapshot = root.parent.parent
            expected_blob = item["sha256"] if "sha256" in item else item["git_blob"]
            if (
                snapshot.name != REVISION
                or snapshot.parent.name != "snapshots"
                or path != snapshot.parent.parent / "blobs" / expected_blob
            ):
                return "external_path"
        if not path.is_file() or path.stat().st_size != item["size"]:
            return "size_mismatch"
        if "sha256" in item:
            h = hashlib.sha256()
            expected = item["sha256"]
        else:
            h = hashlib.sha1(f"blob {item['size']}\0".encode(), usedforsecurity=False)
            expected = item["git_blob"]
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(block)
        return "ok" if h.hexdigest() == expected else "hash_mismatch"
    except FileNotFoundError:
        return "missing"
    except (OSError, RuntimeError):
        return "unreadable"


def inventory(catalog, dataset=None, edition=None, family=None, details=False):
    validate(catalog)
    if dataset is not None:
        root = Path(dataset).resolve()
        if root.name in EDITIONS and root.parent.name == "tasks":
            if edition and edition != root.name:
                raise ValueError("Edition conflicts with supplied path")
            edition = root.name
        elif root.name == "tasks":
            root = root / (edition or "en")
        else:
            root = root / "tasks" / (edition or "en")
    lang = edition or "en"
    if lang not in EDITIONS or (family and family not in COUNTS):
        raise ValueError("Invalid edition or family")
    summary = {}
    for f in [family] if family else COUNTS:
        rows = {k: v for k, v in catalog["tasks"].items() if k.startswith(f)}
        entry = dict(
            tasks=len(rows),
            media_bytes=sum(r["media"]["size"] for r in rows.values()),
            package_bytes=catalog["package_bytes"][lang][f],
        )
        if dataset is not None:
            checks = {}
            for task, row in rows.items():
                media = check_file(root, root / task, row["media"])
                brief = check_file(root, root / task, row["instructions"][lang])
                states = {media, brief}
                status = {"ok": "ready", "missing": "missing"}.get(media) if len(states) == 1 else None
                status = status or ("partial" if states == {"missing", "ok"} else "invalid")
                checks[task] = dict(status=status, media=media, instruction=brief)
            entry["local_inputs"] = Counter(x["status"] for x in checks.values())
            if details:
                entry["checks"] = checks
        summary[f] = entry
    media = [v["media"] for k, v in catalog["tasks"].items() if k[:3] in summary]
    return dict(
        revision=catalog["revision"],
        edition=lang,
        families=summary,
        tasks=len(media),
        distinct_media=len({m["sha256"] for m in media}),
        media_bytes=sum(m["size"] for m in media),
        package_bytes=sum(s["package_bytes"] for s in summary.values()),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="Refresh pinned public metadata only")
    parser.add_argument("--dataset", type=Path, help="Downloaded dataset root, tasks, tasks/en or tasks/zh")
    parser.add_argument("--edition", choices=EDITIONS)
    parser.add_argument("--family", choices=COUNTS)
    parser.add_argument("--details", action="store_true", help="Report per-task input readiness")
    args = parser.parse_args()
    if args.refresh:
        with urlopen(API, timeout=30) as stream:
            catalog = build(json.load(stream))
        CATALOG.write_text(json.dumps(catalog, indent=2) + "\n", encoding="utf-8")
    else:
        catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    print(json.dumps(inventory(catalog, args.dataset, args.edition, args.family, args.details), indent=2))


if __name__ == "__main__":
    main()
