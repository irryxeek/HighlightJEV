"""Produce a private offline review page; load only local media after the viewer selects a cut."""

import html
import json
import math
import subprocess
from pathlib import Path

from sv_joint_visible.replay import save

from highlightjev.campaign import read
from highlightjev.contracts import digest, file_digest

from .pilot import ROOT

LABELS = {
    "P01": ("籃下進球 · 初剪", "17 個入選窗合併為 15 段。原片 07:07 的中距離跳投誤入，片段數不代表正確進球數。"),
    "P01_distance": (
        "籃下進球 · 出手位置複核",
        "移除原片 04:20 附近的片段。兩次位置不明的出手保留待核，07:07 的中距離跳投仍被誤判為近籃。",
    ),
    "P05_boundary": ("口述史訪談 · 語句修復", "保留原有六段回答和三張題卡。檢查第二章開頭的指代與聲音歸屬。"),
    "P05": ("口述史訪談 · 初剪", "第一章開頭缺少背景，第三章可能截斷了年代，保留此版供對照。"),
    "P08_coda": ("電影摘要 · 保留片尾", "在初剪後追加原片結尾。檢查人物動機、時間銜接及結局是否交代清楚。"),
    "P08": ("電影摘要 · 初剪", "選出主角做出決定的場景，原片後段還有收束畫面。"),
}


def clock(t):
    mins, secs = divmod(round(t), 60)
    return f"{mins:02d}:{secs:02d}"


def timeline(meta):
    points = []
    offset = 0
    chapters = meta.get("plan", {}).get("chapters")
    blocks = chapters if chapters else [dict(cuts=meta["cuts"])]
    for block in blocks:
        if chapters:
            points.append(dict(t=offset, label=block["title"]))
            offset += meta["plan"]["card_seconds"]
        for a, b in block["cuts"]:
            if not 0 <= a < b or not math.isfinite(b):
                raise ValueError("Bad source interval")
            points.append(dict(t=round(offset, 4), label=f"原片 {clock(a)} – {clock(b)}"))
            offset += b - a
    if not points or abs(offset - meta["duration"]) > 0.08:
        raise ValueError("Inconsistent playback")
    return points


def widescreen(video):
    """Use frame dimensions only when the source supplied no aspect metadata."""
    ratio = video.get("display_aspect_ratio")
    if ratio not in (None, "N/A"):
        return ratio == "16:9"
    return (
        video.get("sample_aspect_ratio") in (None, "N/A", "1:1")
        and video["width"] * 9 == video["height"] * 16
    )


def record(name):
    path = ROOT / name / "submission/result.mp4"
    track = read(path.with_suffix(".mp4.json"))
    probe = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,width,height,display_aspect_ratio,sample_aspect_ratio,duration",
                "-of",
                "json",
                str(path),
            ]
        )
    )
    streams = {s["codec_type"]: s for s in probe["streams"]}
    v = streams["video"]
    skew = abs(float(v["duration"]) - float(streams["audio"]["duration"]))
    if (
        not widescreen(v)
        or not track["decoded"]
        or skew > 0.08
        or file_digest(path) != track["output_sha256"]
    ):
        raise ValueError("Failed delivery checks")
    code = name[:3]
    seal = read(ROOT / code / "inputs.json")
    scores = read(ROOT / code / "scores.json")
    if digest(seal) != scores["seal"] or seal["meta"]["source"] != track["source_sha256"]:
        raise ValueError("Source drift")
    if (
        code == "P05"
        and not 300 <= track["duration"] <= 360
        or code == "P08"
        and not 180 <= track["duration"] <= 300
    ):
        raise ValueError("Timing rule violated")
    parts = timeline(track)
    if code == "P01":
        for point, (a, b) in zip(parts, track["cuts"], strict=True):
            if a <= 427 < b:
                point["label"] += "　·　中距離誤選"
    return dict(
        id=name,
        file=str(path.relative_to(ROOT)),
        clock=clock(track["duration"]),
        seconds=track["duration"],
        resolution=f"{v['width']}×{v['height']}",
        av_diff=round(skew, 5),
        parts=parts,
        title=LABELS[name][0],
        note=LABELS[name][1],
        cost=scores["cost"],
        extra_cost=read(ROOT / name / "plan.json")["cost"] if name == "P01_distance" else None,
        sha256=track["output_sha256"],
    )


def build(names):
    items = [record(k) for k in names]
    doc = (Path(__file__).parent / "pilot_review.html").read_text(encoding="utf-8")
    body = []
    for item in items:
        links = "".join(
            f'<button data-t="{p["t"]}"><time>{clock(p["t"])}</time>{html.escape(p["label"])}</button>'
            for p in item["parts"]
        )
        body.append(f"""<article>
  <header><span>{item["id"][:3]}</span><h2>{item["title"]}</h2><strong>{item["clock"]}</strong></header>
  <p>{item["note"]}</p>
  <div class="cols">
  <video controls playsinline preload="none" src="{item["file"]}"></video>
  <div class="cuts">{links}</div>
  </div><footer>{item["resolution"]}　原聲　·　音畫時長差 {item["av_diff"]:.3f} 秒　·　<a href="{item["file"]}">單獨播放</a></footer>
</article>""")
    return items, doc.replace("<!--ITEMS-->", "\n".join(body))


if __name__ == "__main__":
    results, preview = build(LABELS)
    save(ROOT / "check.json", dict(items=results, official_score=None))
    path = ROOT / "index.html"
    if not path.exists():
        path.write_text(preview, encoding="utf-8")
    if path.read_text(encoding="utf-8") != preview:
        raise ValueError("Refuse to change an existing preview")
    for item in results:
        print(item["id"], item["seconds"], item["resolution"], item["av_diff"], len(item["parts"]))
