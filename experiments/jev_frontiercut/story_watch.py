"""Build an on-host, read-only view over verified candidate decisions and source evidence."""

import base64
import json
import math
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import pilot, story_choice
from . import story_blocks as runs
from .local_p01_arms import check_time
from .recheck_explorer import DEST

WORDS = {
    "P05": {
        "guest": "嘉宾本人",
        "chemistry": "学科转向",
        "hall": "与 Hall 合作",
        "davis": "Davis 的影响",
        "essential": "必要内容",
    },
    "P08": {
        "identity": "人物",
        "goal": "目标",
        "conflict": "阻碍",
        "choice": "决定",
        "consequence": "后果",
        "ending": "结尾",
        "playable": "能否看懂",
        "story": "故事素材",
    },
}


def assign(plan, code, obs):
    result = [None] * len(obs)
    if not plan:
        return result

    def set_role(i, k):
        if not 0 <= i < len(obs) or result[i] is not None or k not in WORDS[code]:
            raise ValueError("Invalid assignment")
        result[i] = k

    if code == "P05":
        for chapter in plan["chapters"]:
            for a, b in chapter["rows"]:
                if a > b:
                    raise ValueError("Invalid chapter")
                for i in range(a, b + 1):
                    set_role(i, chapter["id"])
    else:
        for beat in plan["beats"]:
            set_role(beat["index"], beat["role"])
    for row, role in zip(obs, result, strict=True):
        if bool(role) != any(t - 1e-5 <= row["start"] and row["end"] <= u + 1e-5 for t, u in plan["cuts"]):
            raise ValueError("Cuts and roles disagree")
    return result


def thumbnail(frame):
    check_time()
    path = Path(frame["path"]).resolve()
    cached = DEST / "cache" / ("story_256_" + frame["sha256"] + ".jpg")
    if not cached.is_file():
        body = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-threads",
                "1",
                "-i",
                str(path),
                "-vf",
                "scale=256:-2",
                "-frames:v",
                "1",
                "-threads",
                "1",
                "-f",
                "image2pipe",
                "-c:v",
                "mjpeg",
                "-q:v",
                "5",
                "pipe:1",
            ],
            check=True,
            capture_output=True,
            timeout=30,
        ).stdout
        if not body.startswith(b"\xff\xd8") or not body.endswith(b"\xff\xd9"):
            raise ValueError("Thumbnail encoding failed")
        cached.parent.mkdir(parents=True, exist_ok=True)
        tmp = cached.with_suffix(".tmp")
        tmp.write_bytes(body)
        tmp.replace(cached)
    body = cached.read_bytes()
    if not body.startswith(b"\xff\xd8") or not body.endswith(b"\xff\xd9"):
        raise ValueError("Invalid preview record")
    return "data:image/jpeg;base64," + base64.b64encode(body).decode("ascii")


def images(code, obs):
    parent = (pilot.ROOT / code / "frames").resolve()
    media = []
    for item in obs:
        files = []
        for frame in item["frames"]:
            path = Path(frame["path"]).resolve()
            if (
                path.parent != parent
                or path.suffix != ".png"
                or file_digest(path) != frame["sha256"]
                or not item["start"] <= frame["pts"] <= item["end"]
            ):
                raise ValueError("Unverified local image")
            files.append([path.as_uri(), round(frame["pts"], 3)])
        if len(files) != 8:
            raise ValueError("Expected eight input frames")
        media.append(dict(start=item["start"], end=item["end"], asr=item["asr"], images=files))
    original = {f["sha256"]: f for item in obs for f in item["frames"]}
    with ThreadPoolExecutor(max_workers=5) as pool:
        previews = dict(zip(original, pool.map(thumbnail, original.values()), strict=True))
    for entry, item in zip(media, obs, strict=True):
        for packed, frame in zip(entry["images"], item["frames"], strict=True):
            packed.append(previews[frame["sha256"]])
    return media


def pack(code, case, checks):
    check_time()
    _, source, obs, _ = story_choice.load(code, runs.Cache(False))
    dataset = dict(
        roles=WORDS[code], media=images(code, obs), source=Path(source).resolve().as_uri(), inputs={}
    )
    for arm in runs.ENDS:
        base = case["joint"][arm]["proof"]["prompt"]
        q = {role: base["questions"][role + "0"] for role in WORDS[code]}
        info = dict(goal=base["goal"], questions=q, variants={})
        for style in runs.STYLES:
            item = case[style][arm]
            if item["proof"]["prompt"] != base:
                raise ValueError("Unexpected change of prompt")
            answers = []
            for row, watch in zip(item["response"]["rows"], obs, strict=True):
                if any(row[z] != watch[z] for z in ("start", "end", "asr")) or tuple(row["scores"]) != tuple(
                    WORDS[code]
                ):
                    raise ValueError("Candidate mismatch")
                probabilities = []
                for p in row["scores"].values():
                    scores = [p[k] for k in ("yes", "no", "unclear")]
                    if min(scores) < 0 or not math.isclose(sum(scores), 1, abs_tol=1e-4):
                        raise ValueError("Bad probability")
                    probabilities.append(scores)
                answers.append(probabilities)
            status = {k: assign(v, code, obs) for k, v in item["plans"].items()}
            report = checks[arm][style]
            if report["cost"] != item["response"]["cost"] or status.keys() != report["plans"].keys():
                raise ValueError("Unverified timing")
            info["variants"][style] = dict(
                scores=answers, chosen=status, stats=report["plans"], cost=report["cost"]
            )
        dataset["inputs"][arm] = info
    return dataset


def markup(info):
    template = Path(__file__).with_suffix(".html").read_text()
    if template.count("__REPORT__") != 1:
        raise ValueError("Template drift")
    body = json.dumps(info, ensure_ascii=True, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    return template.replace("__REPORT__", body)


def build():
    check_time()
    report = read(runs.ROOT / "diagnosis.json")
    archive = {
        code: {
            mode: {key: read(runs.ROOT / code / mode / key / "record.json") for key in keys}
            for mode in runs.STYLES
        }
        for code, keys in runs.ARM_SETS.items()
    }
    if report["official"] or report["data"] != digest(archive):
        raise ValueError("Stale report")
    data = {code: pack(code, archive[code], report["checks"][code]) for code in WORDS}
    out = DEST / "story_review.html"
    html = markup(data)
    DEST.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(html)
    tmp.replace(out)
    print(out, len(html), sum(len(x["media"]) for x in data.values()), flush=True)


if __name__ == "__main__":
    build()
