"""Inspect all candidate additions, frozen probabilities, archive frames and playable cuts offline."""

import csv
import json
from pathlib import Path

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from . import story_bridge as job
from . import story_bridge_decide as decide
from . import story_bridge_pairs as pairs
from . import story_watch as watch

ARMS = {
    "initial": "原初剪",
    "lift": "解释后句",
    "add": "直接问补不补",
    "highlight": "通用精彩度",
    "value": "本身价值",
    "raw": "解释分差，不设门槛",
    "shared": "词汇交集",
    "seconds": "片长",
    "highlight_cap": "限时精彩度",
    "shared_cap": "限时词汇交集",
    "seconds_cap": "限时最长",
}
NAMES = {
    "P05": ["手写题 · 有关键词", "手写题 · 无关键词", "自动题 · 有关键词", "自动题 · 无关键词"],
    "P08": ["手写题", "自动题", "手写题 · 行为版", "自动题 · 行为版"],
}


def matched_mark(code, edited, gap, idx):
    a, b = gap["pool"][idx]["seconds"], job.duration(edited)
    if code == "P05":
        end = 0
        for ch in edited["chapters"]:
            end += edited["card_seconds"]
            for r, cut in zip(ch["rows"], ch["cuts"], strict=True):
                if r == [int(idx), int(idx)] and ch["title"] == gap["chapter"]:
                    return [round(end, 3), round(end + a, 3)]
                end += cut[1] - cut[0]
        raise ValueError("Missing inserted line")
    beat = next(v for v in edited["beats"] if v["index"] == int(idx))
    remaining = sum(y - x for x, y in edited["cuts"] if x > beat["start"])
    end = next(y for x, y in edited["cuts"] if x <= beat["start"] < y)
    t = b - remaining - (end - beat["start"])
    return [round(t, 3), round(t + a, 3)]


def pack(code):
    doc, grid = decide.frozen(code)
    folder, rendered = decide.delivery(code)
    original = job.ROOT.parent / "story_link" / "verified" / code / "delivery"
    receipts = read(folder / "movies.json")
    summary = read(folder / "summary.json")
    prior = read(original / "movies.json")
    starts = read(original / "plans.json")["plans"]
    observed = read(job.ROOT / code / "outputs.json")
    results = read(job.ROOT / code / "review.json")
    if (
        results["selection"] != digest(grid)
        or results["official"]
        or summary["report"] != digest(results)
        or summary["delivery"] != digest(receipts)
        or set(receipts) != set(rendered)
        or grid["observation"] != digest(observed)
    ):
        raise ValueError("Changed delivery")
    source = job.pilot.inputs(code)[0]
    frame_index = read(job.pilot.ROOT / code / "frames.json")
    if digest(frame_index["sets"]) != frame_index["digest"]:
        raise ValueError("Frame archive mismatch")
    media = {}
    chosen = {k for g in doc["gaps"].values() for k in g["pool"]}
    for k in sorted(chosen, key=int):
        fr = frame_index["sets"][int(k)]
        base = doc["legal"][k]
        frame = fr[len(fr) // 2]
        path = Path(frame["path"])
        if (
            file_digest(path) != frame["sha256"]
            or not base["interval"][0] <= frame["pts"] <= base["interval"][1]
        ):
            raise ValueError("Unmatched preview")
        media[k] = dict(**base, picture=watch.thumbnail(frame), pts=frame["pts"])
    versions = {}
    for name, label in zip(doc["starts"], NAMES[code], strict=True):
        if job.story_replace.base.physical(starts[name]) != job.story_replace.base.physical(
            grid["plans"][name]
        ):
            raise ValueError("Changed initial cuts")
        arms = {}
        for m in ARMS:
            tag = name if m == "initial" else name + "_" + m
            info = grid["plans"][tag]
            rec = receipts.get(tag) or (prior[name] if tag == name else None)
            choice = grid["choices"].get(tag)
            spot = None
            if choice:
                row = grid["decisions"][choice]
                spot = matched_mark(code, info, doc["gaps"][row["gap"]], row["option"])
            play = None
            if rec:
                movie = Path(rec["path"])
                side = read(movie.with_suffix(".mp4.json"))
                if (
                    file_digest(movie) != rec["sha256"]
                    or (side["plan"] if code == "P05" else side)["cuts"] != info["cuts"]
                ):
                    raise ValueError("Missing or mismatched media")
                play = movie.as_uri()
            arms[m] = dict(
                pick=choice,
                seconds=results["results"][tag]["seconds"],
                counts=results["results"][tag]["counts"],
                clip=play,
                mark=spot,
            )
        versions[name] = dict(label=label, arms=arms)
    return dict(
        source=source.resolve().as_uri(),
        brief=doc["brief"],
        cases=pairs.pairs(code),
        rom=versions,
        media=media,
        gaps=doc["gaps"],
        scores=grid["decisions"],
        answers=observed["answers"],
        impact=results["options"],
        summary=summary["summary"],
    )


def save_table(data):
    target = job.ROOT / "versions.tsv"
    tmp = target.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter="\t", lineterminator="\n")
        w.writerow(
            [
                "题目",
                "初剪",
                "比较",
                "空档后段_从1起",
                "原候选_从0起",
                "补入原片秒",
                "时长秒",
                "净增加秒",
                "同章原话或剧情",
                "访谈同章信息",
                "访谈完整要点",
                "多保留的原话或剧情",
                "补回前句",
                "成片中补入位置秒",
                "已核验成片",
            ]
        )
        for c, v in data.items():
            for b in v["rom"].values():
                for m, item in b["arms"].items():
                    pick = item["pick"]
                    where = v["impact"].get(pick)
                    k = where["option"] if where else None
                    d = where["diff"] if where else {}
                    w.writerow(
                        [
                            c,
                            b["label"],
                            ARMS[m],
                            v["gaps"][where["gap"]]["i"] + 2 if where else "",
                            k,
                            v["media"][k]["interval"] if k else "",
                            item["seconds"],
                            d.get("seconds", 0),
                            *(item["counts"] + ["", ""])[:3],
                            "、".join(d.get("whole", [])),
                            "、".join(v["cases"][x]["cue"] for x in d.get("restored", [])),
                            item["mark"],
                            item["clip"],
                        ]
                    )
    tmp.replace(target)
    return target


def main():
    job.check_time()
    data = {code: pack(code) for code in job.CODES}
    table = save_table(data)
    template = Path(__file__).with_suffix(".html").read_text()
    report = dict(data=data, methods=ARMS, questions=job.QUESTIONS, table=table.as_uri())
    out = job.ROOT.parent / "viewer" / "story_bridge.html"
    tmp = out.with_suffix(".tmp")
    tmp.write_text(
        template.replace(
            "__DATA__", json.dumps(report, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
        )
    )
    tmp.replace(out)
    print(out, out.stat().st_size, file_digest(out))
    print(table, file_digest(table))


if __name__ == "__main__":
    main()
