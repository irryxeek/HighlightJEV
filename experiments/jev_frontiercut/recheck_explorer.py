"""Build a private, offline evidence viewer. Never include videos, credentials or references in git."""

import argparse
import base64
import json
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import pilot
from . import story_choice as choice
from . import story_cues as cues
from . import story_evidence as evidence
from .local_p01_arms import BASE, check_time

WORK = choice.DEST.parent
DEST = WORK / "viewer"
TAB = {"P01": "篮球", "P05": "访谈", "P08": "电影"}
SRC = {
    "P01": ("投篮全过程", "同一次进攻，起因、出手和结果都要保住。达标数按公开程序和本地参考计算。"),
    "P05": ("选对话，也要选对章", "每个要点可有多条替代表述。按对应章统计，比例是参考对白占剪入对白的时长。"),
    "P08": (
        "剧情因果与结尾",
        "九处原片回访点来自早期检查。完整保留表示整段时间被覆盖，不等于观众看懂了故事。",
    ),
}
BASKET = {
    "p01": dict(
        manual_base="手写四问",
        manual_dense="段内加密",
        manual_core="原十帧补问",
        manual_context="前后补帧",
        manual_open="存疑放行",
        auto_base="自动填题",
        auto_dense="自动题段内加密",
        auto_context="自动题前后补帧",
    ),
    "negative": dict(manual_observed="追问直接证据"),
    "cut": dict(
        manual_base_middle="等长居中", manual_base_action="完整动作题", manual_base_watch="观看价值题"
    ),
    "adaptive": dict(
        manual_base_jev="逐端决定剪点", manual_base_uniform="均匀剪到等长", manual_dense_jev="加密后逐端剪"
    ),
}
STORY = {
    "story": dict(manual="手写拆题", auto="自动填题", salience="通用高光", single="整题单问"),
    "boundary": dict(
        manual_jev="手写版按需补句",
        manual_mechanical="手写版顺序延长",
        auto_jev="自动版按需补句",
        auto_mechanical="自动版顺序延长",
    ),
    "join": dict(manual_both="手写版最近一句", auto_both="自动版最近一句"),
    "cues": dict(
        none_manual="无词表 · 手写",
        none_single="无词表 · 单问",
        none_mean="无词表 · 均分",
        none_auto_role="无词表 · 自动章节",
    ),
    "beats": dict(jobs="先起因再结果", average="两题平均", reversed="起因结果互换"),
    "allocation": dict(joint="互斥用途判断", centered="用途分减均值"),
    "panel": dict(answer="完整章 · 按题卡", watch="完整章 · 吸引力", wrong_card="完整章 · 错配题卡"),
}


def events(code):
    if code == "P01":
        frozen = read(BASE / "reference/freeze.json")
        src = BASE / "reference/strict.json"
        if (
            file_digest(src) != read(BASE / "p01_summary.json")["reference_sha256"]["strict"]
            or frozen["input_sha256"] != read(src)["input_sha256"]
        ):
            raise ValueError("Wrong ledger")
        for e in read(src)["events"]:
            yield dict(key=e["id"], title="近筐得分", a=e["start_s"], b=e["end_s"], center=e["action_s"])
    elif code == "P05":
        checked = evidence.examples(code)
        for el in read(BASE / "p05/reference.json")["points"]:
            for i, part in enumerate(el["parts"]):
                for j, _ in enumerate(part["evidence"]):
                    key = f"{el['id']}-{i}-{j}"
                    a, b = checked[key]
                    yield dict(
                        key=key,
                        title=el["name"],
                        detail=part["meaning"],
                        chapter=key[0],
                        a=a,
                        b=b,
                        center=(a + b) / 2,
                    )
        yield dict(
            key="C·修复",
            title="年代词是否说完",
            detail="单独检查转写误断，未计入 49 条例句。",
            chapter="C",
            a=1673.18,
            b=1676.86,
            center=1673.65,
        )
        yield dict(
            key="B·剪点",
            title="解释两种方法如何结合",
            detail="补充核查问题，未额外计入例句总数。",
            chapter="B",
            a=867.24,
            b=875.11,
            center=871.2,
        )
    else:
        for i, (k, (a, b)) in enumerate(evidence.examples(code).items(), 1):
            yield dict(key=f"F{i}", title=k, a=a, b=b, center=(a + b) / 2)


def preview(source, stamp, t):
    check_time()
    key = digest([stamp, "jpeg-420", t])
    path = DEST / "cache" / (key + ".jpg")
    if not path.is_file():
        jpeg = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-ss",
                str(t),
                "-threads",
                "1",
                "-i",
                str(source),
                "-frames:v",
                "1",
                "-vf",
                "scale=420:-2",
                "-threads",
                "1",
                "-f",
                "image2pipe",
                "-c:v",
                "mjpeg",
                "-q:v",
                "4",
                "pipe:1",
            ],
            check=True,
            capture_output=True,
            timeout=40,
        ).stdout
        if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
            raise ValueError("No frame for timeline")
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(jpeg)
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode()


def intersection(cue, timeline):
    parts = []
    for block in timeline:
        if "source" not in block:
            continue
        a, b = block["source"]
        x, y = max(a, cue["a"]), min(b, cue["b"])
        if x < y:
            parts.append([x, y, block["output"][0] + x - a, block.get("topic", "")])
    if not parts:
        return dict(status="缺失", offset=None)
    ok = [p for p in parts if not cue.get("chapter") or p[3] == cue["chapter"]]
    n = sum(y - x for x, y, _, _ in ok)
    status = "别章" if not ok else ("完整" if n >= cue["b"] - cue["a"] - 1e-6 else "部分")
    return dict(status=status, offset=round((ok or parts)[0][2], 3), seconds=round(n, 3))


def verify(path, sha):
    p = Path(path).resolve(strict=True)
    if file_digest(p) != sha:
        raise ValueError("Movie drift")
    return p.as_uri()


def basket(cases, groups):
    for folder, ids in groups.items():
        d = WORK / folder
        movies = read(d / "movies.json")
        runs = read(d / "summary.json")
        plans = read(d / "plans.json")["plans"]
        if (
            runs["official"]
            or runs["reference_sha256"] != read(BASE / "p01_summary.json")["reference_sha256"]
        ):
            raise ValueError("Wrong P01 scoring record")
        for tag, title in ids.items():
            if tag not in plans:
                continue
            r = runs["results"][tag]
            v = movies[r["receipt"]]
            url = verify(v["path"], r["video_sha256"])
            strict = r["scores"]["strict"]
            cuts = plans[tag]["cuts"]
            if v["cuts"] != digest(cuts):
                raise ValueError("Wrong basketball cuts")
            seq = []
            t = 0.0
            for a, b in cuts:
                seq.append(dict(source=[a, b], output=[t, t + b - a]))
                t += b - a
            marks = []
            for cue in cases:
                record = intersection(cue, seq)
                record["slice"] = record.pop("status")
                record["status"] = (
                    "达标"
                    if cue["key"] in strict["passed"]
                    else ("未达标" if record["offset"] is not None else "缺失")
                )
                if record["status"] == "达标" and record["offset"] is None:
                    raise ValueError("Unexpected visual match")
                marks.append(record)
            yield dict(
                label=title,
                url=url,
                seconds=r["seconds"],
                metric=f"{len(strict['passed'])}/20 · {strict['score']:.2f} 分",
                marks=marks,
            )


def story(code, cases, words):
    labels = evidence.examples(code)
    for group, names in STORY.items():
        if code == "P08" and group in ("cues", "join", "beats", "panel"):
            continue
        root = WORK / group / code
        evidence_report = read(root / "evidence.json")
        plans = read(root / "plans.json")["plans"]
        movies = read(root / "movies.json")
        if evidence_report["plan"] != digest(plans) or evidence_report["official"]:
            raise ValueError("Stale file")
        for k, name in names.items():
            p = plans[k]
            v = movies[k]
            recorded = evidence_report["results"][k]
            url = verify(v["path"], recorded["physical"]["sha256"])
            timeline = evidence.movie_timeline(code, p, words)
            marks = [intersection(c, timeline) for c in cases]
            n = sum(x["status"] == "完整" for x in marks[: len(labels)])
            if code == "P05":
                match = cues.measure(p, labels)
                if match["whole"] != n:
                    raise ValueError("Wrong chapter coverage")
                metric = f"{n}/49 · {100 * match['fraction']:.1f}%"
            else:
                if n != len(recorded["evidence"]["complete"]):
                    raise ValueError("Wrong anchor count")
                metric = f"{n}/9 处"
            yield dict(label=name, seconds=v["duration"], metric=metric, url=url, marks=marks)


def build(code, extra):
    check_time()
    src, dur, words, meta = pilot.inputs(code)
    cases = list(events(code))
    pts = []
    for c in cases:
        pts.append(
            [
                c["a"] + min(0.15, (c["center"] - c["a"]) * 0.3),
                c["center"],
                c["b"] - min(0.15, (c["b"] - c["center"]) * 0.3),
            ]
        )
    with ThreadPoolExecutor(max_workers=3) as ex:
        for item, images in zip(
            cases, ex.map(lambda ts: [preview(src, meta["source"], stamp) for stamp in ts], pts), strict=True
        ):
            item["images"] = images
    if code == "P01":
        groups = dict(BASKET)
        if extra:
            groups["veto"] = {
                f"{k}_{s}": n + " · " + label
                for k, n in [("manual", "手写"), ("auto", "自动")]
                for s, label in dict(
                    confirmed="放开已进球",
                    expanded="扩大补看",
                    both="两处放开",
                    budget="等预算补看",
                    quota="等名额补看",
                    no_review="等名额不补看",
                ).items()
            }
            groups["lead"] = {
                f"{k}_{s}": n + " · " + label
                for k, n in [("manual", "手写"), ("auto", "自动")]
                for s, label in dict(
                    core="大池原帧补问",
                    lead="大池前补五帧",
                    trail="大池后补五帧",
                    context="大池前后各五帧",
                ).items()
            }
        films = list(basket(cases, groups))
        rows = read(pilot.ROOT / "P01/scores.json")["rows"]
        for item in cases:
            row = next(x for x in rows if x["start"] <= item["center"] < x["end"])
            values = {"yes": "是", "no": "否", "unclear": "存疑"}
            item["detail"] = "手写题动作所在五秒窗的原回答　" + "　".join(
                s + " " + values[max(row["scores"][k], key=row["scores"][k].get)]
                for k, s in [("rim", "近筐"), ("live", "实战"), ("made", "进球"), ("edit", "剪入")]
            )
    else:
        films = list(story(code, cases, words))
    print(code, len(cases), len(films), flush=True)
    return dict(
        code=code, title=TAB[code], hint=SRC[code], cases=cases, films=films, source=src.resolve().as_uri()
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--veto", action="store_true")
    p.add_argument("--prepare", action="store_true")
    args = p.parse_args()
    data = [build(code, args.veto) for code in SRC]
    if args.prepare:
        return
    text = Path(__file__).with_suffix(".html").read_text()
    if text.count("__PRIVATE_LOCAL_DATA__") != 1:
        raise ValueError("Wrong template")
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace(
        "<", "\\u003c"
    )
    out = DEST / ("cut_review_v2.html" if args.veto else "cut_review.html")
    html = text.replace("__PRIVATE_LOCAL_DATA__", blob)
    if out.exists():
        if out.read_text() != html:
            raise FileExistsError(out)
    else:
        out.write_text(html)
        os.chmod(out, 0o600)
    print(out, file_digest(out))


if __name__ == "__main__":
    main()
